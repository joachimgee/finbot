"""Allocation du run quotidien : combien de positions, lesquelles, quel budget."""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping

import numpy as np
import pandas as pd

#: Nombre de positions visé : validé par H5 (docs/research/VALIDATION_2026-12.md).
#: Remplace l'ancienne heuristique 15-60 (score de risque x equity x confiance),
#: qui n'avait jamais été testée.
TARGET_POSITIONS = 15
#: Part de l'equity laissée en cash (frais, glissement, arrondis).
DEFAULT_CASH_RESERVE = 0.02


def target_position_count() -> int:
    """Nombre total de positions visé par le daemon (règle H5)."""
    return TARGET_POSITIONS


#: Univers de validation : les N actions les plus liquides (volume en dollars).
LIQUID_UNIVERSE_SIZE = 500
MIN_PRICE = 5.0


def liquid_symbols(
    bars_by_symbol: Mapping[str, pd.DataFrame],
    size: int = LIQUID_UNIVERSE_SIZE,
    min_price: float = MIN_PRICE,
    window: int = 60,
) -> List[str]:
    """Les ``size`` symboles les plus liquides (médiane ``window`` j du volume
    en dollars), au dernier prix >= ``min_price``.

    C'est l'univers sur lequel le momentum 12-1 a été validé : le restreindre
    évite d'appliquer le signal à des titres illiquides où il n'a pas été testé.
    """
    dv = {}
    for sym, df in bars_by_symbol.items():
        if df is None or df.empty or "close" not in df or "volume" not in df:
            continue
        tail = df.tail(window)
        last = float(tail["close"].iloc[-1])
        if not np.isfinite(last) or last < min_price:
            continue
        med = float((tail["close"] * tail["volume"]).median())
        if np.isfinite(med) and med > 0:
            dv[sym] = med
    return sorted(dv, key=dv.get, reverse=True)[:size]


def select_target(signals_df: pd.DataFrame, n: int) -> List[str]:
    """Sélection cible : les ``n`` meilleurs ``composite_score`` (ordre décroissant)."""
    if n <= 0 or signals_df.empty:
        return []
    ranked = signals_df.drop_duplicates("symbol").nlargest(n, "composite_score")
    return ranked["symbol"].tolist()


def rank_candidates(
    signals_df: pd.DataFrame,
    top_symbols: Iterable[str],
    decisions: Mapping[str, Dict],
    n: int,
) -> List[str]:
    """Meilleurs ``n`` candidats à l'achat parmi ``top_symbols``.

    Exclut les positions déjà détenues. Classement par ``composite_score`` seul :
    la stratégie validée trie sur le momentum ; la « confiance » du score
    professionnel n'a pas été validée et n'intervient plus.
    """
    if n <= 0 or signals_df.empty:
        return []
    by_symbol = signals_df.drop_duplicates("symbol").set_index("symbol")
    scored = [
        (sym, float(by_symbol.at[sym, "composite_score"]))
        for sym in top_symbols
        if sym not in decisions and sym in by_symbol.index
    ]
    scored.sort(key=lambda x: x[1], reverse=True)
    return [s for s, _ in scored[:n]]


def buy_budget(
    cash: float,
    equity: float,
    gross_exposure: float = 0.0,
    reserve_pct: float = DEFAULT_CASH_RESERVE,
) -> float:
    """Montant déployable en achats, sans levier.

    = min(cash, equity * (1 - réserve) - exposition brute), borné à 0.
    L'exposition brute est la somme des |valeurs de marché| des positions.

    Correctifs : l'ancien daemon répartissait **toute l'equity** sur les seules
    nouvelles positions (achats sur marge) ; et le cash seul ne suffit pas, car
    il inclut le produit des ventes à découvert.
    """
    equity = max(0.0, float(equity))
    headroom = equity * (1.0 - reserve_pct) - max(0.0, float(gross_exposure))
    return max(0.0, min(float(cash), headroom))


def max_position_value(equity: float, target_positions: int) -> float:
    """Valeur maximale d'une ligne : equity répartie sur le nombre visé."""
    return max(0.0, float(equity)) / max(1, int(target_positions))
