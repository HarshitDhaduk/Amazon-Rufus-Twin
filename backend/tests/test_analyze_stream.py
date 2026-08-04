"""End-to-end tests for the /analyze SSE contract.

Regression context: commit 625bfa8 truncated routers/analyze.py mid-f-string,
deleting the tail of `event_generator` — the token loop, the market_estimate
hydration event, the terminal [DONE], and the `return StreamingResponse(...)`.
The module stopped parsing, so the whole backend failed to import.

These tests pin the event sequence that frontend/lib/api.ts consumes:

    persona → query_plan → token(s) → report_card → market_estimate → [DONE]

Every external service is stubbed, so nothing here touches the network, Gemini,
Voyage or ChromaDB.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from models.request import PersonaContext, ProductData, ProfileSignals
from models.response import (
    CompetitiveGap,
    MarketEstimate,
    ProductBreakdown,
    ReportCard,
    ScoreSection,
)

TARGET = "B08N5WRWNW"
QUERY = "what is the best option for travel use"


# ── Fixtures / stubs ──────────────────────────────────────────────────────────

def _report_card(asin: str = TARGET) -> ReportCard:
    return ReportCard(
        target_asin=asin,
        overall_aeo_score=72.5,
        contextual_completeness=ScoreSection(score=80.0, notes="Good coverage."),
        sentiment_alignment=ScoreSection(score=65.0, notes="Mostly aligned."),
        competitive_gap=CompetitiveGap(
            missing_attributes=["battery life"], competitor_advantage="Longer runtime."
        ),
        recommended_actions=["Add battery specs to bullets."],
    )


def _market_estimate() -> MarketEstimate:
    return MarketEstimate(
        category="Electronics",
        top10_revenue=30000.0,
        total_market_revenue=375000.0,
        products_breakdown=[
            ProductBreakdown(
                asin=TARGET, title="Test", bsr=100, price=50.0,
                monthly_sales=600.0, monthly_revenue=30000.0,
            )
        ],
    )


@pytest.fixture
def client(monkeypatch):
    """TestClient with every external dependency of the router stubbed out."""
    from routers import analyze as analyze_router

    async def fake_scrape(url):
        return ProfileSignals(scrape_success=False)

    async def fake_synthesize(signals, currency="USD"):
        return PersonaContext(is_fallback=True, currency=currency)

    async def fake_extract(asins):
        return [
            ProductData(asin=a, title=f"Product {a}", price=50.0, bsr=100)
            for a in asins
        ]

    async def fake_stream(target, competitors, query, persona):
        for word in ["Buy ", "this ", "one."]:
            yield f'data: {json.dumps({"type": "token", "content": word})}\n\n'
        payload = {"type": "report_card", "content": _report_card(target.asin).model_dump()}
        yield f"data: {json.dumps(payload)}\n\n"

    monkeypatch.setattr(analyze_router, "scrape_amazon_profile", fake_scrape)
    monkeypatch.setattr(analyze_router, "synthesize_persona", fake_synthesize)
    monkeypatch.setattr(analyze_router, "extract_multiple", fake_extract)
    monkeypatch.setattr(analyze_router, "stream_inference", fake_stream)
    monkeypatch.setattr(
        analyze_router, "estimate_market_size", lambda products, currency="USD": _market_estimate()
    )

    import main

    return TestClient(main.app)


def _parse_sse(body: str) -> list[dict | str]:
    """Split an SSE body into ordered payloads ([DONE] kept as a bare string)."""
    events: list[dict | str] = []
    for frame in body.split("\n\n"):
        line = frame.strip()
        if not line.startswith("data: "):
            continue
        data = line[len("data: "):].strip()
        events.append(data if data == "[DONE]" else json.loads(data))
    return events


def _types(events) -> list[str]:
    return [e if isinstance(e, str) else e["type"] for e in events]


# ── Tests ─────────────────────────────────────────────────────────────────────

def test_stream_returns_sse_content_type(client):
    resp = client.post("/analyze/stream", json={"target_asin": TARGET, "query": QUERY})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")


def test_stream_disables_proxy_buffering(client):
    """Without these, a proxy can buffer the stream and defeat token hydration."""
    resp = client.post("/analyze/stream", json={"target_asin": TARGET, "query": QUERY})
    assert resp.headers.get("x-accel-buffering") == "no"
    assert "no-cache" in resp.headers.get("cache-control", "")


def test_stream_event_order_matches_frontend_contract(client):
    resp = client.post("/analyze/stream", json={"target_asin": TARGET, "query": QUERY})
    types = _types(_parse_sse(resp.text))

    assert types[0] == "persona"
    assert types[1] == "query_plan"
    assert "token" in types
    # Ordering guarantees the frontend depends on.
    assert types.index("report_card") > types.index("token")
    assert types.index("market_estimate") > types.index("report_card")
    assert types[-1] == "[DONE]"


def test_stream_terminates_with_exactly_one_done(client):
    resp = client.post("/analyze/stream", json={"target_asin": TARGET, "query": QUERY})
    assert _types(_parse_sse(resp.text)).count("[DONE]") == 1


def test_stream_token_payloads_reassemble(client):
    resp = client.post("/analyze/stream", json={"target_asin": TARGET, "query": QUERY})
    tokens = [
        e["content"] for e in _parse_sse(resp.text)
        if isinstance(e, dict) and e["type"] == "token"
    ]
    assert "".join(tokens) == "Buy this one."


def test_stream_omits_market_estimate_when_not_requested(client):
    resp = client.post(
        "/analyze/stream",
        json={"target_asin": TARGET, "query": QUERY, "include_market_size": False},
    )
    types = _types(_parse_sse(resp.text))
    assert "market_estimate" not in types
    assert types[-1] == "[DONE]"


def test_stream_emits_error_and_done_when_extraction_fails(client, monkeypatch):
    """A failed extraction must still close the stream cleanly, not hang."""
    from routers import analyze as analyze_router

    async def failed_extract(asins):
        return [
            ProductData(asin=a, title=f"[Extraction failed for {a}]") for a in asins
        ]

    monkeypatch.setattr(analyze_router, "extract_multiple", failed_extract)

    resp = client.post("/analyze/stream", json={"target_asin": TARGET, "query": QUERY})
    events = _parse_sse(resp.text)
    types = _types(events)

    assert "error" in types
    assert "token" not in types
    assert types[-1] == "[DONE]"


def test_stream_surfaces_inference_failure_as_error_event(client, monkeypatch):
    """Inference blows up after headers are sent — must degrade to an SSE error."""
    from routers import analyze as analyze_router

    async def exploding_stream(target, competitors, query, persona):
        raise RuntimeError("gemini exploded")
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(analyze_router, "stream_inference", exploding_stream)

    resp = client.post("/analyze/stream", json={"target_asin": TARGET, "query": QUERY})
    events = _parse_sse(resp.text)
    types = _types(events)

    assert resp.status_code == 200
    assert "error" in types
    assert types[-1] == "[DONE]"
    err = next(e for e in events if isinstance(e, dict) and e["type"] == "error")
    assert "gemini exploded" in err["content"]


def test_stream_rejects_invalid_asin_before_streaming(client):
    resp = client.post("/analyze/stream", json={"target_asin": "bad", "query": QUERY})
    assert resp.status_code == 422


def test_stream_rejects_ssrf_profile_url(client):
    """The allowlist bypass must be refused at the request boundary."""
    resp = client.post(
        "/analyze/stream",
        json={
            "target_asin": TARGET,
            "query": QUERY,
            "amazon_profile_url": "https://evil.amazon.attacker.com/",
        },
    )
    assert resp.status_code == 422
