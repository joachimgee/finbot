"""Tests des étapes du run quotidien (extraites du daemon)."""
import numpy as np
import pandas as pd
import pytest

from financial_analyzer.daily import (
    buy_budget,
    count_decisions,
    liquid_symbols,
    max_position_value,
    select_target,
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


# --- position_review (rotation) ----------------------------------------------

def test_rotation_keeps_target_sells_the_rest():
    positions = [{"symbol": "IN", "qty": 10}, {"symbol": "OUT", "qty": 5}]
    d = review_positions(positions, target_symbols=["IN"], priced_symbols=["IN", "OUT"])
    assert d["IN"]["decision"] == "HOLD"
    assert d["OUT"]["decision"] == "SELL"
    assert count_decisions(d) == {"SELL": 1, "HOLD": 1, "BUY_MORE": 0}


def test_position_without_prices_is_held_not_sold_blind():
    d = review_position({"symbol": "X", "qty": 3}, target_symbols=[], priced_symbols=[])
    assert d["decision"] == "HOLD"


def test_priced_position_outside_universe_is_sold():
    """Sortie de l'univers liquide = hors cible -> vendue, comme dans la simulation."""
    d = review_position({"symbol": "X", "qty": 3}, target_symbols=["A"], priced_symbols=["X", "A"])
    assert d["decision"] == "SELL"


def test_no_stop_loss_anymore():
    """H4 : les stops ont été retirés -> une grosse perte ne déclenche rien seule."""
    d = review_position({"symbol": "X", "qty": 3, "unrealized_plpc": -0.5},
                        target_symbols=["X"], priced_symbols=["X"])
    assert d["decision"] == "HOLD"


# --- scoring -----------------------------------------------------------------

def test_merge_fused_score_default_uses_fused_only_and_copies_sources():
    row = pd.Series({"composite_score": 0.8, "confidence": 0.7,
                     "momentum_12_1_score": 0.9, "momentum_12_1_confidence": 0.7})
    out = merge_fused_score({"composite_score": 0.4}, row, ["momentum_12_1", "technical"])
    assert out["composite_score"] == pytest.approx(0.8)  # score pro non validé : poids 0
    assert out["momentum_12_1_score"] == 0.9
    assert "technical_score" not in out


def test_merge_fused_score_explicit_blend():
    row = pd.Series({"composite_score": 0.8, "confidence": 0.7})
    out = merge_fused_score({"composite_score": 0.4}, row, [], fused_share=0.7)
    assert out["composite_score"] == pytest.approx(0.7 * 0.8 + 0.3 * 0.4)


# --- allocation --------------------------------------------------------------

def test_target_position_count_is_validated_constant():
    # H5 (VALIDATION_2026-12.md) : 15 positions, plus d'heuristique non testée.
    assert target_position_count() == 15

def test_rank_candidates_excludes_held_and_ignores_confidence():
    df = pd.DataFrame({
        "symbol": ["A", "B", "C", "D"],
        "composite_score": [0.9, 0.8, 0.7, 0.6],
        "confidence": [0.1, 0.1, 0.1, 0.99],  # la confiance (non validée) ne compte plus
    })
    decisions = {"A": {"decision": "HOLD"}}
    assert rank_candidates(df, ["A", "B", "C", "D"], decisions, 2) == ["B", "C"]
    assert rank_candidates(df, ["A"], decisions, 5) == []
    assert rank_candidates(df, ["C"], {}, 0) == []


def test_select_target_top_n_by_score():
    df = pd.DataFrame({"symbol": ["A", "B", "C"], "composite_score": [0.2, 0.9, 0.5]})
    assert select_target(df, 2) == ["B", "C"]
    assert select_target(df, 0) == []


def test_liquid_symbols_ranks_by_dollar_volume_and_filters_price():
    def bars(price, vol):
        return pd.DataFrame({"close": np.full(70, price), "volume": np.full(70, vol)})
    universe = {"BIG": bars(100, 1e6), "MID": bars(50, 1e6), "PENNY": bars(2, 1e9),
                "SMALL": bars(10, 1e3)}
    assert liquid_symbols(universe, size=2) == ["BIG", "MID"]
    assert "PENNY" not in liquid_symbols(universe, size=10)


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
