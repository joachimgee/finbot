"""Tests du SignalFusionEngine (chemin de décision réel du daemon).

Invariants :
- aucune source placeholder (constante / proxy) ne vote ;
- le momentum 12-1 validé OOS est une source réelle et ordonne correctement ;
- historique insuffisant -> abstention, jamais de proxy.
"""
import numpy as np
import pandas as pd
import pytest

from financial_analyzer.integration.signal_fusion_engine import SignalFusionEngine


def _bars(n: int, daily_drift: float, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rets = daily_drift + rng.normal(0, 0.002, n)
    close = 100 * np.cumprod(1 + rets)
    idx = pd.bdate_range("2025-01-01", periods=n)
    return pd.DataFrame(
        {
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": np.full(n, 1_000_000.0),
        },
        index=idx,
    )


@pytest.fixture
def engine(monkeypatch):
    eng = SignalFusionEngine(min_sources=1, fallback_mode=True)
    # Isoler du réseau / de FinBERT : le sentiment n'est pas testé ici.
    monkeypatch.setattr(eng, "_init_sentiment_pipeline", lambda: None)
    return eng


def test_default_weights_are_validated_sources_only():
    """Seul le momentum 12-1 est validé (docs/research/VALIDATION_2026-12.md)."""
    eng = SignalFusionEngine()
    assert eng.source_weights == {"momentum_12_1": 1.0}


def test_unweighted_sources_never_vote(engine):
    bars = _bars(300, 0.001)
    assert engine._get_technical_signal("X", bars) is None
    sig = engine.generate_signal("X", bars, use_cache=False)
    assert {c.source for c in sig.components} == {"momentum_12_1"}


def test_placeholder_weights_are_dropped_even_if_requested():
    eng = SignalFusionEngine(
        source_weights={"technical": 0.2, "fundamental": 0.25, "ml_lstm": 0.2,
                        "ml_factor": 0.1, "rl": 0.1, "momentum_12_1": 0.15}
    )
    for src in SignalFusionEngine.PLACEHOLDER_SOURCES:
        assert src not in eng.source_weights
    assert sum(eng.source_weights.values()) == pytest.approx(1.0)


def test_placeholder_sources_always_abstain(engine):
    bars = _bars(300, 0.001)
    assert engine._get_fundamental_signal("X", {"pe": 10}) is None
    assert engine._get_lstm_signal("X", bars) is None
    assert engine._get_ml_factor_signal("X") is None
    assert engine._get_rl_signal("X", bars) is None

    sig = engine.generate_signal("X", bars, use_cache=False)
    sources = {c.source for c in sig.components}
    assert sources.isdisjoint(SignalFusionEngine.PLACEHOLDER_SOURCES)


def test_momentum_12_1_value_and_ordering(engine):
    up = _bars(300, 0.002, seed=1)
    down = _bars(300, -0.002, seed=2)

    s_up = engine._get_momentum_signal("UP", up)
    s_down = engine._get_momentum_signal("DOWN", down)

    expected = up["close"].iloc[-21] / up["close"].iloc[-252] - 1
    assert s_up.metadata["momentum_12_1"] == pytest.approx(expected)
    assert s_up.score == pytest.approx(0.5 + 0.5 * np.tanh(3 * expected))
    assert 0.0 <= s_down.score < 0.5 < s_up.score <= 1.0


def test_momentum_abstains_on_short_history(engine):
    assert engine._get_momentum_signal("X", _bars(200, 0.002)) is None


def test_fused_score_follows_momentum(engine):
    df = engine.generate_signals_batch(
        ["UP", "DOWN"],
        {"UP": _bars(300, 0.002, seed=1), "DOWN": _bars(300, -0.002, seed=2)},
    )
    scores = df.set_index("symbol")["composite_score"]
    assert scores["UP"] > scores["DOWN"]
    assert "momentum_12_1_score" in df.columns
    assert not any(f"{s}_score" in df.columns for s in SignalFusionEngine.PLACEHOLDER_SOURCES)


def test_technical_source_works_on_lowercase_alpaca_bars():
    """Regression: bars Alpaca (minuscules) -> la source technique (opt-in) vote."""
    eng = SignalFusionEngine(source_weights={"momentum_12_1": 0.5, "technical": 0.5})
    sig = eng._get_technical_signal("X", _bars(300, 0.001))
    assert sig is not None
    assert 0.0 <= sig.score <= 1.0
    # Le MACD rapporté au prix ne doit pas saturer sur une tendance douce
    assert 0.0 < sig.metadata["macd_signal"] < 1.0


class _NoDataSentiment:
    def get_sentiment(self, symbols, lookback_hours=6, use_cache=True,
                      neutral_if_missing=True):
        return {s: 0.0 for s in symbols} if neutral_if_missing else {}


class _RealSentiment:
    def get_sentiment(self, symbols, lookback_hours=6, use_cache=True,
                      neutral_if_missing=True):
        return {s: 0.6 for s in symbols}


def test_sentiment_abstains_without_data(monkeypatch):
    eng = SignalFusionEngine(source_weights={"momentum_12_1": 0.5, "sentiment": 0.5})
    monkeypatch.setattr(eng, "_init_sentiment_pipeline", lambda: _NoDataSentiment())
    assert eng._get_sentiment_signal("X") is None


def test_sentiment_votes_with_real_data(monkeypatch):
    eng = SignalFusionEngine(source_weights={"momentum_12_1": 0.5, "sentiment": 0.5})
    monkeypatch.setattr(eng, "_init_sentiment_pipeline", lambda: _RealSentiment())
    sig = eng._get_sentiment_signal("X")
    assert sig.score == pytest.approx(0.8)  # (0.6 + 1) / 2


def test_realtime_pipeline_neutral_if_missing_flag():
    from financial_analyzer.sentiment.realtime_pipeline import RealtimeSentimentPipeline

    pipe = RealtimeSentimentPipeline(api_keys={})  # aucune source configurée
    assert pipe.get_sentiment(["ZZZ"], use_cache=False) == {"ZZZ": 0.0}
    assert pipe.get_sentiment(["ZZZ"], use_cache=False, neutral_if_missing=False) == {}
