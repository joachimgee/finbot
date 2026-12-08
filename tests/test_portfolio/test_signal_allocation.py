"""Tests de l'allocation pilotée par les signaux (Black-Litterman extrait)."""
import numpy as np
import pandas as pd
import pytest

from financial_analyzer.portfolio.signal_allocation import (
    allocate,
    black_litterman_weights,
    equal_weights,
    proportional_weights,
    score_to_signal,
)


def _prices(symbols, n=120, seed=0):
    rng = np.random.default_rng(seed)
    data = {s: 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, n)) for s in symbols}
    return pd.DataFrame(data, index=pd.bdate_range("2025-01-01", periods=n))


def test_score_to_signal():
    assert score_to_signal(0.5) == 0.0
    assert score_to_signal(1.0) == 1.0
    assert score_to_signal(0.0) == -1.0
    assert score_to_signal(2.0) == 1.0  # borné


def test_equal_and_proportional_ignore_non_positive():
    sig = {"A": 0.6, "B": 0.2, "C": 0.0, "D": -0.4}
    assert equal_weights(sig) == {"A": 0.5, "B": 0.5}
    w = proportional_weights(sig)
    assert w == pytest.approx({"A": 0.75, "B": 0.25})
    assert equal_weights({"X": -1.0}) == {}
    assert proportional_weights({}) == {}


def test_black_litterman_weights_valid_and_long_only():
    sig = {"A": 0.9, "B": 0.5, "C": 0.1, "D": -0.5}
    w = black_litterman_weights(sig, _prices(list(sig)))
    assert w is not None
    assert "D" not in w
    assert sum(w.values()) == pytest.approx(1.0)
    assert all(v >= 0 for v in w.values())


def test_black_litterman_tilts_toward_stronger_signal():
    prices = _prices(["A", "B"], seed=3)
    strong_a = black_litterman_weights({"A": 1.0, "B": 0.1}, prices)
    strong_b = black_litterman_weights({"A": 0.1, "B": 1.0}, prices)
    assert strong_a.get("A", 0) > strong_b.get("A", 0)


def test_black_litterman_none_on_short_history():
    assert black_litterman_weights({"A": 0.5, "B": 0.5}, _prices(["A", "B"], n=10)) is None


def test_allocate_falls_back_to_proportional():
    sig = {"A": 0.6, "B": 0.2}
    assert allocate(sig, prices=None, method="black_litterman") == pytest.approx(
        {"A": 0.75, "B": 0.25}
    )
    assert allocate(sig, method="equal") == {"A": 0.5, "B": 0.5}
    with pytest.raises(ValueError):
        allocate(sig, method="nope")


def test_black_litterman_keeps_assets_with_a_few_missing_days(monkeypatch):
    """Régression : un seul jour manquant excluait le titre de l'optimisation."""
    import financial_analyzer.portfolio.optimizer as opt_mod

    seen = {}
    real = opt_mod.PortfolioOptimizer

    class Spy(real):
        def __init__(self, returns, *a, **k):
            seen["cols"] = list(returns.columns)
            super().__init__(returns, *a, **k)

    monkeypatch.setattr(opt_mod, "PortfolioOptimizer", Spy)
    prices = _prices(["A", "B", "C"], n=120)
    prices.iloc[50, 1] = np.nan  # B : un jour manquant
    black_litterman_weights({"A": 0.5, "B": 0.9, "C": 0.5}, prices)
    assert seen["cols"] == ["A", "B", "C"]
