"""Unit tests for the Stage 2 keyword Query Planner (pure, no external deps)."""
from __future__ import annotations

import pytest

from services.query_planner import QUERY_ROUTING, classify_query, classify_query_sync


@pytest.mark.parametrize(
    "query, expected",
    [
        ("Should I get this for my dad?", "agentic"),
        ("Help me plan a complete camping kit", "planning"),
        ("What is the best magnesium supplement under 30 dollars?", "comparison"),
        ("What is the wattage and voltage of this device?", "factual"),
        ("Tell me about this product please", "comparison"),  # default fallback
    ],
)
def test_classify_query_types(query, expected):
    qt, routing = classify_query_sync(query)
    assert qt == expected
    assert routing is QUERY_ROUTING[expected]


def test_routing_config_shape():
    for qt, routing in QUERY_ROUTING.items():
        assert set(routing) >= {"rag_top_k", "require_competitors", "output_emphasis"}
        assert isinstance(routing["rag_top_k"], int)
        assert isinstance(routing["require_competitors"], bool)


def test_comparison_and_planning_require_competitors():
    assert QUERY_ROUTING["comparison"]["require_competitors"] is True
    assert QUERY_ROUTING["planning"]["require_competitors"] is True
    assert QUERY_ROUTING["factual"]["require_competitors"] is False


@pytest.mark.asyncio
async def test_async_wrapper_matches_sync():
    assert await classify_query("compare these two") == classify_query_sync("compare these two")
