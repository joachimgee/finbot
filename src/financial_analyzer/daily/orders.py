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


def close_order_for_position(qty: float) -> Tuple[str, float]:
    """Côté et quantité (> 0) de l'ordre qui clôture une position.

    Long (qty > 0) -> SELL qty ; short (qty < 0) -> BUY |qty| (couverture).
    Correctif : le daemon envoyait un SELL de quantité négative sur les shorts
    (refusé par le gateway ; s'il était passé, il aurait *augmenté* le short).

    La quantité est **exacte** (fractions comprises, acceptées par le gateway) :
    l'arrondir clôturerait mal une position fractionnaire (10,6 arrondi à 11
    vendrait 0,4 action de trop et ouvrirait un short).
    """
    qty = float(qty)
    if not math.isfinite(qty) or qty == 0:
        raise ValueError(f"Quantité de position invalide: {qty}")
    shares = abs(qty)
    return ("sell" if qty > 0 else "buy"), (int(shares) if shares.is_integer() else shares)


#: Pas d'achat sous ce prix (penny stocks : spreads larges, manipulation).
DEFAULT_MIN_PRICE = 5.0


def plan_buy_orders(
    weights: Mapping[str, float],
    budget: float,
    prices: Mapping[str, float],
    current_qty: Optional[Mapping[str, float]] = None,
    max_position_value: Optional[float] = None,
    min_price: float = DEFAULT_MIN_PRICE,
) -> List[PlannedOrder]:
    """Ordres d'achat (entiers) pour atteindre ``weight * budget`` par symbole.

    ``max_position_value`` plafonne la valeur visée par ligne (typiquement
    equity / nombre de positions visé) : sans plafond, quand peu de lignes sont
    à acheter, tout le budget s'y concentre (constaté en dry-run : 4 achats à
    ~24 % de l'equity chacun). Le budget non utilisé reste en cash.
    Les titres cotant moins de ``min_price`` sont ignorés.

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
        if price < min_price:
            logger.info("%s ignoré : prix %.2f < %.2f", sym, price, min_price)
            continue
        held = float(current_qty.get(sym, 0) or 0)
        if held < 0:
            # Short détenu : un achat le couvrirait (voire le retournerait),
            # ce n'est pas une allocation longue. Les clôtures de short passent
            # uniquement par la revue des positions.
            logger.warning("%s détenu à découvert (%s) : pas d'achat d'allocation", sym, held)
            continue
        target_value = budget * w
        if max_position_value is not None:
            target_value = min(target_value, max_position_value)
        target = int(target_value / price)
        delta = target - int(held)
        if delta > 0:
            orders.append(PlannedOrder(sym, delta, "buy", float(price)))
    return orders


def fit_orders_to_budget(orders: List[PlannedOrder], budget: float) -> List[PlannedOrder]:
    """Réduit proportionnellement les achats pour que leur coût tienne dans ``budget``.

    Les quantités sont arrondies à l'entier inférieur ; un ordre ramené à 0
    est retiré. Sans dépassement, les ordres sont rendus tels quels.
    """
    cost = sum(o.qty * o.price for o in orders)
    if cost <= budget or cost <= 0:
        return list(orders)
    scale = max(budget, 0.0) / cost
    fitted = []
    for o in orders:
        qty = int(o.qty * scale)
        if qty > 0:
            fitted.append(PlannedOrder(o.symbol, qty, o.side, o.price))
    return fitted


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
