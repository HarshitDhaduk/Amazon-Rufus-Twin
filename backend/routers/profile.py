"""/profile router — standalone persona extraction endpoint.

Allows the frontend to preview a shopper's persona before running a full
analysis.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter
from pydantic import BaseModel, field_validator

from models.request import PersonaContext
from services.persona_synthesizer import synthesize_persona
from services.profile_scraper import scrape_amazon_profile
from url_guard import normalize_amazon_profile_url

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/profile", tags=["profile"])


class ProfileExtractRequest(BaseModel):
    profile_url: str
    currency: str = "USD"

    @field_validator("profile_url")
    @classmethod
    def _validate_profile_url(cls, v: str) -> str:
        """Only accept http(s) URLs on an Amazon storefront domain.

        Mirrors the validator on AnalyzeRequest.amazon_profile_url: the URL is
        handed to a server-side scraper, so an unvalidated value is an SSRF
        vector (cloud metadata endpoints, localhost, file://, …). The scraper
        enforces the same rule as defense in depth, but validating at the
        request boundary returns a clear 422 instead of a silent Guest-Mode
        fallback.
        """
        return normalize_amazon_profile_url(v)


@router.post("/extract", response_model=PersonaContext)
async def extract_profile(req: ProfileExtractRequest) -> PersonaContext:
    """
    Extract and synthesize a shopper persona from a public Amazon profile URL.
    Returns a PersonaContext. Sets is_fallback=True if the profile is private
    or scraping fails.
    """
    logger.info("Profile extract request: url=%s…", req.profile_url[:60])
    signals = await scrape_amazon_profile(req.profile_url)
    return await synthesize_persona(signals, currency=req.currency)
