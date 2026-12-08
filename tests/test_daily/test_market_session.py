"""Fenêtre de rééquilibrage : marché ouvert, lundi (ou mardi si lundi férié)."""

from datetime import date
from types import SimpleNamespace

import pandas as pd
import yaml

from financial_analyzer.daily.market_session import (
    check_rebalance_window,
    rebalance_decision,
)

MONDAY = date(2026, 12, 14)
TUESDAY = date(2026, 12, 15)


def test_closed_market_never_trades():
    for scheduled in (True, False):
        d = rebalance_decision(False, MONDAY, None, scheduled)
        assert not d.proceed and "fermé" in d.reason


def test_scheduled_monday_open_trades():
    assert rebalance_decision(True, MONDAY, None, True).proceed


def test_scheduled_tuesday_only_after_monday_holiday():
    assert not rebalance_decision(True, TUESDAY, True, True).proceed
    assert rebalance_decision(True, TUESDAY, False, True).proceed


def test_scheduled_other_day_skips():
    assert not rebalance_decision(True, date(2026, 12, 16), None, True).proceed


def test_manual_run_trades_any_open_day():
    assert rebalance_decision(True, date(2026, 12, 16), None, False).proceed


class FakeApi:
    def __init__(self, ts, is_open, calendar_dates=()):
        self.clock = SimpleNamespace(timestamp=pd.Timestamp(ts), is_open=is_open)
        self.calendar_dates = calendar_dates
        self.calendar_calls = []

    def get_clock(self):
        return self.clock

    def get_calendar(self, start, end):
        self.calendar_calls.append((start, end))
        return [SimpleNamespace(date=pd.Timestamp(d)) for d in self.calendar_dates]


def test_check_uses_new_york_date():
    # 14:35 UTC lundi = 09:35 ET lundi.
    api = FakeApi("2026-12-14T14:35:00Z", True)
    d = check_rebalance_window(api, scheduled=True)
    assert d.proceed and api.calendar_calls == []


def test_check_tuesday_after_holiday_queries_monday():
    # MLK 2027 : lundi 18/01 fermé ; mardi 19/01 ouvert.
    api = FakeApi("2027-01-19T14:35:00Z", True, calendar_dates=())
    d = check_rebalance_window(api, scheduled=True)
    assert d.proceed
    assert api.calendar_calls == [("2027-01-18", "2027-01-18")]


def test_check_tuesday_normal_week_skips():
    api = FakeApi("2026-12-15T14:35:00Z", True, calendar_dates=("2026-12-14",))
    assert not check_rebalance_window(api, scheduled=True).proceed


def test_check_holiday_monday_skips():
    api = FakeApi("2027-01-18T14:35:00Z", False)
    assert not check_rebalance_window(api, scheduled=True).proceed


def test_workflow_cron_runs_after_us_open_all_year():
    with open(".github/workflows/daily_analysis.yml", encoding="utf-8") as fh:
        wf = yaml.safe_load(fh)
    on = wf.get("on", wf.get(True))
    crons = [c["cron"] for c in on["schedule"]]
    assert crons == ["35 14 * * 1,2"]
    minute, hour = int(crons[0].split()[0]), int(crons[0].split()[1])
    # Ouverture 13:30 UTC (été) / 14:30 UTC (hiver) : le cron doit être après.
    assert hour * 60 + minute > 14 * 60 + 30
    run = next(s["run"] for s in wf["jobs"]["analyze"]["steps"]
               if s.get("name", "").startswith("Run daily analysis"))
    assert "--scheduled" in run and "github.event_name == 'schedule'" in run


def _load_daemon():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "professional_analysis_daemon.py"
    spec = importlib.util.spec_from_file_location("pad_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeAdapter:
    def __init__(self, api):
        self.api = api
        self.disconnected = False

    def connect(self):
        pass

    def disconnect(self):
        self.disconnected = True


def _patch_adapter(monkeypatch, api):
    from financial_analyzer.trading import alpaca_adapter

    adapter = FakeAdapter(api)
    monkeypatch.setattr(alpaca_adapter.AlpacaAdapter, "from_env",
                        classmethod(lambda cls, mode="paper": adapter))
    return adapter


def test_daemon_gate_skips_and_writes_marker_when_closed(tmp_path, monkeypatch):
    daemon = _load_daemon()
    adapter = _patch_adapter(monkeypatch, FakeApi("2026-12-14T13:35:00Z", False))
    monkeypatch.chdir(tmp_path)
    assert daemon.market_window_open(scheduled=True) is False
    assert adapter.disconnected
    assert "fermé" in (tmp_path / "run_skipped.txt").read_text(encoding="utf-8")


def test_daemon_gate_proceeds_when_open(tmp_path, monkeypatch):
    daemon = _load_daemon()
    _patch_adapter(monkeypatch, FakeApi("2026-12-14T14:35:00Z", True))
    monkeypatch.chdir(tmp_path)
    assert daemon.market_window_open(scheduled=True) is True
    assert not (tmp_path / "run_skipped.txt").exists()


def test_daemon_checks_gate_before_running_unless_dry_run():
    from pathlib import Path

    src = (Path(__file__).resolve().parents[2] / "scripts" / "professional_analysis_daemon.py").read_text()
    once = src[src.index("if args.once:"):]
    gate = once.index("market_window_open(args.scheduled)")
    assert "not args.dry_run" in once[:gate + 60]
    assert gate < once.index("run_professional_analysis(")
