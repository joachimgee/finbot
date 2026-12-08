"""Étape 8 du daemon : obligatoire, mais sans empêcher la rotation validée.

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
    start = src.rindex("\n", 0, src.index("# 8. OPTIMISATION & MODULES COMPLÉMENTAIRES")) + 1
    end = src.rindex("\n", 0, src.index("# 9. Export results")) + 1
    lines = src[start:end].splitlines()
    indent = min(len(l) - len(l.lstrip()) for l in lines if l.strip())
    return ast.parse("\n".join(l[indent:] if l.strip() else "" for l in lines))


def test_every_step8_failure_is_recorded_not_reraised():
    handlers = [n for n in ast.walk(_step8_tree()) if isinstance(n, ast.ExceptHandler)]
    assert len(handlers) >= 6  # orchestrateur, attribution, rebalancer, analytics, rapport, backtest
    for h in handlers:
        assert not any(isinstance(n, ast.Raise) for n in ast.walk(h)), f"raise ligne {h.lineno}"
        recorded = any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "append" and getattr(n.func.value, "id", None) == "report_failures"
            for n in ast.walk(h)
        )
        assert recorded, f"échec non enregistré dans report_failures (ligne {h.lineno})"


def test_run_fails_when_step8_failed():
    src = DAEMON.read_text()
    tail = src[src.index("# 9. Export results"):]
    i = tail.index("if report_failures:")
    assert "return False" in tail[i:i + 400]
