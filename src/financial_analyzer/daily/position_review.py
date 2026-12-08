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
- Position dans la cible : HOLD.
- Position hors de la cible (y compris sortie de l'univers liquide) : SELL,
  comme dans la simulation validée.
- Exception : position sans cours aujourd'hui (problème de données) : HOLD,
  on ne vend pas à l'aveugle. Le daemon récupère explicitement les cours des
  titres détenus, donc ce cas signale une vraie anomalie.

Avant décembre 2026, une position « non évaluée » était conservée. Avec un
univers tiré au hasard à chaque run, cela gardait indéfiniment des lignes
jamais réévaluées (27 sur 55 au dry-run du 08/12/2026).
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
    priced_symbols: Collection[str],
) -> Dict:
    """Décision de rotation pour une position Alpaca (dict ``get_positions``)."""
    sym = position.get("symbol")
    short = is_short(position)
    side = "short" if short else "long"
    if short:
        return {"decision": SELL, "side": side,
                "reasons": ["Short hérité : le daemon est long-only, clôture"]}
    if sym in target_symbols:
        return {"decision": HOLD, "side": side, "reasons": ["Dans la sélection cible"]}
    if sym not in priced_symbols:
        return {"decision": HOLD, "side": side,
                "reasons": ["Cours indisponibles aujourd'hui : conservé (à vérifier)"]}
    return {"decision": SELL, "side": side, "reasons": ["Hors de la sélection cible (rotation)"]}


def review_positions(
    positions: List[Mapping],
    target_symbols: Collection[str],
    priced_symbols: Collection[str],
) -> Dict[str, Dict]:
    """Décision pour chaque position : ``{symbol: review_position(...)}``."""
    target, priced = set(target_symbols), set(priced_symbols)
    return {p["symbol"]: review_position(p, target, priced) for p in positions}


def count_decisions(decisions: Mapping[str, Dict]) -> Dict[str, int]:
    """Nombre de positions par décision."""
    counts = {SELL: 0, HOLD: 0, BUY_MORE: 0}
    for d in decisions.values():
        counts[d["decision"]] = counts.get(d["decision"], 0) + 1
    return counts
