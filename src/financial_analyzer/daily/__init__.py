"""
Étapes du run quotidien, extraites de ``scripts/professional_analysis_daemon.py``.

Le daemon est le moteur unique signaux -> allocation -> ordres. Ses décisions
vivent ici sous forme de fonctions pures (sans I/O broker) pour être testées :

- ``position_review`` : décision SELL / HOLD / BUY_MORE sur les positions détenues.
- ``scoring``         : fusion du score professionnel et du signal multi-sources.
- ``allocation``      : nombre de positions visé, sélection des candidats, budget.
- ``optimal_portfolio``: portefeuille cible optimal, nombre de lignes adaptatif (H6).
- ``universe``        : univers de validation (actions US Alpaca, hors ETF / fonds).
- ``report``          : étape 8, rapport sur la cible et le compte réel (après les ordres).
- ``market_session``  : fenêtre de rééquilibrage (marché ouvert, lundi ou mardi si lundi férié).
- ``orders``          : ordres de clôture (long/short), plan d'achats, exécution via ``OrderGateway``.
"""

from financial_analyzer.daily.position_review import (
    is_short,
    review_position,
    review_positions,
    count_decisions,
)
from financial_analyzer.daily.scoring import merge_fused_score
from financial_analyzer.daily.allocation import (
    target_position_count,
    rank_candidates,
    buy_budget,
    max_position_value,
    liquid_symbols,
    select_target,
)
from financial_analyzer.daily.orders import (
    PlannedOrder,
    close_order_for_position,
    plan_buy_orders,
    fit_orders_to_budget,
    submit_planned_orders,
)
from financial_analyzer.daily.optimal_portfolio import optimal_target_weights
from financial_analyzer.daily.market_session import (
    RebalanceDecision,
    rebalance_decision,
    check_rebalance_window,
)

__all__ = [
    "is_short",
    "review_position",
    "review_positions",
    "count_decisions",
    "merge_fused_score",
    "target_position_count",
    "rank_candidates",
    "buy_budget",
    "max_position_value",
    "liquid_symbols",
    "select_target",
    "PlannedOrder",
    "close_order_for_position",
    "plan_buy_orders",
    "fit_orders_to_budget",
    "submit_planned_orders",
    "optimal_target_weights",
    "RebalanceDecision",
    "rebalance_decision",
    "check_rebalance_window",
]
