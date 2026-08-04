"""Tests for request-model validation, including the SSRF-hardening URL check."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from models.request import AnalyzeRequest, MarketSizeRequest

VALID = dict(target_asin="B08N5WRWNW", query="what is the best option for travel use")


def test_accepts_amazon_profile_url():
    req = AnalyzeRequest(**VALID, amazon_profile_url="https://www.amazon.com/gp/profile/abc")
    assert req.amazon_profile_url.startswith("https://www.amazon.com")


def test_accepts_schemeless_amazon_url_and_adds_https():
    req = AnalyzeRequest(**VALID, amazon_profile_url="amazon.in/gp/profile/abc")
    assert req.amazon_profile_url.startswith("https://amazon.in")


def test_none_profile_url_is_allowed():
    assert AnalyzeRequest(**VALID, amazon_profile_url=None).amazon_profile_url is None


def test_empty_profile_url_degrades_to_none():
    """An empty string means "not supplied" -> Guest Mode, not a 422."""
    assert AnalyzeRequest(**VALID, amazon_profile_url="").amazon_profile_url is None
    assert AnalyzeRequest(**VALID, amazon_profile_url="   ").amazon_profile_url is None


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://localhost:8000/admin",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "https://evil.example.com/amazon.com",
        # Regression: these defeated the old `".amazon." in f".{host}"` check
        # and reached the server-side scraper. See tests/test_url_guard.py.
        "https://evil.amazon.attacker.com/",
        "https://amazon.com.attacker.com/",
        "https://fakeamazon.com/",
    ],
)
def test_rejects_non_amazon_or_unsafe_urls(bad_url):
    with pytest.raises(ValidationError):
        AnalyzeRequest(**VALID, amazon_profile_url=bad_url)


def test_invalid_asin_rejected():
    with pytest.raises(ValidationError):
        AnalyzeRequest(target_asin="too-short", query="a valid length query here")


def test_market_request_currency_default_and_override():
    assert MarketSizeRequest(asins=["B08N5WRWNW"]).currency == "USD"
    assert MarketSizeRequest(asins=["B08N5WRWNW"], currency="GBP").currency == "GBP"


# ── MarketSizeRequest ASIN validation ─────────────────────────────────────────
# These values are forwarded into upstream API query parameters, so the market
# endpoint must apply the same ASIN pattern as AnalyzeRequest rather than
# accepting free-form strings.

def test_market_request_normalizes_asin_case_and_whitespace():
    assert MarketSizeRequest(asins=[" b08n5wrwnw "]).asins == ["B08N5WRWNW"]


@pytest.mark.parametrize(
    "bad_asin",
    [
        "too-short",
        "B08N5WRWNW1",          # 11 chars
        "B08N5WRWN",            # 9 chars
        "B08N5WRW!W",           # illegal character
        "../../etc/passwd",
        "B08N5WRWNW&type=x",    # query-param injection attempt
        "",
    ],
)
def test_market_request_rejects_invalid_asins(bad_asin):
    with pytest.raises(ValidationError):
        MarketSizeRequest(asins=[bad_asin])


def test_market_request_rejects_when_any_asin_invalid():
    with pytest.raises(ValidationError):
        MarketSizeRequest(asins=["B08N5WRWNW", "not-an-asin"])
