"""
Étapes du run quotidien, extraites de ``scripts/professional_analysis_daemon.py``.

Le daemon est le moteur unique signaux -> allocation -> ordres. Ses décisions
vivent ici sous forme de fonctions pures (sans I/O broker) pour être testées :

- ``position_review`` : décision SELL / HOLD / BUY_MORE sur les positions détenues.
- ``scoring``         : fusion du score professionnel et du signal multi-sources.
- ``allocation``      : nombre de positions visé, sélection des candidats, budget.
- ``orders``          : plan d'ordres d'achat et exécution via ``OrderGateway``.
"""

from financial_analyzer.daily.position_review import (
    review_position,
    review_positions,
    count_decisions,
)
from financial_analyzer.daily.scoring import merge_fused_score
from financial_analyzer.daily.allocation import (
    target_position_count,
    rank_candidates,
    buy_budget,
)
from financial_analyzer.daily.orders import (
    PlannedOrder,
    plan_buy_orders,
    submit_planned_orders,
)

__all__ = [
    "review_position",
    "review_positions",
    "count_decisions",
    "merge_fused_score",
    "target_position_count",
    "rank_candidates",
    "buy_budget",
    "PlannedOrder",
    "plan_buy_orders",
    "submit_planned_orders",
]
