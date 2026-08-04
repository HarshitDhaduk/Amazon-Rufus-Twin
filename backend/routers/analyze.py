"""
/analyze router — Persona-driven pipeline with SSE streaming.

Pipeline stages (per Rufus 6-stage spec):
  Stage 1: Input assembly — AnalyzeRequest + PersonaContext
  Stage 2: Query Planner — classify_query() determines retrieval strategy
  Stage 3: COSMO/RAG — product extraction + RAG retrieval
  Stage 4: Multi-model routing — Gemini 2.5 Flash (handles all routing internally)
  Stage 5: Speculative decoding — handled by Gemini API
  Stage 6: Streaming hydration — persona and query_plan first, then tokens,
           then report_card, then market_estimate.

SSE event sequence (Stage 6 order — this is the shared contract with the
frontend; do not reorder):
  {type: "persona",         content: PersonaContext}     ← immediate
  {type: "query_plan",      content: {query_type, routing}}
  {type: "token",           content: "word "}             ← streamed text (many)
  {type: "report_card",     content: ReportCard}          ← structured hydration
  {type: "market_estimate", content: MarketEstimate}      ← final hydration
  [DONE]
"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from models.request import AnalyzeRequest, PersonaContext, ProductData, ProfileSignals
from models.response import AnalyzeResponse, MarketEstimate
from services.extractor import extract_multiple, search_competitors
from services.inference import run_inference, stream_inference
from services.market_model import estimate_market_size
from services.persona_synthesizer import synthesize_persona
from services.profile_scraper import scrape_amazon_profile
from services.query_planner import QueryType, classify_query

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/analyze", tags=["analyze"])

# Sentinel prefix used by extract_multiple() when a scrape fails. Kept as a
# module constant so the router and the extractor agree on the signal.
_EXTRACTION_FAILED_PREFIX = "[Extraction failed"


async def _build_persona(req: AnalyzeRequest) -> PersonaContext:
    """Stage 1+2: Scrape profile → synthesize persona. Degrades to Guest Mode."""
    try:
        signals = await asyncio.wait_for(
            scrape_amazon_profile(req.amazon_profile_url or ""),
            timeout=30.0,
        )
    except asyncio.TimeoutError:
        logger.warning("Profile scraping timed out — using Guest Mode")
        signals = ProfileSignals(scrape_success=False)
    except Exception as exc:
        # Broad catch is intentional: any scraper failure (network, parsing,
        # Apify error) must degrade to Guest Mode, never break the pipeline.
        logger.warning("Profile scraping error: %s — using Guest Mode", exc)
        signals = ProfileSignals(scrape_success=False)

    return await synthesize_persona(signals, currency=req.currency)


async def _resolve_products(
    req: AnalyzeRequest,
    persona: PersonaContext,
    query_type: QueryType,
    routing: dict,
) -> tuple[list[ProductData], ProductData, list[ProductData]]:
    """Stage 3: assemble target + competitor ASINs and extract product data.

    Returns (all_products, target, competitors). Shared between the JSON and
    SSE endpoints so competitor discovery + extraction live in one place.
    """
    qp_needs_competitors = routing.get("require_competitors", False)
    asins: list[str] = [req.target_asin] + list(req.competitor_asins)

    if not req.competitor_asins and (req.include_competitors or qp_needs_competitors):
        reason = f"QP:{query_type}" if qp_needs_competitors else "user flag"
        logger.info(
            "Auto-discovering competitors | reason=%s | market=%s",
            reason,
            persona.detected_market,
        )
        discovered = await search_competitors(req.query, persona.detected_market)
        discovered = [asin for asin in discovered if asin != req.target_asin][:3]
        asins += discovered
        logger.info("Discovered %d competitor(s): %s", len(discovered), discovered)

    all_products = await extract_multiple(asins)
    return all_products, all_products[0], all_products[1:]


def _safe_market_estimate(
    products: list[ProductData], currency: str
) -> MarketEstimate | None:
    """Compute a market estimate; warn-and-drop on any failure.

    Market sizing is a non-fatal add-on: if it blows up we still want the
    recommendation and report card to reach the caller.
    """
    try:
        return estimate_market_size(products, currency=currency)
    except Exception as exc:
        logger.warning("Market size estimation failed (non-fatal): %s", exc)
        return None


def _sse_event(event_type: str, content: object) -> str:
    """Serialize an SSE event line. Kept in one place so the wire format is
    consistent across the generator (event framing bug potential is low but
    real: forgetting a trailing newline drops the event on some clients).
    """
    payload = json.dumps({"type": event_type, "content": content})
    return f"data: {payload}\n\n"


@router.post("", response_model=AnalyzeResponse)
async def analyze(req: AnalyzeRequest) -> AnalyzeResponse:
    """Full pipeline — returns complete analysis in a single JSON response.

    Follows the same 6-stage order as analyze_stream, but without SSE hydration.
    """
    logger.info("Analyze: target=%s", req.target_asin)

    # Stages 1+2: Persona synthesis + Query Planner run concurrently
    persona_task = asyncio.create_task(_build_persona(req))
    qp_task = asyncio.create_task(classify_query(req.query))
    persona, (query_type, routing) = await asyncio.gather(persona_task, qp_task)
    currency = persona.currency

    # Stage 3: Extract products (target + auto-discovered / provided competitors)
    all_products, target, competitors = await _resolve_products(
        req, persona, query_type, routing
    )

    # Stages 4+5: Inference must run before market estimation per spec.
    try:
        recommendation, report_card = await run_inference(
            target, competitors, req.query, persona
        )
    except Exception as exc:
        logger.error("Inference failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"AI inference failed: {exc}") from exc

    # Stage 6: market_estimate is non-fatal — a failure here should not
    # blank out an otherwise-good recommendation.
    market_estimate: MarketEstimate | None = None
    if req.include_market_size:
        market_estimate = _safe_market_estimate(all_products, currency)

    return AnalyzeResponse(
        recommendation=recommendation,
        report_card=report_card,
        market_estimate=market_estimate,
    )


@router.post("/stream")
async def analyze_stream(req: AnalyzeRequest) -> StreamingResponse:
    """Streaming pipeline — returns Server-Sent Events.

    SSE event sequence (must match /lib/api.ts on the frontend):
      {type: "persona",         content: PersonaContext}
      {type: "query_plan",      content: {query_type, routing}}
      {type: "token",           content: "word "}          ← streamed words
      {type: "report_card",     content: ReportCard}
      {type: "market_estimate", content: MarketEstimate}
      [DONE]
    """
    logger.info("Stream analyze: target=%s", req.target_asin)

    # Stage 1+2: Persona synthesis + Query Planner run concurrently.
    persona_task = asyncio.create_task(_build_persona(req))
    qp_task = asyncio.create_task(classify_query(req.query))
    persona, (query_type, routing) = await asyncio.gather(persona_task, qp_task)
    currency = persona.currency

    logger.info(
        "Pipeline ready | persona=%s/%s | qp=%s",
        persona.budget_tier,
        persona.primary_concern,
        query_type,
    )

    # Stage 3: Extract products.
    all_products, target, competitors = await _resolve_products(
        req, persona, query_type, routing
    )

    async def event_generator():
        # Event 0: Persona (immediate, before any inference)
        yield _sse_event("persona", persona.model_dump())

        # Event 1: Query Plan
        yield _sse_event(
            "query_plan", {"query_type": query_type, "routing": routing}
        )

        # Compute market estimate up front so it's ready to hydrate after tokens.
        market_estimate: MarketEstimate | None = None
        if req.include_market_size:
            market_estimate = _safe_market_estimate(all_products, currency)

        # Abort if target extraction failed — nothing further to say.
        if target.title.startswith(_EXTRACTION_FAILED_PREFIX):
            err_msg = (
                f"Data Extraction Failed: Could not retrieve product data for ASIN "
                f"{target.asin}. The extraction API returned an error, or the ASIN "
                f"is not valid for the configured Amazon domain."
            )
            logger.error("Aborting stream: %s", err_msg)
            yield _sse_event("error", err_msg)
            yield "data: [DONE]\n\n"
            return

        # Stage 6: stream recommendation tokens, then the report_card. These
        # events are framed by stream_inference itself.
        try:
            async for event in stream_inference(target, competitors, req.query, persona):
                yield event
        except Exception as exc:
            # Inference failure mid-stream: the response has already started, so
            # we can't switch to an HTTP error code. Surface it as an SSE error
            # event and close cleanly rather than dropping the connection.
            logger.error("Inference failed during stream: %s", exc)
            yield _sse_event("error", f"AI inference failed: {exc}")
            yield "data: [DONE]\n\n"
            return

        # Hydrate market_estimate AFTER the tokens and report_card, per the
        # Stage 6 contract shared with the frontend.
        if market_estimate is not None:
            yield _sse_event("market_estimate", market_estimate.model_dump())

        # [DONE] fires last — only once every hydration event has been sent.
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            # Stop proxies (nginx, Cloud Run's frontend) from buffering the
            # stream, which would defeat token-by-token hydration.
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )