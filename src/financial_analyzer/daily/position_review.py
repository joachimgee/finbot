"""Revue des positions détenues : règle de **rotation** (validée), SELL / HOLD.

Les anciennes règles stop-loss / SMA (SELL si perte < -8 %, ou perte et prix
sous SMA20/SMA50 ; BUY_MORE si gain et tendance) ont été **retirées** après
validation sur données réelles (``scripts/research/validate_trading_rules.py``,
hypothèse H4, voir ``docs/research/VALIDATION_2026-12.md``) : sur 2017-2026,
univers point-in-time des 500 actions US les plus liquides, elles coûtaient
-10,9 %/an (t de Newey-West -2,25) sans réduire le drawdown maximal.

La règle retenue est celle de la stratégie testée : à chaque rééquilibrage, on
garde les positions qui sont dans la sélection cible (meilleurs scores momentum
12-1) et on vend celles qui en sont sorties.

- Position courte : toujours clôturée (le daemon est long-only ; les shorts du
  compte sont des reliquats). La clôture est un BUY (``orders.close_order_for_position``).
- Position non évaluée aujourd'hui (absente des scores : données manquantes,
  hors univers) : HOLD, on ne vend pas à l'aveugle.
- Position évaluée et dans la cible : HOLD.
- Position évaluée et hors de la cible : SELL (rotation).
"""

from __future__ import annotations

from typing import Collection, Dict, List, Mapping

SELL = "SELL"
HOLD = "HOLD"
#: Conservé pour compatibilité des compteurs ; plus jamais produit.
BUY_MORE = "BUY_MORE"


def is_short(position: Mapping) -> bool:
    """Position courte : ``side == 'short'`` ou quantité négative."""
    side = str(position.get("side") or "").lower()
    if side in ("short", "long"):
        return side == "short"
    try:
        return float(position.get("qty", 0) or 0) < 0
    except (TypeError, ValueError):
        return False


def review_position(
    position: Mapping,
    target_symbols: Collection[str],
    scored_symbols: Collection[str],
) -> Dict:
    """Décision de rotation pour une position Alpaca (dict ``get_positions``)."""
    sym = position.get("symbol")
    short = is_short(position)
    side = "short" if short else "long"
    if short:
        return {"decision": SELL, "side": side,
                "reasons": ["Short hérité : le daemon est long-only, clôture"]}
    if sym not in scored_symbols:
        return {"decision": HOLD, "side": side,
                "reasons": ["Non évalué aujourd'hui (pas de score) : conservé"]}
    if sym in target_symbols:
        return {"decision": HOLD, "side": side, "reasons": ["Dans la sélection cible"]}
    return {"decision": SELL, "side": side, "reasons": ["Sorti de la sélection cible (rotation)"]}


def review_positions(
    positions: List[Mapping],
    target_symbols: Collection[str],
    scored_symbols: Collection[str],
) -> Dict[str, Dict]:
    """Décision pour chaque position : ``{symbol: review_position(...)}``."""
    target, scored = set(target_symbols), set(scored_symbols)
    return {p["symbol"]: review_position(p, target, scored) for p in positions}


def count_decisions(decisions: Mapping[str, Dict]) -> Dict[str, int]:
    """Nombre de positions par décision."""
    counts = {SELL: 0, HOLD: 0, BUY_MORE: 0}
    for d in decisions.values():
        counts[d["decision"]] = counts.get(d["decision"], 0) + 1
    return counts
