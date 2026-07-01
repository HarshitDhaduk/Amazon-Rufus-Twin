"""/profile router — standalone persona extraction endpoint.

Allows the frontend to preview a shopper's persona before running a full
analysis.
"""
from __future__ import annotations

import logging
from urllib.parse import urlparse

from fastapi import APIRouter
from pydantic import BaseModel, field_validator

from models.request import PersonaContext
from services.persona_synthesizer import synthesize_persona
from services.profile_scraper import scrape_amazon_profile

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/profile", tags=["profile"])


class ProfileExtractRequest(BaseModel):
    profile_url: str
    currency: str = "USD"

    @field_validator("profile_url")
    @classmethod
    def _validate_profile_url(cls, v: str) -> str:
        """Only accept http(s) URLs on an Amazon domain.

        Mirrors the SSRF-hardening validator on AnalyzeRequest.amazon_profile_url:
        the URL is handed to a server-side scraper, so an unvalidated value is
        an SSRF vector (internal metadata endpoints, file://, localhost, etc.).
        The scraper enforces the same rule as defense in depth, but validating
        at the request boundary gives a clearer 422 error and keeps the API
