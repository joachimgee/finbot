"""Positions courtes : toujours clôturées (long-only), par un BUY, jamais achetées en allocation."""
import numpy as np
import pandas as pd
import pytest

from financial_analyzer.daily import (
    close_order_for_position,
    is_short,
    plan_buy_orders,
    rank_candidates,
    review_position,
)



@pytest.mark.parametrize("pos,expected", [
    ({"qty": -10}, True),
    ({"qty": "-3"}, True),
    ({"qty": 10}, False),
    ({"side": "short", "qty": 10}, True),   # side explicite prioritaire
    ({"side": "long", "qty": -1}, False),
    ({"qty": None}, False),
    ({}, False),
])
def test_is_short(pos, expected):
    assert is_short(pos) is expected


def test_legacy_short_is_always_closed():
    """Le daemon est long-only : un short hérité est clôturé, même s'il gagne."""
    for plpc in (-0.27, 0.0, 0.30):
        d = review_position({"symbol": "S", "qty": -10, "unrealized_plpc": plpc},
                            target_symbols=["S"], scored_symbols=["S"])
        assert d["decision"] == "SELL" and d["side"] == "short"


def test_long_in_target_is_tagged_long_and_held():
    d = review_position({"symbol": "L", "qty": 10}, target_symbols=["L"], scored_symbols=["L"])
    assert d["decision"] == "HOLD" and d["side"] == "long"


@pytest.mark.parametrize("qty,expected", [
    (19, ("sell", 19)),
    (19.0, ("sell", 19)),
    ("26", ("sell", 26)),
    (-12, ("buy", 12)),
    ("-111", ("buy", 111)),
    (10.6, ("sell", 10.6)),   # fractionnaire : quantité exacte, jamais arrondie
    (-0.2, ("buy", 0.2)),
])
def test_close_order_for_position(qty, expected):
    assert close_order_for_position(qty) == expected


@pytest.mark.parametrize("qty", [0, float("nan"), float("inf")])
def test_close_order_rejects_invalid_qty(qty):
    with pytest.raises(ValueError):
        close_order_for_position(qty)


def test_plan_buy_orders_skips_symbols_held_short():
    orders = plan_buy_orders(
        {"SHORTED": 0.5, "LONG": 0.5}, 10_000, {"SHORTED": 10.0, "LONG": 10.0},
        current_qty={"SHORTED": -50, "LONG": 100},
    )
    assert [o.symbol for o in orders] == ["LONG"]
    assert orders[0].qty == 400


def test_rank_candidates_excludes_held_shorts():
    signals = pd.DataFrame({"symbol": ["S", "N"], "composite_score": [0.9, 0.5], "confidence": [0.9, 0.5]})
    short_decision = review_position({"symbol": "S", "qty": -10}, ["S"], ["S"])
    assert rank_candidates(signals, ["S", "N"], {"S": short_decision}, 5) == ["N"]
