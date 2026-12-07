"""Tests des étapes du run quotidien (extraites du daemon)."""
import numpy as np
import pandas as pd
import pytest

from financial_analyzer.daily import (
    buy_budget,
    count_decisions,
    max_position_value,
    merge_fused_score,
    plan_buy_orders,
    rank_candidates,
    review_position,
    review_positions,
    submit_planned_orders,
    target_position_count,
    PlannedOrder,
)


def _bars(closes):
    return pd.DataFrame({"close": np.asarray(closes, dtype=float)})


# --- position_review ---------------------------------------------------------

def test_stop_loss_sells_regardless_of_trend():
    d = review_position({"unrealized_plpc": -0.09, "market_value": 100}, _bars(np.linspace(90, 110, 60)))
    assert d["decision"] == "SELL"


def test_loss_below_sma20_sells():
    closes = np.r_[np.full(40, 100.0), np.linspace(100, 90, 20)]
    d = review_position({"unrealized_plpc": -0.06}, _bars(closes))
    assert d["decision"] == "SELL"


def test_gain_in_uptrend_buys_more():
    d = review_position({"unrealized_plpc": 0.08}, _bars(np.linspace(80, 120, 60)))
    assert d["decision"] == "BUY_MORE"


def test_stable_position_holds():
    d = review_position({"unrealized_plpc": 0.01}, _bars(np.full(60, 100.0)))
    assert d["decision"] == "HOLD"


def test_insufficient_or_broken_data_holds_never_sells():
    assert review_position({"unrealized_plpc": -0.5}, None)["decision"] == "HOLD"
    assert review_position({"unrealized_plpc": -0.5}, _bars([1, 2, 3]))["decision"] == "HOLD"
    assert review_position({"unrealized_plpc": "garbage"}, _bars(np.ones(60)))["decision"] == "HOLD"


def test_review_positions_and_counts():
    positions = [
        {"symbol": "A", "unrealized_plpc": -0.2},
        {"symbol": "B", "unrealized_plpc": 0.0},
    ]
    bars = {"A": _bars(np.ones(60)), "B": _bars(np.ones(60))}
    decisions = review_positions(positions, bars)
    assert decisions["A"]["decision"] == "SELL"
    assert count_decisions(decisions) == {"SELL": 1, "HOLD": 1, "BUY_MORE": 0}


# --- scoring -----------------------------------------------------------------

def test_merge_fused_score_blends_70_30_and_copies_sources():
    row = pd.Series({"composite_score": 0.8, "confidence": 0.7,
                     "momentum_12_1_score": 0.9, "momentum_12_1_confidence": 0.7})
    out = merge_fused_score({"composite_score": 0.4}, row, ["momentum_12_1", "technical"])
    assert out["composite_score"] == pytest.approx(0.7 * 0.8 + 0.3 * 0.4)
    assert out["momentum_12_1_score"] == 0.9
    assert "technical_score" not in out


# --- allocation --------------------------------------------------------------

def test_target_position_count_bounds_and_factors():
    n, f = target_position_count(risk_score=50, equity=97_000, avg_confidence=0.35, risk_level="medium-high")
    assert n == int(25 * 1.2 * 1.2 * 1.0)
    assert f == {"risk_factor": 1.2, "equity_factor": 1.2, "confidence_factor": 1.0}
    assert target_position_count(90, 500, 0.1, "high")[0] == 15
    assert target_position_count(10, 1e6, 0.9, "low")[0] == 60


def test_rank_candidates_excludes_held_except_buy_more():
    df = pd.DataFrame({
        "symbol": ["A", "B", "C", "D"],
        "composite_score": [0.9, 0.8, 0.7, 0.6],
        "confidence": [0.5, 0.5, 0.5, 0.5],
    })
    decisions = {"A": {"decision": "HOLD"}, "B": {"decision": "BUY_MORE"}}
    assert rank_candidates(df, ["A", "B", "C", "D"], decisions, 2) == ["B", "C"]
    assert rank_candidates(df, ["A"], decisions, 5) == []
    assert rank_candidates(df, ["C"], {}, 0) == []


def test_buy_budget_uses_cash_not_equity():
    # equity 100k dont 80k investis : 100k*0.98 - 80k = 18k
    assert buy_budget(cash=20_000, equity=100_000, gross_exposure=80_000) == pytest.approx(18_000)
    assert buy_budget(cash=500, equity=100_000) == 500.0
    assert buy_budget(cash=0, equity=100_000) == 0.0


def test_buy_budget_ignores_short_sale_proceeds():
    # Short de 30k : le cash (130k) inclut le produit de la vente à découvert,
    # mais l'exposition brute (30k) réduit la marge disponible -> 68k, pas 130k.
    assert buy_budget(cash=130_000, equity=100_000, gross_exposure=30_000) == pytest.approx(68_000)


def test_max_position_value():
    assert max_position_value(97_000, 36) == pytest.approx(97_000 / 36)
    assert max_position_value(1_000, 0) == 1_000


# --- orders ------------------------------------------------------------------

def test_plan_buy_orders_never_sells():
    orders = plan_buy_orders(
        weights={"A": 0.5, "B": 0.5, "C": 0.0},
        budget=10_000,
        prices={"A": 100.0, "B": 50.0, "C": 10.0},
        current_qty={"B": 500},  # BUY_MORE déjà au-dessus de sa cible
    )
    assert orders == [PlannedOrder("A", 50, "buy", 100.0)]


def test_plan_buy_orders_caps_each_line():
    """Cas du dry-run réel : 4 achats, 95k de budget -> plafond ~2,7k par ligne."""
    cap = max_position_value(97_000, 36)
    orders = plan_buy_orders(
        weights={"A": 0.25, "B": 0.25, "C": 0.25, "D": 0.25},
        budget=95_000,
        prices={"A": 50.0, "B": 20.0, "C": 10.0, "D": 100.0},
        max_position_value=cap,
    )
    for o in orders:
        assert o.qty * o.price <= cap + 1e-9


def test_plan_buy_orders_skips_penny_stocks():
    orders = plan_buy_orders({"FGL": 0.5, "OK": 0.5}, 10_000, {"FGL": 0.93, "OK": 20.0})
    assert [o.symbol for o in orders] == ["OK"]


def test_plan_buy_orders_skips_missing_or_bad_prices():
    assert plan_buy_orders({"A": 1.0}, 1000, {}) == []
    assert plan_buy_orders({"A": 1.0}, 1000, {"A": float("nan")}) == []
    assert plan_buy_orders({"A": 1.0}, 1000, {"A": 0.0}) == []


class _Gateway:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def submit(self, symbol, qty, side, price=None, order_type="market", dry_run=False):
        self.calls.append((symbol, qty, side, dry_run))
        if symbol in self.fail:
            raise RuntimeError("rejected")
        return {"status": "dry_run" if dry_run else "accepted"}


def test_submit_planned_orders_counts_and_forwards_dry_run():
    gw = _Gateway(fail={"B"})
    orders = [PlannedOrder("A", 1, "buy", 10.0), PlannedOrder("B", 2, "buy", 20.0)]
    assert submit_planned_orders(gw, orders, dry_run=True) == (1, 1)
    assert gw.calls == [("A", 1, "buy", True), ("B", 2, "buy", True)]
