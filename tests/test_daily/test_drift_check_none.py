"""Le drift check absent (modèle introuvable) ne doit ni planter ni passer pour « pas de drift »."""
import pandas as pd

from financial_analyzer.preanalysis import daily_preanalysis as dp


class _FakeLoader:
    def __init__(self, *a, **k):
        pass

    def load_prices(self, symbols, start, end):
        idx = pd.date_range("2026-01-01", periods=70)
        return {s: pd.DataFrame({"close": range(100, 170)}, index=idx) for s in symbols}

    def load_metadata(self, symbols):
        return {}


def test_missing_model_yields_explicit_not_checked(monkeypatch, tmp_path):
    monkeypatch.setattr(dp, "PITDataLoader", _FakeLoader)
    res = dp.run_daily_preanalysis(
        symbols=["AAA"], start_date="2026-01-01", end_date="2026-03-11",
        check_drift=True, analyze_options=False,
        model_path=str(tmp_path / "absent.zip"),
    )
    dc = res["drift_check"]
    assert dc["checked"] is False
    assert dc["drift_detected"] is False
    assert "model_not_found" in dc["reason"]
