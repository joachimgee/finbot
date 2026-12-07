"""Allocation du run quotidien : combien de positions, lesquelles, quel budget."""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Tuple

import pandas as pd

from financial_analyzer.daily.position_review import BUY_MORE

BASE_TARGET = {"low": 40, "medium": 30, "medium-high": 25, "high": 20}
MIN_POSITIONS = 15
MAX_POSITIONS = 60
#: Part de l'equity laissée en cash (frais, glissement, arrondis).
DEFAULT_CASH_RESERVE = 0.02


def _risk_factor(risk_score: float) -> float:
    if risk_score < 40:
        return 1.5
    if risk_score < 60:
        return 1.2
    if risk_score < 75:
        return 1.0
    return 0.7


def _equity_factor(equity: float) -> float:
    if equity < 1000:
        return 0.5
    if equity < 5000:
        return 0.8
    if equity < 10000:
        return 1.0
    return 1.2


def _confidence_factor(avg_confidence: float) -> float:
    if avg_confidence > 0.4:
        return 1.3
    if avg_confidence > 0.3:
        return 1.0
    return 0.8


def target_position_count(
    risk_score: float,
    equity: float,
    avg_confidence: float,
    risk_level: str = "medium",
) -> Tuple[int, Dict[str, float]]:
    """Nombre total de positions visé (borné à [15, 60]) et facteurs utilisés."""
    factors = {
        "risk_factor": _risk_factor(risk_score),
        "equity_factor": _equity_factor(equity),
        "confidence_factor": _confidence_factor(avg_confidence),
    }
    base = BASE_TARGET.get(risk_level, 30)
    raw = int(base * factors["risk_factor"] * factors["equity_factor"] * factors["confidence_factor"])
    return max(MIN_POSITIONS, min(MAX_POSITIONS, raw)), factors


def rank_candidates(
    signals_df: pd.DataFrame,
    top_symbols: Iterable[str],
    decisions: Mapping[str, Dict],
    n: int,
) -> List[str]:
    """Meilleurs ``n`` candidats à l'achat.

    Exclut les positions déjà détenues, sauf celles en BUY_MORE. Classement par
    0.7 * composite_score + 0.3 * confidence.
    """
    if n <= 0 or signals_df.empty:
        return []
    by_symbol = signals_df.drop_duplicates("symbol").set_index("symbol")
    scored = []
    for sym in top_symbols:
        held = sym in decisions
        if held and decisions[sym]["decision"] != BUY_MORE:
            continue
        if sym not in by_symbol.index:
            continue
        row = by_symbol.loc[sym]
        combined = 0.7 * float(row["composite_score"]) + 0.3 * float(row["confidence"])
        scored.append((sym, combined))
    scored.sort(key=lambda x: x[1], reverse=True)
    return [s for s, _ in scored[:n]]


def buy_budget(cash: float, equity: float, reserve_pct: float = DEFAULT_CASH_RESERVE) -> float:
    """Montant déployable en achats : le cash disponible, moins une réserve.

    Correctif : l'ancien daemon répartissait **toute l'equity** sur les seules
    nouvelles positions, en ignorant la valeur déjà investie dans les positions
    conservées -> achats sur marge. On ne déploie que le cash, jamais de levier.
    """
    return max(0.0, float(cash) - max(0.0, float(equity)) * reserve_pct)
