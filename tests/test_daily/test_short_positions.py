"""Positions courtes : revue en miroir, clôture par BUY, pas d'achat d'allocation."""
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


def _bars(closes):
    return pd.DataFrame({"close": np.asarray(closes, dtype=float)})


UPTREND = np.linspace(80, 120, 60)
DOWNTREND = np.linspace(120, 80, 60)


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


def test_short_stop_loss_still_closes():
    # plpc Alpaca déjà orienté : -27 % = le prix a monté contre le short.
    d = review_position({"qty": -111, "unrealized_plpc": -0.27}, _bars(UPTREND))
    assert d["decision"] == "SELL" and d["side"] == "short"


def test_short_losing_with_price_above_sma20_closes():
    closes = np.r_[np.full(40, 100.0), np.linspace(100, 110, 20)]
    d = review_position({"qty": -10, "unrealized_plpc": -0.06}, _bars(closes))
    assert d["decision"] == "SELL"


def test_short_losing_but_price_falling_is_not_closed_by_trend_rule():
    # Ancien bug : « prix < SMA20 » était lu comme baissier = vente, alors que
    # c'est favorable au short.
    closes = np.r_[np.full(40, 100.0), np.linspace(100, 90, 20)]
    d = review_position({"qty": -10, "unrealized_plpc": -0.06}, _bars(closes))
    assert d["decision"] == "HOLD"


def test_winning_short_never_buy_more():
    d = review_position({"qty": -10, "unrealized_plpc": 0.30}, _bars(DOWNTREND))
    assert d["decision"] == "HOLD"
    d = review_position({"qty": -10, "unrealized_plpc": 0.30}, _bars(UPTREND))
    assert d["decision"] == "HOLD"


def test_long_behaviour_unchanged_and_tagged():
    d = review_position({"qty": 10, "unrealized_plpc": 0.08}, _bars(UPTREND))
    assert d["decision"] == "BUY_MORE" and d["side"] == "long"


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
    short_decision = review_position({"qty": -10, "unrealized_plpc": 0.30}, _bars(DOWNTREND))
    assert rank_candidates(signals, ["S", "N"], {"S": short_decision}, 5) == ["N"]
