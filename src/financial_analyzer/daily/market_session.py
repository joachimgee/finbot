"""Fenêtre de rééquilibrage hebdomadaire : marché ouvert, lundi (ou mardi si lundi férié).

Pourquoi : le budget d'achat est ``min(cash, marge)``. Si les ordres partent
avant l'ouverture (cron d'hiver à 08:35 ET) ou un jour férié, les ventes
restent en attente, leur produit n'est pas dans le cash, et les achats sont
réduits au cash déjà disponible : le portefeuille reste en partie en cash une
semaine entière. On ne trade donc que marché ouvert.

Le workflow se déclenche lundi ET mardi ; le run du mardi ne rééquilibre que si
le lundi n'était pas une séance (férié), pour garder un seul rééquilibrage par
semaine.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Optional

import pandas as pd

MARKET_TZ = "America/New_York"


@dataclass(frozen=True)
class RebalanceDecision:
    proceed: bool
    reason: str


def rebalance_decision(
    is_open: bool,
    today: date,
    monday_was_trading_day: Optional[bool],
    scheduled: bool,
) -> RebalanceDecision:
    """Décide si le run doit passer des ordres (fonction pure).

    Args:
        is_open: le marché est ouvert maintenant (horloge Alpaca).
        today: date du jour à New York.
        monday_was_trading_day: le lundi de cette semaine était une séance
            (calendrier Alpaca) ; utilisé seulement le mardi.
        scheduled: run déclenché par le cron hebdomadaire (sinon : manuel).
    """
    if not is_open:
        return RebalanceDecision(False, "marché fermé (avant l'ouverture, après la clôture ou jour férié)")
    if not scheduled:
        return RebalanceDecision(True, "run manuel, marché ouvert")
    weekday = today.weekday()
    if weekday == 0:
        return RebalanceDecision(True, "lundi, marché ouvert")
    if weekday == 1:
        if monday_was_trading_day is False:
            return RebalanceDecision(True, "mardi après un lundi férié, marché ouvert")
        return RebalanceDecision(False, "mardi : le rééquilibrage de la semaine a eu lieu lundi")
    return RebalanceDecision(False, f"run programmé un jour inattendu ({today:%A})")


def _clock_field(clock: Any, name: str) -> Any:
    return clock.get(name) if isinstance(clock, dict) else getattr(clock, name)


def check_rebalance_window(api: Any, scheduled: bool) -> RebalanceDecision:
    """Interroge l'horloge et le calendrier Alpaca (``api`` : ``tradeapi.REST``)."""
    clock = api.get_clock()
    is_open = bool(_clock_field(clock, "is_open"))
    now = pd.Timestamp(_clock_field(clock, "timestamp"))
    now = now.tz_localize("UTC") if now.tzinfo is None else now
    today = now.tz_convert(MARKET_TZ).date()

    monday_was_trading_day: Optional[bool] = None
    if scheduled and today.weekday() == 1:
        monday = today - timedelta(days=1)
        days = api.get_calendar(start=monday.isoformat(), end=monday.isoformat())
        monday_was_trading_day = any(
            pd.Timestamp(_clock_field(d, "date")).date() == monday for d in days
        )
    return rebalance_decision(is_open, today, monday_was_trading_day, scheduled)
