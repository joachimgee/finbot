"""Étape 8 : chaque chiffre du rapport vérifié sur des cas dont on connaît la réponse."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from financial_analyzer.daily import PlannedOrder
from financial_analyzer.daily.report import (
    account_equity_series,
    backtest_strategy,
    in_sample_stats,
    large_daily_moves,
    position_contributions,
    rebalance_plan_summary,
    risk_contributions,
    selection_allocation_attribution,
    summary_stats,
)


def _prices(n_days=420, n_sym=60, seed=1):
    rng = np.random.default_rng(seed)
    rets = rng.normal(0.0004, 0.015, (n_days, n_sym))
    idx = pd.bdate_range("2023-01-02", periods=n_days)
    return pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=idx,
                        columns=[f"S{i:02d}" for i in range(n_sym)])


# --- compte réel --------------------------------------------------------------

def test_account_equity_drops_initial_flat_period_and_gaps():
    ts = pd.date_range("2026-01-01", periods=6, freq="D").astype("int64") // 10**9
    h = SimpleNamespace(timestamp=list(ts), equity=[100_000, 100_000, 100_000, 99_000, None, 101_000])
    eq = account_equity_series(h)
    assert list(eq.values) == [100_000, 99_000, 101_000]  # garde le dernier point plat comme base


def test_account_equity_empty():
    assert account_equity_series(SimpleNamespace(timestamp=[], equity=[])).empty


# --- mesures ------------------------------------------------------------------

def test_summary_stats_known_values():
    r = pd.Series([0.10, -0.50, 0.20])
    s = summary_stats(r)
    assert s["total_return"] == pytest.approx(1.1 * 0.5 * 1.2 - 1)
    assert s["max_drawdown"] == pytest.approx(-0.5)
    assert s["annual_vol"] == pytest.approx(r.std(ddof=1) * np.sqrt(252))


def test_position_contributions_are_weight_times_return():
    p = pd.DataFrame({"A": [100, 110], "B": [50, 45]}, index=pd.bdate_range("2026-01-01", periods=2))
    c = position_contributions(pd.Series({"A": 0.6, "B": 0.4}), p, days=1)
    assert c.loc["A", "contribution"] == pytest.approx(0.6 * 0.10)
    assert c.loc["B", "contribution"] == pytest.approx(0.4 * -0.10)
    assert c.index[0] == "A"


def test_risk_contributions_sum_to_one():
    p = _prices()
    w = pd.Series(1 / 5, index=p.columns[:5])
    rc = risk_contributions(w, p)
    assert rc.sum() == pytest.approx(1.0)


def test_rebalance_plan_uses_real_positions_and_orders():
    positions = [{"symbol": "OLD", "market_value": 2_000.0}, {"symbol": "SHORT", "market_value": -1_000.0}]
    orders = [PlannedOrder("NEW", 10, "buy", 50.0)]
    s = rebalance_plan_summary(positions, pd.Series({"NEW": 1.0}), 10_000.0, ["OLD", "SHORT"], orders)
    assert s["value_sold"] == 3_000.0 and s["value_bought"] == 500.0
    assert s["turnover_pct_equity"] == pytest.approx(0.35)
    assert s["estimated_cost"] == pytest.approx(3_500 * 10 / 1e4)


# --- backtest -----------------------------------------------------------------

def _fixed_weights(prices_upto):
    """Stratégie témoin : toujours les 3 premières colonnes, 50/30/20."""
    return pd.Series([0.5, 0.3, 0.2], index=prices_upto.columns[:3])


def test_backtest_matches_hand_computation_with_fixed_weights():
    p = _prices(n_days=300)
    bt = backtest_strategy(p, eval_days=40, rebalance_every=5, cost_bps=0.0, weights_fn=_fixed_weights)
    rets = p.pct_change()
    # Premier jour : poids cibles exacts, sans coût.
    t1 = bt.portfolio.index[0]
    expected = float((rets.loc[t1, p.columns[:3]] * [0.5, 0.3, 0.2]).sum())
    assert bt.portfolio.iloc[0] == pytest.approx(expected)
    # Référence = moyenne de l'univers.
    assert bt.benchmark.loc[t1] == pytest.approx(rets.loc[t1].mean())
    # Sélection à poids égaux = mêmes 3 titres à 1/3.
    assert bt.selection_equal_weight.iloc[0] == pytest.approx(rets.loc[t1, p.columns[:3]].mean())
    assert set(bt.n_positions) == {3}


def test_backtest_costs_reduce_returns_on_rebalance_days():
    p = _prices(n_days=300)
    free = backtest_strategy(p, eval_days=40, cost_bps=0.0, weights_fn=_fixed_weights)
    paid = backtest_strategy(p, eval_days=40, cost_bps=10.0, weights_fn=_fixed_weights)
    diff = (free.portfolio - paid.portfolio)
    assert diff.iloc[0] == pytest.approx(1.0 * 10 / 1e4)  # entrée : rotation 1,0
    assert (diff >= -1e-12).all()


def test_backtest_uses_only_past_prices():
    p = _prices(n_days=300)
    seen = []

    def spy(upto):
        seen.append(upto.index[-1])
        return _fixed_weights(upto)

    bt = backtest_strategy(p, eval_days=40, weights_fn=spy)
    for t_seen, t_reb in zip(seen, bt.turnover.index):
        assert t_seen == t_reb  # décision à la clôture t, rendement à partir de t+1
    assert bt.portfolio.index[0] > seen[0]


def test_backtest_requires_enough_history():
    with pytest.raises(ValueError):
        backtest_strategy(_prices(n_days=200), weights_fn=_fixed_weights)


def test_attribution_identity_is_exact():
    p = _prices(n_days=320)
    bt = backtest_strategy(p, eval_days=60, weights_fn=_fixed_weights)
    a = selection_allocation_attribution(bt)
    assert a["excess_total"] == pytest.approx(a["selection_effect"] + a["allocation_effect"])


def test_backtest_with_real_optimizer_runs():
    p = _prices(n_days=320, n_sym=80)
    bt = backtest_strategy(p, eval_days=30)
    assert len(bt.portfolio) == 30
    assert (bt.n_positions > 0).all()


def test_large_daily_moves_flags_real_jumps():
    idx = pd.bdate_range("2026-08-17", periods=4)
    p = pd.DataFrame({"MRNA": [63.0, 62.93, 174.27, 133.23], "KO": [96.0, 96.5, 97.0, 96.8]}, index=idx)
    m = large_daily_moves(pd.Series({"MRNA": 0.1, "KO": 0.9}), p)
    assert list(m["symbol"]) == ["MRNA"]
    assert m.iloc[0]["return"] == pytest.approx(174.27 / 62.93 - 1)


def test_in_sample_stats_matches_direct_computation():
    p = _prices(n_days=300)
    w = pd.Series({p.columns[0]: 0.25, p.columns[1]: 0.75})
    s = in_sample_stats(w, p, days=100)
    r = p[w.index].pct_change().iloc[-100:]
    port = (r * w).sum(axis=1)
    assert s["annual_return"] == pytest.approx(port.mean() * 252)
    assert s["annual_vol"] == pytest.approx(port.std() * np.sqrt(252))
