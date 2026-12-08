"""Les modules de rapport (étape 8) ne doivent pas pouvoir bloquer les ordres.

Run réel du 08/12/2026 : l'import du backtest a échoué sur GitHub Actions
(conflit torch/torchvision) et le ``raise`` de l'étape 8 a arrêté le daemon
avant l'étape 10, donc sans aucun ordre.
"""

import ast
from pathlib import Path

DAEMON = Path(__file__).resolve().parents[2] / "scripts" / "professional_analysis_daemon.py"


def test_step8_handlers_do_not_reraise():
    src = DAEMON.read_text()
    start = src.rindex("\n", 0, src.index("# 8. OPTIMISATION & MODULES COMPLÉMENTAIRES")) + 1
    end = src.rindex("\n", 0, src.index("# 9. Export results")) + 1
    region = src[start:end]
    # Dé-indente pour parser la région comme un bloc autonome.
    lines = region.splitlines()
    indent = min(len(l) - len(l.lstrip()) for l in lines if l.strip())
    tree = ast.parse("\n".join(l[indent:] if l.strip() else "" for l in lines))
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            assert not any(isinstance(n, ast.Raise) for n in ast.walk(node)), (
                f"un except de l'étape 8 relance l'erreur (ligne {node.lineno})"
            )
