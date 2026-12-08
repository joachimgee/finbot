"""Tous les modules financial_analyzer importés par le daemon doivent se charger.

Le 08/12/2026, ``financial_analyzer.backtest.finbot_strategy`` ne s'importait
pas sur GitHub Actions (torch CPU + torchvision PyPI -> ``torchvision::nms does
not exist`` -> ``transformers.pipeline`` introuvable). La CI installe désormais
torch/torchvision comme le workflow quotidien : ce test y aurait échoué.
"""

import ast
import importlib
from pathlib import Path

import pytest

DAEMON = Path(__file__).resolve().parents[2] / "scripts" / "professional_analysis_daemon.py"


def _daemon_imports():
    tree = ast.parse(DAEMON.read_text())
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("financial_analyzer"):
            for alias in node.names:
                seen.add((node.module, alias.name))
    return sorted(seen)


@pytest.mark.parametrize("module,name", _daemon_imports())
def test_daemon_import(module, name):
    mod = importlib.import_module(module)
    assert hasattr(mod, name), f"{module} n'expose pas {name}"


def test_torchvision_matches_torch():
    """Le symptôme exact du 08/12 : torchvision chargé contre un autre build de torch."""
    pytest.importorskip("torchvision")
    import torchvision  # noqa: F401  (échoue si les builds ne correspondent pas)
    from transformers import pipeline  # noqa: F401
