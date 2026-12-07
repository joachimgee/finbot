"""
Allocation pilotée par les signaux : signaux -> poids cibles (long-only).

Extrait de l'ex-``LiveTradingPipeline._optimize_portfolio`` (archivé) : c'est la
seule partie de ce pipeline qui apportait une valeur absente du daemon.

Deux méthodes :

- ``equal`` : équipondération des candidats (comportement historique du daemon).
- ``black_litterman`` : la force de chaque signal devient une *vue* de rendement
  attendu (un signal +1 -> +15 %/an), mélangée au prior de marché par
  ``PortfolioOptimizer.optimize_black_litterman``. Les signaux forts pèsent donc
  plus. En cas d'échec (historique insuffisant, optimiseur en erreur), repli
  sur une allocation proportionnelle aux signaux.

Les signaux attendus sont dans [-1, 1] (0 = neutre). Seuls les signaux
strictement positifs reçoivent un poids (long-only).

⚠️ ``black_litterman`` n'a pas encore passé le portail de validation OOS : il
n'est donc pas activé par défaut dans le daemon.
"""

from __future__ import annotations

import logging
from typing import Dict, Literal, Optional

import pandas as pd

logger = logging.getLogger(__name__)

AllocationMethod = Literal["equal", "black_litterman"]

#: Vue de rendement annuel associée à un signal de +1.
DEFAULT_MAX_VIEW = 0.15
#: Nombre minimal de rendements journaliers pour estimer la covariance.
MIN_RETURNS = 20


def score_to_signal(score: float) -> float:
    """Convertit un score [0, 1] (0.5 = neutre) en signal [-1, 1]."""
    return max(-1.0, min(1.0, 2.0 * float(score) - 1.0))


def equal_weights(signals: Dict[str, float]) -> Dict[str, float]:
    """Équipondération des signaux strictement positifs."""
    positive = [s for s, v in signals.items() if v > 0]
    if not positive:
        return {}
    w = 1.0 / len(positive)
    return {s: w for s in positive}


def proportional_weights(signals: Dict[str, float]) -> Dict[str, float]:
    """Poids proportionnels aux signaux strictement positifs."""
    positive = {s: float(v) for s, v in signals.items() if v > 0}
    total = sum(positive.values())
    if total <= 0:
        return {}
    return {s: v / total for s, v in positive.items()}


def black_litterman_weights(
    signals: Dict[str, float],
    prices: pd.DataFrame,
    max_view: float = DEFAULT_MAX_VIEW,
) -> Optional[Dict[str, float]]:
    """Poids Black-Litterman à partir des signaux positifs.

    Args:
        signals: symbole -> signal dans [-1, 1].
        prices: prix de clôture (index = dates, colonnes = symboles).
        max_view: vue de rendement annuel pour un signal de +1.

    Returns:
        Poids normalisés (somme 1, >= 0), ou None si l'optimisation est
        impossible (l'appelant choisit alors le repli).
    """
    positive = {s: float(v) for s, v in signals.items() if v > 0}
    cols = [s for s in positive if s in prices.columns]
    if not cols:
        return None

    # Quelques jours manquants (suspension, jour férié local) ne doivent pas
    # exclure un titre : report limité du dernier prix, puis on écarte seulement
    # les colonnes trop lacunaires (> 10 % de rendements manquants).
    px = prices[cols].ffill(limit=5)
    returns = px.pct_change(fill_method=None).iloc[1:]
    returns = returns.loc[:, returns.isna().mean() <= 0.10].fillna(0.0)
    if len(returns) < MIN_RETURNS or returns.shape[1] == 0:
        return None

    views = {s: positive[s] * max_view for s in returns.columns}
    confidences = {s: min(1.0, abs(positive[s])) for s in views}
    try:
        from financial_analyzer.portfolio.optimizer import PortfolioOptimizer

        result = PortfolioOptimizer(returns=returns).optimize_black_litterman(
            views, confidences=confidences
        )
        weights = {k: max(0.0, float(v)) for k, v in result["weights"].to_dict().items()}
    except Exception as e:  # optimiseur numérique : on ne fait jamais planter le run
        logger.warning(f"Black-Litterman failed: {e}")
        return None

    total = sum(weights.values())
    if total <= 0:
        return None
    return {k: v / total for k, v in weights.items() if v > 0}


def allocate(
    signals: Dict[str, float],
    prices: Optional[pd.DataFrame] = None,
    method: AllocationMethod = "equal",
    max_view: float = DEFAULT_MAX_VIEW,
) -> Dict[str, float]:
    """Poids cibles long-only (somme 1) pour les signaux positifs.

    ``black_litterman`` se replie sur ``proportional_weights`` si
    l'optimisation est impossible ; ``equal`` ne dépend pas des prix.
    """
    if method == "equal":
        return equal_weights(signals)
    if method == "black_litterman":
        if prices is not None:
            weights = black_litterman_weights(signals, prices, max_view=max_view)
            if weights:
                logger.info(f"Black-Litterman allocation ({len(weights)} positions)")
                return weights
        logger.warning("Black-Litterman unavailable; proportional fallback")
        return proportional_weights(signals)
    raise ValueError(f"Unknown allocation method: {method!r}")
