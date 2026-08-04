"""Shared Amazon-URL allowlist used to block SSRF at every entry point.

Profile URLs supplied by callers are fetched server-side by the Apify crawler,
so an unvalidated value is a straightforward SSRF vector (cloud metadata
endpoints, localhost admin panels, file://, internal services).

This module is the single source of truth for "is this an Amazon URL?". The
rule previously lived inline in three places and had already drifted; keeping
one implementation means a fix lands everywhere at once.

Why not a substring test: the earlier check was

    ".amazon." in f".{host}"

which is a substring match against an attacker-controlled string, so
``evil.amazon.attacker.com`` and ``amazon.com.attacker.com`` both passed. Host
matching must be anchored to the *end* of the hostname against a known set of
registrable domains.
"""
from __future__ import annotations

from urllib.parse import urlparse

# Amazon's storefront domains. Matching is anchored: a host is allowed only if
# it equals one of these or is a subdomain of one (e.g. "www.amazon.co.uk").
ALLOWED_AMAZON_DOMAINS: frozenset[str] = frozenset({
    "amazon.com",
    "amazon.ca",
    "amazon.com.mx",
    "amazon.com.br",
    "amazon.co.uk",
    "amazon.de",
    "amazon.fr",
    "amazon.it",
    "amazon.es",
    "amazon.nl",
    "amazon.se",
    "amazon.pl",
    "amazon.com.be",
    "amazon.ie",
    "amazon.in",
    "amazon.co.jp",
    "amazon.cn",
    "amazon.sg",
    "amazon.com.au",
    "amazon.ae",
    "amazon.sa",
    "amazon.eg",
    "amazon.com.tr",
})

_ALLOWED_SCHEMES = ("http", "https")


def is_allowed_amazon_url(url: str) -> bool:
    """Return True only for http(s) URLs whose host is an Amazon storefront.

    The hostname is compared against ALLOWED_AMAZON_DOMAINS with an anchored
    match — exact equality or a dot-prefixed suffix — so lookalike hosts that
    merely *contain* "amazon" are rejected.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        # urlparse raises on malformed IPv6 literals, e.g. "http://[::1".
        return False

    if parsed.scheme not in _ALLOWED_SCHEMES:
        return False

    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False

    return any(
        host == domain or host.endswith(f".{domain}")
        for domain in ALLOWED_AMAZON_DOMAINS
    )


def normalize_amazon_profile_url(value: str) -> str:
    """Normalize and validate a user-supplied Amazon profile URL.

    Accepts scheme-less input ("amazon.in/gp/profile/...") by assuming https.
    Returns the normalized URL, or raises ValueError with a caller-safe message
    so FastAPI surfaces a clear 422 rather than a generic failure.
    """
    candidate = value.strip()
    if not candidate:
        raise ValueError("Profile URL must not be empty.")

    if "://" not in candidate:
        candidate = f"https://{candidate}"

    parsed = urlparse(candidate)
    if parsed.scheme not in _ALLOWED_SCHEMES:
        raise ValueError("Profile URL must use http or https.")

    if not is_allowed_amazon_url(candidate):
        raise ValueError(
            "Profile URL must point to an Amazon storefront domain "
            "(for example amazon.com or amazon.in)."
        )

    return candidate
