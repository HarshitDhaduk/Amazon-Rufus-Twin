"""Unit tests for the UGC contradiction detector (pure, no external deps)."""
from __future__ import annotations

from services.ugc_analyzer import (
    detect_review_contradictions,
    format_contradictions_for_context,
)


def test_no_reviews_returns_empty():
    assert detect_review_contradictions(["durable build"], []) == []


def test_no_bullets_returns_empty():
    assert detect_review_contradictions([], ["it broke after a week"]) == []


def test_detects_durability_contradiction():
    bullets = ["Extremely durable aluminium body"]
    reviews = [
        "It broke after two days",
        "Cracked on arrival, feels cheap",
        "Great product, love it",
        "Flimsy and cheaply made",
    ]
    out = detect_review_contradictions(bullets, reviews, threshold_pct=10.0)
    assert out, "expected at least one contradiction"
    top = out[0]
    assert top.claim == "durable"
    assert top.review_count >= 3
    assert top.total_reviews == 4
    assert top.severity in {"medium", "high"}
    assert top.sample_phrases


def test_threshold_suppresses_small_clusters():
    bullets = ["durable build"]
    reviews = ["it broke"] + ["works great"] * 99  # 1% contradiction
    assert detect_review_contradictions(bullets, reviews, threshold_pct=10.0) == []


def test_format_contradictions_xml():
    bullets = ["durable build"]
    reviews = ["broke", "cracked", "flimsy", "great"]
    out = detect_review_contradictions(bullets, reviews, threshold_pct=10.0)
    xml = format_contradictions_for_context(out)
    assert "<UGCContradictions>" in xml
    assert "Contradiction claim=" in xml
    assert format_contradictions_for_context([]) == ""
