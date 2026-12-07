"""Revue des positions détenues : SELL / HOLD / BUY_MORE.

Règles reprises à l'identique du daemon (étape 0), rendues testables :

- SELL si perte latente < -8 % (stop loss) ;
- SELL si perte < -5 % et prix < SMA20 ;
- SELL si perte < -3 % et prix < SMA50 ;
- BUY_MORE si gain > 5 %, SMA20 > SMA50 et prix > SMA20 ;
- HOLD sinon, ou si l'historique est insuffisant (< 20 barres) ou en erreur.

Positions courtes (qty < 0) : ``unrealized_plpc`` d'Alpaca est déjà orienté
(positif quand le prix baisse), donc le stop loss s'applique tel quel. Les
règles de tendance sont en miroir (prix > SMA = défavorable). SELL signifie
« clôturer » : l'ordre correspondant est un BUY de couverture (voir
``orders.close_order_for_position``). Un short n'est jamais en BUY_MORE : le
daemon n'ouvre que des positions longues, renforcer un short serait une vente.
"""

from __future__ import annotations

from typing import Dict, List, Mapping, Optional

import pandas as pd

SELL = "SELL"
HOLD = "HOLD"
BUY_MORE = "BUY_MORE"

MIN_BARS = 20
STOP_LOSS = -0.08


def is_short(position: Mapping) -> bool:
    """Position courte : ``side == 'short'`` ou quantité négative."""
    side = str(position.get("side") or "").lower()
    if side in ("short", "long"):
        return side == "short"
    try:
        return float(position.get("qty", 0) or 0) < 0
    except (TypeError, ValueError):
        return False


def review_position(position: Mapping, bars: Optional[pd.DataFrame]) -> Dict:
    """Décision pour une position Alpaca (dict ``get_positions``) et ses barres."""
    try:
        short = is_short(position)
        side = "short" if short else "long"
        plpc = float(position.get("unrealized_plpc", 0) or 0)
        market_value = float(position.get("market_value", 0) or 0)
        if bars is None or len(bars) < MIN_BARS:
            return {"decision": HOLD, "reasons": ["Pas assez de données"], "side": side}

        closes = bars["close"].to_numpy(dtype=float)
        price = float(closes[-1])
        sma_20 = float(closes[-20:].mean())
        sma_50 = float(closes[-50:].mean()) if len(closes) >= 50 else sma_20

        if plpc < STOP_LOSS:
            decision, reason = SELL, f"Stop loss {plpc:.1%}" + (" (short)" if short else "")
        elif short:
            if plpc < -0.05 and price > sma_20:
                decision, reason = SELL, f"Perte {plpc:.1%} + tendance haussière contre le short (prix > SMA20)"
            elif plpc < -0.03 and price > sma_50:
                decision, reason = SELL, f"Perte {plpc:.1%} + fort signal haussier contre le short (prix > SMA50)"
            elif abs(plpc) < 0.05:
                decision, reason = HOLD, "Position stable (short)"
            else:
                decision, reason = HOLD, f"P&L {plpc:+.1%} (short)"
        elif plpc < -0.05 and price < sma_20:
            decision, reason = SELL, f"Perte {plpc:.1%} + tendance baissière (prix < SMA20)"
        elif plpc < -0.03 and price < sma_50:
            decision, reason = SELL, f"Perte {plpc:.1%} + fort signal baissier (prix < SMA50)"
        elif plpc > 0.05 and sma_20 > sma_50 and price > sma_20:
            decision, reason = BUY_MORE, f"Gain {plpc:.1%} + tendance haussière"
        elif abs(plpc) < 0.05:
            decision, reason = HOLD, "Position stable"
        else:
            decision, reason = HOLD, f"P&L {plpc:+.1%}"

        return {
            "decision": decision,
            "reasons": [reason],
            "side": side,
            "unrealized_plpc": plpc,
            "market_value": market_value,
            "current_price": price,
            "sma_20": sma_20,
            "sma_50": sma_50,
        }
    except Exception as e:  # une position illisible ne doit jamais être vendue
        return {"decision": HOLD, "reasons": [f"Erreur: {e}"]}


def review_positions(
    positions: List[Mapping], bars_by_symbol: Mapping[str, pd.DataFrame]
) -> Dict[str, Dict]:
    """Décision pour chaque position : ``{symbol: review_position(...)}``."""
    return {
        p["symbol"]: review_position(p, bars_by_symbol.get(p["symbol"]))
        for p in positions
    }


def count_decisions(decisions: Mapping[str, Dict]) -> Dict[str, int]:
    """Nombre de positions par décision."""
    counts = {SELL: 0, HOLD: 0, BUY_MORE: 0}
    for d in decisions.values():
        counts[d["decision"]] = counts.get(d["decision"], 0) + 1
    return counts
