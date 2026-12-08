"""Étape 8 du daemon : rapport sur le portefeuille réellement visé et le compte réel.

Avant décembre 2026, l'étape 8 tournait *avant* le calcul de la cible et
analysait autre chose que ce qui était tradé :
- Analytics lisait des clés inexistantes (drawdown et rendement affichés 0 %) ;
- le rebalancer additionnait des trades signés (achats et ventes s'annulaient) ;
- l'attribution reprenait les poids d'un autre portefeuille (l'orchestrateur) ;
- le backtest simulait une autre stratégie (avec les stops retirés par H4)
  sur 5 titres, avec des plus hauts / plus bas inventés (close ± 1 %).

Ce module calcule chaque chiffre à partir de données réelles : historique
d'equity du compte Alpaca, cours Alpaca, poids cibles du daemon et ordres
prévus. Les limites de chaque mesure sont affichées avec elle.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional

import numpy as np
import pandas as pd

from financial_analyzer.daily.optimal_portfolio import LOOKBACK, optimal_target_weights

TRADING_DAYS = 252
REBALANCE_EVERY = 5  # hebdomadaire, comme le workflow (H3)
COST_BPS = 10.0  # hypothèse de la validation


# --------------------------------------------------------------------------- compte réel

def account_equity_series(history) -> pd.Series:
    """Equity quotidienne du compte depuis ``api.get_portfolio_history``.

    Les jours sans valeur sont retirés. La période initiale où l'equity n'a
    jamais bougé (compte ouvert mais pas encore utilisé) est retirée aussi :
    elle n'apporte aucune information et écraserait la volatilité.
    """
    eq = pd.Series(getattr(history, "equity", None) or [], dtype="float64")
    if eq.empty:
        return eq
    eq.index = pd.to_datetime(list(getattr(history, "timestamp", [])), unit="s").normalize()
    eq = eq[eq > 0].dropna()
    if eq.empty:
        return eq
    changed = eq.ne(eq.iloc[0])
    if changed.any():
        first_move = changed.idxmax()
        start = eq.index.get_loc(first_move)
        eq = eq.iloc[max(start - 1, 0):]
    return eq


# --------------------------------------------------------------------------- backtest

@dataclass
class StrategyBacktest:
    """Backtest de la stratégie tradée (momentum -> portefeuille optimal, hebdo)."""

    portfolio: pd.Series  # rendements nets quotidiens
    selection_equal_weight: pd.Series  # mêmes titres, poids égaux (nets de coûts)
    benchmark: pd.Series  # univers équipondéré
    turnover: pd.Series  # rotation à chaque rééquilibrage (somme |dw|)
    n_positions: pd.Series  # nombre de lignes à chaque rééquilibrage
    cost_bps: float = COST_BPS
    notes: List[str] = field(default_factory=list)


def _step(w: pd.Series, r: pd.Series):
    """Rendement du jour et poids après dérive (le reste en cash à 0 %)."""
    r = r.reindex(w.index).fillna(0.0)
    gross = float((w * r).sum())
    grown = w * (1 + r)
    total = 1.0 + gross
    return gross, (grown / total if total > 0 else grown)


def backtest_strategy(
    prices: pd.DataFrame,
    eval_days: int = 2 * TRADING_DAYS,
    rebalance_every: int = REBALANCE_EVERY,
    cost_bps: float = COST_BPS,
    weights_fn=optimal_target_weights,
) -> StrategyBacktest:
    """Rejoue la règle du daemon sur ``eval_days`` séances de ``prices``.

    À chaque rééquilibrage, ``weights_fn`` ne voit que les cours jusqu'à ce
    jour (``LOOKBACK`` + 1 séances au moins). Rendement de t à t+1 ; coûts =
    ``cost_bps`` par unité de rotation. Le portefeuille « sélection à poids
    égaux » tient les mêmes titres à poids égaux : l'écart entre les deux
    mesure l'apport de l'optimiseur.
    """
    prices = prices.sort_index()
    rets = prices.pct_change(fill_method=None)
    rets = rets.where(rets.abs() < 1.0)
    start = max(LOOKBACK + 1, len(prices) - eval_days - 1)
    if len(prices) - start < 2 * rebalance_every:
        raise ValueError(f"historique insuffisant : {len(prices)} séances, il en faut "
                         f"plus de {LOOKBACK + 1 + 2 * rebalance_every}")
    cost = cost_bps / 1e4
    w_opt = pd.Series(dtype=float)
    w_ew = pd.Series(dtype=float)
    out, ew_out, bench_out, turns, counts = [], [], [], {}, {}
    dates = prices.index
    for i in range(start, len(dates) - 1):
        t, t1 = dates[i], dates[i + 1]
        to_opt = to_ew = 0.0
        if (i - start) % rebalance_every == 0:
            target = weights_fn(prices.iloc[max(0, i - LOOKBACK - 30): i + 1])
            if not target.empty:
                ew_target = pd.Series(1.0 / len(target), index=target.index)
                idx = w_opt.index.union(target.index)
                to_opt = float((target.reindex(idx, fill_value=0) - w_opt.reindex(idx, fill_value=0)).abs().sum())
                idx = w_ew.index.union(ew_target.index)
                to_ew = float((ew_target.reindex(idx, fill_value=0) - w_ew.reindex(idx, fill_value=0)).abs().sum())
                w_opt, w_ew = target, ew_target
                turns[t], counts[t] = to_opt, len(target)
        r1 = rets.loc[t1]
        g, w_opt = _step(w_opt, r1)
        out.append((t1, g - to_opt * cost))
        g2, w_ew = _step(w_ew, r1)
        ew_out.append((t1, g2 - to_ew * cost))
        bench_out.append((t1, float(r1.mean(skipna=True))))
    s = lambda rows: pd.Series(dict(rows), dtype="float64")
    return StrategyBacktest(
        portfolio=s(out), selection_equal_weight=s(ew_out), benchmark=s(bench_out).fillna(0.0),
        turnover=pd.Series(turns, dtype="float64"), n_positions=pd.Series(counts, dtype="int64"),
        cost_bps=cost_bps,
        notes=[
            "Univers = titres liquides d'aujourd'hui : biais de survie (portefeuille ET référence).",
            "Exécution supposée à la clôture ; coûts de 10 pb par unité de rotation.",
        ],
    )


# --------------------------------------------------------------------------- mesures

def summary_stats(returns: pd.Series) -> Dict[str, float]:
    """Rendement annualisé (géométrique), volatilité, Sharpe (rf 0), drawdown max."""
    r = pd.Series(returns).dropna()
    if len(r) < 2:
        return {"n_days": len(r)}
    eq = (1 + r).cumprod()
    years = len(r) / TRADING_DAYS
    vol = float(r.std(ddof=1) * np.sqrt(TRADING_DAYS))
    return {
        "n_days": int(len(r)),
        "total_return": float(eq.iloc[-1] - 1),
        "annual_return": float(eq.iloc[-1] ** (1 / years) - 1) if years > 0 else float("nan"),
        "annual_vol": vol,
        "sharpe": float(r.mean() / r.std(ddof=1) * np.sqrt(TRADING_DAYS)) if r.std() > 0 else float("nan"),
        "max_drawdown": float((eq / eq.cummax() - 1).min()),
    }


def selection_allocation_attribution(bt: StrategyBacktest) -> Dict[str, float]:
    """Écart avec la référence = sélection + allocation (voir ``PerformanceAttributor``)."""
    from financial_analyzer.integration.performance_attribution import PerformanceAttributor

    return PerformanceAttributor().attribute_selection_allocation(
        bt.portfolio, bt.selection_equal_weight, bt.benchmark,
    )


def position_contributions(weights: pd.Series, prices: pd.DataFrame, days: int = 63) -> pd.DataFrame:
    """Contribution de chaque ligne cible sur les ``days`` dernières séances.

    Rétrospectif, à poids constants (rééquilibrés chaque jour) : ce que les
    poids d'aujourd'hui auraient rapporté, pas une prévision.
    """
    cols = [c for c in weights.index if c in prices.columns]
    r = prices[cols].pct_change(fill_method=None).iloc[-days:].fillna(0.0)
    contrib = r.mul(weights[cols], axis=1).sum()
    return pd.DataFrame({
        "weight": weights[cols],
        "return": (1 + r).prod() - 1,
        "contribution": contrib,
    }).sort_values("contribution", ascending=False)


def risk_contributions(weights: pd.Series, prices: pd.DataFrame, days: int = TRADING_DAYS) -> pd.Series:
    """Part de chaque ligne dans la variance ex-ante du portefeuille (somme 1)."""
    cols = [c for c in weights.index if c in prices.columns]
    r = prices[cols].pct_change(fill_method=None).iloc[-days:].fillna(0.0)
    w = weights[cols].values
    cov = r.cov().values
    port_var = float(w @ cov @ w)
    if port_var <= 0:
        return pd.Series(0.0, index=cols)
    return pd.Series(w * (cov @ w) / port_var, index=cols).sort_values(ascending=False)


def large_daily_moves(weights: pd.Series, prices: pd.DataFrame, days: int = TRADING_DAYS,
                      threshold: float = 1.0) -> pd.DataFrame:
    """Lignes cibles ayant eu un rendement quotidien |r| >= ``threshold`` récemment.

    L'optimiseur (comme l'étude de validation) écarte ces jours, supposés être
    des erreurs de données ; s'ils sont réels (ex. MRNA +177 % le 19/08/2026,
    volume x28), le risque de la ligne y est sous-estimé. Le rapport les
    signale au lieu de les taire.
    """
    cols = [c for c in weights.index if c in prices.columns]
    r = prices[cols].pct_change(fill_method=None).iloc[-days:]
    rows = []
    for sym in cols:
        big = r[sym][r[sym].abs() >= threshold]
        for t, v in big.items():
            rows.append({"symbol": sym, "date": t, "return": float(v), "weight": float(weights[sym])})
    return pd.DataFrame(rows, columns=["symbol", "date", "return", "weight"])


def in_sample_stats(weights: pd.Series, prices: pd.DataFrame, days: int = TRADING_DAYS) -> Dict[str, float]:
    """Rendement, volatilité et Sharpe des poids donnés sur les ``days`` dernières séances.

    Mesure rétrospective (poids constants), pour comparer deux portefeuilles
    sur la même fenêtre ; ce n'est pas une prévision.
    """
    cols = [c for c in weights.index if c in prices.columns and weights[c] > 0]
    r = prices[cols].pct_change(fill_method=None).iloc[-days:].fillna(0.0)
    port = r.mul(weights[cols] / weights[cols].sum(), axis=1).sum(axis=1)
    vol = float(port.std(ddof=1) * np.sqrt(TRADING_DAYS))
    mean = float(port.mean() * TRADING_DAYS)
    return {"annual_return": mean, "annual_vol": vol, "sharpe": mean / vol if vol > 0 else float("nan")}


def rebalance_plan_summary(
    positions: List[Mapping],
    target_weights: pd.Series,
    equity: float,
    sell_symbols: List[str],
    buy_orders: List,
    cost_bps: float = COST_BPS,
) -> Dict[str, float]:
    """Ampleur du rééquilibrage du jour, à partir des positions et ordres réels."""
    held_value = {p["symbol"]: float(p.get("market_value", 0) or 0) for p in positions}
    sold = sum(abs(held_value.get(s, 0.0)) for s in sell_symbols)
    bought = sum(float(o.qty) * float(o.price) for o in buy_orders)
    traded = sold + bought
    return {
        "n_sells": len(sell_symbols),
        "n_buys": len(buy_orders),
        "value_sold": sold,
        "value_bought": bought,
        "turnover_pct_equity": traded / equity if equity > 0 else float("nan"),
        "estimated_cost": traded * cost_bps / 1e4,
        "n_target": int((target_weights > 0).sum()),
    }
