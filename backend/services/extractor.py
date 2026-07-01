"""Data Extraction Service.

Pulls product data from Amazon via the Rainforest API. The Apify path present
in earlier revisions is no longer wired up (extract_asin_data went single-source
in a prior fix) — the helpers were removed to keep the module honest with what
actually runs in production.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from config import settings
from models.request import ProductData

logger = logging.getLogger(__name__)

# Rainforest API endpoint. Kept as a module constant so the retry path and the
# competitor-search path can't drift.
_RAINFOREST_URL = "https://api.rainforestapi.com/request"
_REVIEW_TEXT_KEYS = (
    "body", "title", "review_text", "content", "text", "review", "comment", "description",
)
_REVIEW_NESTED_KEYS = ("value", "text", "body", "content")

# Demo fallback: a rich, hand-crafted sample used when there is no Rainforest
# key configured. Gated on both the ASIN AND the missing key so it can never
# override real data in a properly-configured deployment.
_DEMO_ASIN = "B09XS7JWHH"


def _extract_review_text(entry: Any) -> str:
    """Pull the review text out of a Rainforest review entry.

    Handles the schema drift between amazon.com (body: str) and amazon.in
    (body: {"value": "..."}), plus a handful of alternative field names seen
    across product types. Returns the first non-empty string found, or "".
    """
    if isinstance(entry, str):
        return entry.strip()
    if not isinstance(entry, dict):
        return ""
    for key in _REVIEW_TEXT_KEYS:
        raw = entry.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
        if isinstance(raw, dict):
            for sub in _REVIEW_NESTED_KEYS:
                nested = raw.get(sub)
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
    return ""


async def _fetch_rainforest_reviews(
    client: httpx.AsyncClient, asin: str, params: dict
) -> list[str]:
    """Hit the Rainforest /reviews endpoint once, with one retry on failure.

    Extracted into its own coroutine so the primary + retry share exactly the
    same parsing logic (previously duplicated inline).
    """
    reviews: list[str] = []
    for attempt in (1, 2):
        try:
            resp = await client.get(_RAINFOREST_URL, params=params)
        except Exception as exc:
            logger.warning(
                "Rainforest /reviews attempt %d exception for %s: %s",
                attempt, asin, exc,
            )
            if attempt == 1:
                await asyncio.sleep(3)
                continue
            return reviews
        if resp.status_code == 200:
            try:
                for entry in resp.json().get("reviews", []):
                    text = entry.get("body") or entry.get("title")
                    if text:
                        reviews.append(text)
                if reviews:
                    logger.info(
                        "Rainforest /reviews: fetched %d reviews for %s (attempt %d)",
                        len(reviews), asin, attempt,
                    )
                    return reviews
            except Exception as exc:
                logger.warning(
                    "Failed to parse Rainforest reviews payload for %s: %s", asin, exc,
                )
        else:
            logger.warning(
                "Rainforest /reviews returned %s for %s (attempt %d)",
                resp.status_code, asin, attempt,
            )
        if attempt == 1:
            await asyncio.sleep(3)
    return reviews


def _extract_inline_reviews(product: dict, asin: str) -> list[str]:
    """Fallback: extract reviews from the product page payload.

    Rainforest sometimes returns reviews inline on the product endpoint even
    when the /reviews endpoint 503s. We defensively scan every field name we've
    seen across amazon.com / amazon.in / amazon.co.uk product schemas.
    """
    inline = product.get("top_reviews") or product.get("customer_reviews") or []
    logger.info(
        "Falling back to inline reviews for %s: top=%d customer=%d",
        asin,
        len(product.get("top_reviews") or []),
        len(product.get("customer_reviews") or []),
    )
    reviews: list[str] = []
    for entry in inline:
        text = _extract_review_text(entry)
        if text:
            reviews.append(text)
    if not reviews:
        review_related_keys = [
            k for k in product.keys() if "review" in k.lower() or "rating" in k.lower()
        ]
        logger.warning(
            "No reviews found for %s from any source. Review-related keys on product: %s",
            asin, review_related_keys,
        )
    return reviews


def _demo_product(asin: str) -> ProductData:
    """Rich demo ProductData used only when running without a Rainforest key."""
    return ProductData(
        asin=asin,
        title=(
            "Beats Fit Pro - True Wireless Noise Cancelling Earbuds - Apple H1 "
            "Headphone Chip, Compatible with Apple & Android, Class 1 Bluetooth, "
            "Built-in Microphone, 6 Hours of Listening Time - Black"
        ),
        bullet_points=[
            "Flexible, secure-fit wingtips for all-day comfort and stability during workouts",
            "Custom acoustic platform delivers powerful, balanced sound",
            "Spatial Audio with dynamic head tracking for immersive music, movies, and games",
            "Three distinct listening modes: Active Noise Cancelling, Transparency Mode, and Adaptive EQ",
            "Enhanced by the Apple H1 chip for Automatic Switching, Audio Sharing, and 'Hey Siri'",
            "Sweat and water resistant (IPX4-rated) earbuds",
            "Up to 6 hours of listening time (up to 24 hours combined with pocket-sized charging case)",
        ],
        description=(
            "Equipped with comfortable, secure-fit wingtips that flex to fit your ear. "
            "The universal wingtip design was put to the ultimate test by athletes of all "
            "kinds so you can trust these earbuds will stay put through work days and workouts. "
            "Complete with pressure relieving vents, you can comfortably wear these earbuds all "
            "day long. Beats Fit Pro is engineered to deliver powerful, balanced sound via a "
            "custom acoustic platform that stays with you through your daily activities."
        ),
        reviews=[
            "These are the absolute best earbuds for the gym! I run 5 miles a day and they never fall out thanks to the wingtips. The sweat resistance is legit.",
            "Sound quality is amazing with strong bass. ANC blocks out the gym music easily.",
            "Battery life is pretty good, but I wish the case had wireless charging. They stay in my ears during heavy lifts though.",
            "Love the integration with my iPhone. Siri works flawlessly while I'm on the treadmill.",
            "A bit uncomfortable after 3 hours, but for a 1-hour gym session they are perfect.",
        ],
        qa=[
            {"question": "Are these good for sweaty gym workouts?", "answer": "Yes, they are IPX4 sweat and water resistant and the wingtips keep them secure."},
            {"question": "Do they work with Android?", "answer": "Yes, there is a Beats app for Android that lets you customize the controls and ANC."},
            {"question": "Can I run a marathon with these?", "answer": "Battery lasts 6 hours with ANC on, so yes they will last a marathon."},
        ],
        bsr=142,
        category="Electronics > Headphones > Earbuds",
        price=199.95,
        rating=4.5,
        review_count=12450,
    )


async def extract_asin_data(asin: str) -> ProductData:
    """Extract product data for a single ASIN using the Rainforest API."""
    # Demo-mode fallback: only fires when the request is for the specific demo
    # ASIN AND the operator hasn't configured Rainforest. Any real deployment
    # with a key will always hit the live API.
    if asin.upper() == _DEMO_ASIN and not settings.rainforest_api_key:
        logger.info("Using rich demo data for target ASIN %s (no Rainforest key)", asin)
        return _demo_product(asin)

    if settings.rainforest_api_key:
        return await _extract_via_rainforest(asin, settings.rainforest_api_key)

    raise RuntimeError(
        "No extraction API configured. Set RAINFOREST_API_KEY in .env"
    )


async def _extract_via_rainforest(asin: str, api_key: str) -> ProductData:
    """Extract product data using the Rainforest API."""
    params_product = {
        "api_key": api_key,
        "type": "product",
        "amazon_domain": settings.amazon_domain,
        "asin": asin,
    }
    params_reviews = {
        "api_key": api_key,
        "type": "reviews",
        "amazon_domain": settings.amazon_domain,
        "asin": asin,
        "max_page": "2",
    }

    async with httpx.AsyncClient(timeout=60) as client:
        logger.info("Fetching Rainforest API data for ASIN %s", asin)

        product_task = client.get(_RAINFOREST_URL, params=params_product)
        reviews_task = _fetch_rainforest_reviews(client, asin, params_reviews)
        prod_resp, reviews = await asyncio.gather(
            product_task, reviews_task, return_exceptions=True
        )

        if isinstance(prod_resp, Exception):
            raise RuntimeError(f"Rainforest API product request failed: {prod_resp}") from prod_resp
        prod_resp.raise_for_status()
        prod_data = prod_resp.json()

        if "product" not in prod_data:
            message = prod_data.get("request_info", {}).get("message", "")
            raise ValueError(
                f"Rainforest API returned no product data for {asin}. Is it a valid ASIN? Response: {message}"
            )

        product = prod_data["product"]

        if isinstance(reviews, Exception):
            logger.warning("Reviews task raised for %s: %s", asin, reviews)
            reviews = []

        # Fallback to inline reviews on the product page if the reviews endpoint
        # returned nothing usable.
        if not reviews:
            reviews = _extract_inline_reviews(product, asin)

        # Extract Q&A
        qa = [
            {"question": q.get("question", ""), "answer": q.get("answer", "")}
            for q in product.get("questions_and_answers", [])
        ]

        # Parse Price (buybox winner)
        price_raw = (
            product.get("buybox_winner", {}).get("price", {}).get("value", 0.0)
        )

        # Parse BSR (first entry only — the most specific category rank)
        bsr_list = product.get("bestsellers_rank", [])
        bsr: Optional[int] = bsr_list[0].get("rank") if bsr_list else None

        # Categories (join breadcrumbs)
        cat_list = product.get("categories", [])
        category = (
            " > ".join(c.get("name", "") for c in cat_list) if cat_list else "Unknown"
        )

        logger.info("Successfully extracted %s via Rainforest API", asin)
        return ProductData(
            asin=asin,
            title=product.get("title", f"Unknown ASIN {asin}"),
            bullet_points=product.get("feature_bullets", []),
            description=product.get("description", ""),
            reviews=reviews[:100],
            qa=qa,
            bsr=bsr,
            category=category,
            price=float(price_raw) if price_raw else 0.0,
            rating=product.get("rating", 0.0),
            review_count=product.get("ratings_total", 0),
        )


async def search_competitors(query: str, amazon_domain: str) -> list[str]:
    """Search for the top competitor ASINs for a given query."""
    api_key = settings.rainforest_api_key
    if not api_key:
        return []

    params = {
        "api_key": api_key,
        "type": "search",
        "amazon_domain": amazon_domain,
        "search_term": query,
    }

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(_RAINFOREST_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
            results = data.get("search_results", [])
            return [r["asin"] for r in results[:5] if "asin" in r]
    except Exception as exc:
        logger.warning("Competitor discovery failed: %s", exc)
        return []


async def extract_multiple(asins: list[str]) -> list[ProductData]:
    """Extract data for multiple ASINs concurrently.

    Returns a stub ProductData with a "[Extraction failed" title for each ASIN
    that failed so the pipeline can continue and the router can decide whether
    to abort or hide that entry.
    """
    results = await asyncio.gather(
        *[extract_asin_data(asin) for asin in asins],
        return_exceptions=True,
    )
    products: list[ProductData] = []
    for asin, result in zip(asins, results):
        if isinstance(result, Exception):
            logger.error("Failed to extract ASIN %s: %s", asin, result)
            products.append(ProductData(asin=asin, title=f"[Extraction failed for {asin}]"))
        else:
            products.append(result)  # type: ignore[arg-type]
    return products
                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          