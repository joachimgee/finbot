"""Portefeuille cible optimal : le nombre de lignes s'adapte à chaque analyse.

Règle validée par H6 (docs/research/VALIDATION_2026-12.md), critères fixés
avant exécution :
2018-2026, Sharpe net 0,88 contre 0,72 pour 15 lignes fixes, drawdown max
-35 % contre -64 %, de 12 à 31 lignes selon les jours.

Méthode (Grinold & Kahn, *Active Portfolio Management*) :
- rendement attendu de chaque titre ∝ volatilité × z-score du momentum 12-1 ;
- covariance Ledoit-Wolf sur 252 séances ;
- portefeuille long-only au Sharpe ex-ante maximal parmi les 150 meilleurs
  momentums, poids max 10 %, lignes < 0,5 % retirées.
Le nombre de lignes n'est pas fixé : il découle de la dispersion des signaux et
des corrélations du jour (des titres très corrélés ou des signaux concentrés
donnent moins de lignes, et inversement).

``scripts/research/adaptive_position_count.py`` contient la version de
recherche ; un test vérifie que les deux donnent les mêmes poids.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

MAX_WEIGHT = 0.10
N_CANDIDATES = 150
MIN_WEIGHT = 0.005
LOOKBACK = 252
SKIP = 21
MIN_UNIVERSE = 50


def momentum_12_1_last(prices: pd.DataFrame) -> pd.Series:
    """Momentum 12-1 au dernier jour : close[t-21] / close[t-252] - 1."""
    if len(prices) < LOOKBACK + 1:
        return pd.Series(dtype=float)
    return prices.iloc[-1 - SKIP] / prices.iloc[-1 - LOOKBACK] - 1.0


def optimal_target_weights(
    prices: pd.DataFrame,
    max_weight: float = MAX_WEIGHT,
    n_candidates: int = N_CANDIDATES,
    min_weight: float = MIN_WEIGHT,
) -> pd.Series:
    """Poids cibles (somme 1) ; série vide si les données sont insuffisantes.

    ``prices`` : clôtures (dates x symboles) de l'univers éligible, au moins
    253 séances. Les symboles n'ayant pas d'historique complet sont ignorés.
    """
    import cvxpy as cp
    from sklearn.covariance import LedoitWolf

    mom = momentum_12_1_last(prices).replace([np.inf, -np.inf], np.nan).dropna()
    if len(mom) < MIN_UNIVERSE:
        logger.warning("Portefeuille optimal : %d symboles avec momentum (< %d)", len(mom), MIN_UNIVERSE)
        return pd.Series(dtype=float)
    z = (mom - mom.mean()) / mom.std()
    cand = z.nlargest(n_candidates).index
    rets = prices[cand].pct_change(fill_method=None)
    rets = rets.where(rets.abs() < 1.0).iloc[-LOOKBACK:]
    cand = rets.columns[rets.notna().mean() >= 0.9]
    hist = rets[cand].fillna(0.0)
    alpha = hist.std().values * z[cand].values
    cov = LedoitWolf().fit(hist.values).covariance_
    cov = (cov + cov.T) / 2

    y = cp.Variable(len(cand))
    prob = cp.Problem(cp.Minimize(cp.quad_form(y, cp.psd_wrap(cov))),
                      [alpha @ y == 1, y >= 0, y <= max_weight * cp.sum(y)])
    try:
        prob.solve(solver=cp.CLARABEL)
    except Exception:  # solveur indisponible ou en échec : second essai
        prob.solve(solver=cp.OSQP)
    if y.value is None:
        logger.warning("Portefeuille optimal : pas de solution (%s)", prob.status)
        return pd.Series(dtype=float)
    w = pd.Series(np.clip(y.value, 0, None), index=cand)
    w = w / w.sum()
    w = w[w >= min_weight]
    return (w / w.sum()).sort_values(ascending=False)
