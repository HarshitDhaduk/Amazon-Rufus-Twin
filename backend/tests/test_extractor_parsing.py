"""Tests for Rainforest payload parsing in services.extractor.

Regression context: `_extract_review_text` was written to absorb Rainforest's
schema drift across storefronts — on amazon.in a review's `body` is
``{"value": "..."}`` rather than a plain string — but the /reviews fetch path
never called it and used ``entry.get("body")`` directly. That put a dict into a
``list[str]``, failing ProductData validation and collapsing the whole ASIN into
an "[Extraction failed …]" stub. Since the frontend defaults to INR (→
amazon.in), the default configuration hit the broken path.
"""
from __future__ import annotations

import pytest

from models.request import ProductData
from services.extractor import _extract_inline_reviews, _extract_review_text


# ── _extract_review_text ──────────────────────────────────────────────────────

def test_extracts_plain_string_body():
    assert _extract_review_text({"body": "Great product"}) == "Great product"


def test_extracts_nested_value_body_amazon_in_schema():
    # The exact shape that used to break extraction on amazon.in.
    entry = {"body": {"value": "Works well in Indian summers"}}
    assert _extract_review_text(entry) == "Works well in Indian summers"


def test_falls_back_to_title_when_body_missing():
    assert _extract_review_text({"title": "Solid buy"}) == "Solid buy"


def test_prefers_body_over_title():
    assert _extract_review_text({"body": "the body", "title": "the title"}) == "the body"


def test_accepts_bare_string_entry():
    assert _extract_review_text("  just a string  ") == "just a string"


@pytest.mark.parametrize(
    "entry",
    [
        {},
        {"body": ""},
        {"body": "   "},
        {"body": {}},
        {"body": {"value": ""}},
        {"body": None},
        None,
        123,
    ],
)
def test_returns_empty_string_for_unusable_entries(entry):
    assert _extract_review_text(entry) == ""


def test_result_is_always_a_string_never_a_dict():
    """The core invariant. A dict leaking through fails ProductData validation."""
    for entry in [
        {"body": {"value": "nested"}},
        {"body": "flat"},
        {"title": "titled"},
        {"body": {}},
    ]:
        assert isinstance(_extract_review_text(entry), str)


# ── Integration with ProductData ──────────────────────────────────────────────

def test_nested_reviews_survive_productdata_validation():
    """End-to-end shape check: amazon.in payload -> ProductData without error."""
    raw_entries = [
        {"body": {"value": "First review"}},
        {"body": "Second review"},
        {"title": "Third review"},
        {"body": {"value": ""}},   # dropped
    ]
    texts = [t for t in (_extract_review_text(e) for e in raw_entries) if t]

    product = ProductData(asin="B08N5WRWNW", title="Test", reviews=texts)

    assert product.reviews == ["First review", "Second review", "Third review"]
    assert all(isinstance(r, str) for r in product.reviews)


# ── _extract_inline_reviews ───────────────────────────────────────────────────

def test_inline_reviews_handle_mixed_schemas():
    product = {
        "top_reviews": [
            {"body": {"value": "nested inline"}},
            {"body": "flat inline"},
        ]
    }
    assert _extract_inline_reviews(product, "B08N5WRWNW") == [
        "nested inline",
        "flat inline",
    ]


def test_inline_reviews_empty_when_no_review_fields():
    assert _extract_inline_reviews({"title": "no reviews here"}, "B08N5WRWNW") == []
