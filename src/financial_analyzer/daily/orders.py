"""Plan d'ordres d'achat et soumission via ``OrderGateway``."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlannedOrder:
    symbol: str
    qty: int
    side: str
    price: float


def close_order_for_position(qty: float) -> Tuple[str, int]:
    """Côté et quantité (> 0) de l'ordre qui clôture une position.

    Long (qty > 0) -> SELL qty ; short (qty < 0) -> BUY |qty| (couverture).
    Correctif : le daemon envoyait un SELL de quantité négative sur les shorts
    (refusé par le gateway ; s'il était passé, il aurait *augmenté* le short).
    """
    qty = float(qty)
    if not math.isfinite(qty) or qty == 0:
        raise ValueError(f"Quantité de position invalide: {qty}")
    shares = int(round(abs(qty)))
    if shares <= 0:
        raise ValueError(f"Quantité de position invalide: {qty}")
    return ("sell" if qty > 0 else "buy"), shares


def plan_buy_orders(
    weights: Mapping[str, float],
    budget: float,
    prices: Mapping[str, float],
    current_qty: Optional[Mapping[str, float]] = None,
) -> List[PlannedOrder]:
    """Ordres d'achat (entiers) pour atteindre ``weight * budget`` par symbole.

    Ne produit **que des achats** : si la quantité détenue dépasse déjà la cible
    (cas d'un BUY_MORE), aucun ordre. Correctif : l'ancien daemon pouvait
    transformer un BUY_MORE en vente. Les ventes ne viennent que de la revue
    des positions (SELL).
    """
    current_qty = current_qty or {}
    orders = []
    for sym, w in weights.items():
        price = prices.get(sym)
        if w <= 0 or price is None or not math.isfinite(price) or price <= 0:
            continue
        held = float(current_qty.get(sym, 0) or 0)
        if held < 0:
            # Short détenu : un achat le couvrirait (voire le retournerait),
            # ce n'est pas une allocation longue. Les clôtures de short passent
            # uniquement par la revue des positions.
            logger.warning("%s détenu à découvert (%s) : pas d'achat d'allocation", sym, held)
            continue
        target = int(budget * w / price)
        delta = target - int(held)
        if delta > 0:
            orders.append(PlannedOrder(sym, delta, "buy", float(price)))
    return orders


def submit_planned_orders(
    gateway, orders: List[PlannedOrder], dry_run: bool = False
) -> Tuple[int, int]:
    """Soumet les ordres via le gateway. Retourne (soumis, échecs).

    ``dry_run`` : garde, risque et audit appliqués, sans soumission réelle.
    """
    submitted = failed = 0
    for o in orders:
        try:
            result = gateway.submit(
                o.symbol, o.qty, o.side, price=o.price, order_type="market", dry_run=dry_run
            )
            if result:
                submitted += 1
                print(f"  ✅ {o.side.upper()} {o.symbol}: {o.qty} shares @ ${o.price:.2f}")
            else:
                failed += 1
                print(f"  ❌ {o.symbol}: rejeté par le gateway")
        except Exception as e:
            failed += 1
            print(f"  ❌ {o.symbol}: {e}")
    return submitted, failed
