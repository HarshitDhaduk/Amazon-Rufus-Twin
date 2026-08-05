"""Unit tests for the BSR -> sales -> revenue market model."""
from __future__ import annotations

from models.request import ProductData
from services.market_model import _get_constant, estimate_market_size


def _product(asin, bsr, price, category="Electronics"):
    return ProductData(asin=asin, title=f"Item {asin}", bsr=bsr, price=price, category=category)


def test_get_constant_known_and_default():
    assert _get_constant("Electronics") == 60_000
    assert _get_constant("totally unknown category xyz") == 40_000  # default


def test_estimate_filters_invalid_and_sorts():
    products = [
        _product("A000000001", bsr=100, price=50.0),
        _product("A000000002", bsr=None, price=20.0),   # no BSR -> filtered
        _product("A000000003", bsr=0, price=10.0),       # zero BSR -> filtered
        _product("A000000004", bsr=10, price=25.0),
    ]
    est = estimate_market_size(products, currency="USD")
    assert len(est.products_breakdown) == 2
    # sorted ascending by BSR -> the bsr=10 product comes first
    assert est.products_breakdown[0].bsr == 10
    assert est.top10_revenue > 0
    assert est.total_market_revenue > 0


def test_currency_symbol_propagates():
    est = estimate_market_size([_product("A000000001", 100, 50.0)], currency="INR")
    assert est.currency == "INR"
    assert est.currency_symbol == "₹"
    assert est.products_breakdown[0].currency_symbol == "₹"


def test_unknown_currency_defaults_to_dollar():
    est = estimate_market_size([_product("A000000001", 100, 50.0)], currency="ZZZ")
    assert est.currency_symbol == "$"
