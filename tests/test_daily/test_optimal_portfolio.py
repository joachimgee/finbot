"""Portefeuille optimal adaptatif (H6) et ajustement des achats au budget."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from financial_analyzer.daily import (
    PlannedOrder,
    fit_orders_to_budget,
    optimal_target_weights,
)
from financial_analyzer.daily.optimal_portfolio import momentum_12_1_last

RESEARCH = Path(__file__).resolve().parents[2] / "scripts" / "research"


def _prices(n_days=300, n_sym=120, seed=0):
    rng = np.random.default_rng(seed)
    drift = rng.normal(0.0004, 0.0006, n_sym)
    rets = rng.normal(drift, 0.02, (n_days, n_sym))
    idx = pd.bdate_range("2024-01-01", periods=n_days)
    return pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx,
                        columns=[f"S{i:03d}" for i in range(n_sym)])


def test_weights_are_long_only_capped_and_sum_to_one():
    w = optimal_target_weights(_prices())
    assert not w.empty
    assert w.sum() == pytest.approx(1.0)
    assert (w > 0).all()
    assert w.max() <= 0.10 / (1 - 0.005 * len(w)) + 1e-6  # plafond, après renormalisation
    assert (w >= 0.005).all()


def test_number_of_lines_is_not_fixed():
    counts = {len(optimal_target_weights(_prices(seed=s))) for s in range(4)}
    assert all(10 <= c <= 150 for c in counts)


def test_prefers_strong_momentum():
    p = _prices()
    w = optimal_target_weights(p)
    mom = momentum_12_1_last(p)
    assert mom[w.index].mean() > mom.mean()


def test_insufficient_history_or_universe_returns_empty():
    assert optimal_target_weights(_prices(n_days=200)).empty
    assert optimal_target_weights(_prices(n_sym=30)).empty


def test_matches_research_implementation():
    sys.path.insert(0, str(RESEARCH))
    try:
        from adaptive_position_count import grinold_weights
    finally:
        sys.path.remove(str(RESEARCH))
    p = _prices()
    t = p.index[-1]
    rets = p.pct_change(fill_method=None)
    rets = rets.where(rets.abs() < 1.0)
    mom = p.shift(21) / p.shift(252) - 1.0
    universe = pd.DataFrame(True, index=p.index, columns=p.columns)
    research = grinold_weights(mom, universe, rets, 0.10, {})(t)
    prod = optimal_target_weights(p)
    pd.testing.assert_series_equal(
        prod.sort_index(), research.sort_index(), check_names=False, atol=1e-4,
    )


def test_fit_orders_to_budget_scales_down_only_when_needed():
    orders = [PlannedOrder("A", 10, "buy", 100.0), PlannedOrder("B", 5, "buy", 50.0)]
    assert fit_orders_to_budget(orders, 5_000) == orders
    fitted = fit_orders_to_budget(orders, 625)  # coût 1250 -> moitié
    assert [(o.symbol, o.qty) for o in fitted] == [("A", 5), ("B", 2)]
    assert sum(o.qty * o.price for o in fitted) <= 625
    assert fit_orders_to_budget(orders, 0) == []
