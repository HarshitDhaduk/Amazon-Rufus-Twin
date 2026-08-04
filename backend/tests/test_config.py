"""Tests for configuration parsing and required-secret validation."""
from __future__ import annotations

from config import Settings


def test_allowed_origins_list_parsing():
    s = Settings(allowed_origins="http://a.com, http://b.com ,, http://c.com")
    assert s.allowed_origins_list == ["http://a.com", "http://b.com", "http://c.com"]


def test_missing_required_keys_detected():
    s = Settings(google_api_key="", voyage_api_key="")
    assert set(s.missing_required_keys()) == {"GOOGLE_API_KEY", "VOYAGE_API_KEY"}


def test_no_missing_keys_when_present():
    s = Settings(google_api_key="x", voyage_api_key="y")
    assert s.missing_required_keys() == []


def test_sentry_pii_off_by_default():
    s = Settings()
    assert s.sentry_send_default_pii is False
    assert s.sentry_dsn == ""
