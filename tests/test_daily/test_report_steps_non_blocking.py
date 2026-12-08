"""Étape 8 du daemon (rapport) : obligatoire, exécutée après les ordres.

Run réel du 08/12/2026 : l'import du backtest a échoué sur GitHub Actions
(conflit torch/torchvision) et le ``raise`` de l'étape 8 a arrêté le daemon
avant l'étape 10, sans aucun ordre (les shorts hérités sont restés ouverts).
Règle actuelle : chaque échec de l'étape 8 est enregistré, la rotation est
exécutée, puis le run se termine en échec (code de sortie 1).
"""

import ast
from pathlib import Path

DAEMON = Path(__file__).resolve().parents[2] / "scripts" / "professional_analysis_daemon.py"


def _step8_tree():
    src = DAEMON.read_text()
    start = src.rindex("\n", 0, src.index("# 8. RAPPORT (obligatoire)")) + 1
    end = src.index("\n", src.index("print(f\"  ✅ Étape 8 complète\")")) + 1
    lines = src[start:end].splitlines()
    indent = min(len(l) - len(l.lstrip()) for l in lines if l.strip())
    return ast.parse("\n".join(l[indent:] if l.strip() else "" for l in lines))


def test_every_step8_failure_is_recorded_not_reraised():
    handlers = [n for n in ast.walk(_step8_tree()) if isinstance(n, ast.ExceptHandler)]
    assert len(handlers) >= 7  # historique, orchestrateur, backtest, attribution, rebalancer, analytics, rapport
    for h in handlers:
        assert not any(isinstance(n, ast.Raise) for n in ast.walk(h)), f"raise ligne {h.lineno}"
        recorded = any(
            isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_step8_failed"
            for n in ast.walk(h)
        )
        assert recorded, f"échec non enregistré dans report_failures (ligne {h.lineno})"


def test_step8_runs_after_orders():
    src = DAEMON.read_text()
    assert src.index("# 8. RAPPORT (obligatoire)") > src.index("submit_planned_orders(gateway")


def test_run_fails_when_step8_failed():
    src = DAEMON.read_text()
    tail = src[src.index("print(f\"  ✅ Étape 8 complète\")"):]
    i = tail.index("if report_failures:")
    assert "return False" in tail[i:i + 400]
