"""Univers d'actions du daemon : le même que celui de la validation.

``docs/research/VALIDATION_2026-12.md`` a validé les règles du daemon sur les
actions US cotées sur les grandes places (NYSE, NASDAQ, AMEX, ARCA, BATS),
hors ETF et fonds, puis réduites chaque jour aux 500 plus liquides
(``allocation.liquid_symbols``). Ce module fournit la première étape, la
liste des actions ; ``scripts/research/fetch_research_panel.py`` utilise le
même filtre, pour que recherche et production ne puissent pas diverger.

Avant ce module, le daemon tirait au hasard N symboles d'une base mondiale
(financedatabase, beaucoup d'OTC) : en dry-run, 230 symboles avec des cours
sur 1 000 tirés, et un portefeuille de petites valeurs jamais testées.
"""

from __future__ import annotations

import logging
import re
from typing import Iterable, List, Mapping

logger = logging.getLogger(__name__)

EXCHANGES = frozenset({"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS"})
FUND_WORDS = re.compile(
    r"\b(ETF|ETN|FUND|TRUST|ISHARES|SPDR|PROSHARES|INVESCO|VANGUARD|DIREXION|"
    r"WISDOMTREE|GLOBAL X|SPROTT|ULTRA|INDEX|PORTFOLIO|NOTES?)\b",
    re.I,
)
SYMBOL = re.compile(r"[A-Z]{1,5}")


def is_validated_equity(symbol: str, name: str, exchange: str) -> bool:
    """Le titre entre-t-il dans l'univers de validation (hors liquidité) ?"""
    if exchange not in EXCHANGES:
        return False
    if not SYMBOL.fullmatch(symbol or ""):
        return False
    return not FUND_WORDS.search(name or "")


def _get(asset, key):
    if isinstance(asset, Mapping):
        return asset.get(key)
    return getattr(asset, key, None)


def filter_assets(assets: Iterable) -> List[str]:
    """Symboles tradables et actifs de l'univers de validation, triés."""
    out = set()
    for a in assets:
        if _get(a, "status") not in (None, "active"):
            continue
        if _get(a, "tradable") is False:
            continue
        sym = _get(a, "symbol") or ""
        if is_validated_equity(sym, _get(a, "name") or "", _get(a, "exchange") or ""):
            out.add(sym)
    return sorted(out)


def us_equity_universe(api) -> List[str]:
    """Liste les actions US actives d'Alpaca et applique ``filter_assets``.

    ``api`` : client ``alpaca_trade_api.REST`` (``AlpacaAdapter.api``).
    """
    assets = api.list_assets(status="active", asset_class="us_equity")
    syms = filter_assets(assets)
    logger.info("Univers validé : %d actions sur %d actifs Alpaca", len(syms), len(assets))
    return syms
