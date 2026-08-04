"""Tests for the shared Amazon-URL allowlist (SSRF guard).

The regression this file exists for: the previous implementation ended with

    ".amazon." in f".{host}"

a substring test against an attacker-controlled hostname. Hosts such as
``evil.amazon.attacker.com`` and ``amazon.com.attacker.com`` satisfied it and
were forwarded to the server-side scraper. The bypass cases below are the
point of this module — keep them.
"""
from __future__ import annotations

import pytest

from url_guard import is_allowed_amazon_url, normalize_amazon_profile_url


# ── Hosts that must be accepted ───────────────────────────────────────────────

@pytest.mark.parametrize(
    "url",
    [
        "https://amazon.com/gp/profile/abc",
        "https://www.amazon.com/gp/profile/abc",
        "http://amazon.com/gp/profile/abc",
        "https://amazon.in/gp/profile/abc",
        "https://www.amazon.co.uk/gp/profile/abc",
        "https://amazon.com.au/gp/profile/abc",
        "https://smile.amazon.de/gp/profile/abc",
        "https://AMAZON.COM/gp/profile/abc",          # case-insensitive host
        "https://amazon.com./gp/profile/abc",         # fully-qualified trailing dot
    ],
)
def test_allows_genuine_amazon_hosts(url):
    assert is_allowed_amazon_url(url) is True


# ── The bypasses that motivated this module ───────────────────────────────────

@pytest.mark.parametrize(
    "url",
    [
        # Subdomain-position lookalikes: "amazon" appears as a label but the
        # registrable domain belongs to the attacker.
        "https://evil.amazon.attacker.com/",
        "https://amazon.com.attacker.com/",
        "https://x.amazon.evil.co/",
        "https://notamazon.com/",
        "https://amazon.com.evil.net/gp/profile/abc",
        # Suffix without the dot boundary.
        "https://fakeamazon.com/",
        "https://myamazon.in/",
    ],
)
def test_rejects_lookalike_hosts(url):
    assert is_allowed_amazon_url(url) is False


# ── SSRF targets ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/admin",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",       # AWS IMDS
        "http://metadata.google.internal/computeMetadata/v1/",  # GCP metadata
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
        "ftp://amazon.com/",                               # right host, wrong scheme
        "javascript:alert(1)",
        "",
    ],
)
def test_rejects_ssrf_targets_and_bad_schemes(url):
    assert is_allowed_amazon_url(url) is False


def test_malformed_url_does_not_raise():
    # urlparse raises ValueError on some malformed IPv6 literals; the guard must
    # return False rather than propagating and 500-ing the request.
    assert is_allowed_amazon_url("http://[::1") is False


# ── normalize_amazon_profile_url ──────────────────────────────────────────────

def test_normalize_adds_https_to_schemeless_input():
    assert normalize_amazon_profile_url("amazon.in/gp/profile/abc") == (
        "https://amazon.in/gp/profile/abc"
    )


def test_normalize_strips_surrounding_whitespace():
    assert normalize_amazon_profile_url("  https://amazon.com/x  ") == (
        "https://amazon.com/x"
    )


@pytest.mark.parametrize(
    "bad", ["", "   ", "https://evil.amazon.attacker.com/", "file:///etc/passwd"]
)
def test_normalize_raises_on_invalid(bad):
    with pytest.raises(ValueError):
        normalize_amazon_profile_url(bad)
