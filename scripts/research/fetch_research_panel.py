"""Panel de recherche quasi sans biais de survie (Alpaca, flux SIP, 2016 →).

Univers = actions US des grandes places (NYSE, NASDAQ, AMEX, ARCA, BATS),
**actives et inactives** (sociétés retirées de la cote incluses), hors ETF /
fonds / trusts (heuristique sur le nom) et hors symboles exotiques.
Sauvegarde deux panels (dates × symboles) : clôtures ajustées et volumes.

Usage :
    python scripts/research/fetch_research_panel.py --out /chemin/panel
"""
from __future__ import annotations

import argparse
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

TRADING = "https://paper-api.alpaca.markets/v2/assets"
DATA = "https://data.alpaca.markets/v2/stocks/bars"
EXCHANGES = {"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS"}
FUND_WORDS = re.compile(
    r"\b(ETF|ETN|FUND|TRUST|ISHARES|SPDR|PROSHARES|INVESCO|VANGUARD|DIREXION|"
    r"WISDOMTREE|GLOBAL X|SPROTT|ULTRA|INDEX|PORTFOLIO|NOTES?)\b",
    re.I,
)


def _headers():
    key = os.environ.get("APCA_API_KEY_ID") or os.environ["ALPACA_API_KEY"]
    sec = os.environ.get("APCA_API_SECRET_KEY") or os.environ["ALPACA_SECRET_KEY"]
    return {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec}


def list_symbols() -> pd.DataFrame:
    rows = []
    for status in ("active", "inactive"):
        r = requests.get(TRADING, headers=_headers(),
                         params={"status": status, "asset_class": "us_equity"}, timeout=120)
        r.raise_for_status()
        for a in r.json():
            sym, name = a["symbol"], a.get("name") or ""
            if a["exchange"] not in EXCHANGES:
                continue
            if not re.fullmatch(r"[A-Z]{1,5}", sym):
                continue
            if FUND_WORDS.search(name):
                continue
            rows.append({"symbol": sym, "status": status, "name": name, "exchange": a["exchange"]})
    df = pd.DataFrame(rows).drop_duplicates("symbol")
    return df


def fetch_batch(symbols, start, end, max_retries=10):
    bars = []
    token = None
    last_err = None
    while True:
        params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start, "end": end,
                  "adjustment": "all", "feed": "sip", "limit": 10000}
        if token:
            params["page_token"] = token
        for attempt in range(max_retries):
            try:
                r = requests.get(DATA, headers=_headers(), params=params, timeout=120)
                if r.status_code == 429 or r.status_code >= 500:
                    last_err = f"HTTP {r.status_code}"
                    time.sleep(min(60, 2 ** attempt))
                    continue
                r.raise_for_status()
                break
            except requests.RequestException as e:
                last_err = repr(e)
                time.sleep(min(60, 2 ** attempt))
        else:
            raise RuntimeError(f"échec batch {symbols[0]}…: {last_err}")
        js = r.json()
        for sym, lst in (js.get("bars") or {}).items():
            for b in lst:
                bars.append((b["t"][:10], sym, b["c"], b["v"]))
        token = js.get("next_page_token")
        if not token:
            return bars


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", default="2016-01-01")
    ap.add_argument("--end", default="2026-11-30")
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    meta = list_symbols()
    meta.to_csv(out / "symbols.csv", index=False)
    syms = meta["symbol"].tolist()
    print(f"{len(syms)} symboles ({(meta.status == 'inactive').sum()} inactifs)", flush=True)

    batches = [syms[i:i + args.batch] for i in range(0, len(syms), args.batch)]
    parts = out / "parts"
    parts.mkdir(exist_ok=True)
    t0 = time.time()

    def job(i_b):
        i, b = i_b
        f = parts / f"{i:04d}.parquet"
        if f.exists():  # reprise : lot déjà récupéré
            return i
        res = fetch_batch(b, args.start, args.end)
        pd.DataFrame(res, columns=["date", "symbol", "close", "volume"]).to_parquet(f)
        return i

    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for _ in ex.map(job, enumerate(batches)):
            done += 1
            if done % 10 == 0 or done == len(batches):
                print(f"  {done}/{len(batches)} lots, {time.time() - t0:.0f}s", flush=True)

    df = pd.concat([pd.read_parquet(f) for f in sorted(parts.glob("*.parquet"))], ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    close = df.pivot(index="date", columns="symbol", values="close").sort_index().astype("float32")
    volume = df.pivot(index="date", columns="symbol", values="volume").sort_index().astype("float32")
    close.to_parquet(out / "close.parquet")
    volume.to_parquet(out / "volume.parquet")
    print(f"OK: {close.shape[0]} dates × {close.shape[1]} symboles -> {out}", flush=True)


if __name__ == "__main__":
    main()
