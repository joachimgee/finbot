"""Invariants statiques du daemon (moteur unique signaux -> ordres)."""
import ast
from pathlib import Path

DAEMON = Path(__file__).resolve().parents[2] / "scripts" / "professional_analysis_daemon.py"


def _calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            yield node.func.attr


def test_daemon_never_calls_broker_submit_directly():
    """Tout ordre passe par OrderGateway (jamais adapter.submit_order)."""
    tree = ast.parse(DAEMON.read_text())
    assert "submit_order" not in set(_calls(tree))


def test_daemon_uses_extracted_daily_steps():
    src = DAEMON.read_text()
    for name in ("review_positions", "rank_candidates", "buy_budget",
                 "plan_buy_orders", "submit_planned_orders", "merge_fused_score"):
        assert f"{name}(" in src, name


def test_daemon_exposes_dry_run_and_allocation_flags():
    src = DAEMON.read_text()
    assert "'--dry-run'" in src
    assert "'--allocation'" in src
