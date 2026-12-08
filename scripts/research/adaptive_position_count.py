"""H6 — Nombre de positions ADAPTATIF (critères fixés avant exécution, déc. 2026).

Question : au lieu d'un nombre fixe de lignes, le daemon peut-il choisir à
chaque analyse le nombre de positions adapté à la situation, et cela fait-il
mieux qu'un nombre fixe ? Chaque règle n'utilise que l'information disponible
le jour de la décision (aucune donnée future).

Cadre commun (configuration validée par H1-H4) : momentum 12-1, univers
point-in-time top 500, long-only, rééquilibrage hebdomadaire, 10 pb.
Évaluation 2018-01 -> 2026-11 (2017 sert d'historique à R1), sous-périodes
2018-01..2021-06 et 2021-07..2026-11.

Règles testées :
R1 « walk-forward » : à chaque rééquilibrage, on simule (sur le passé
   seulement) les portefeuilles à N fixe, N ∈ {10, 15, 20, 30, 45, 60, 100,
   150}, et on retient le N au meilleur Sharpe net des 3 dernières années
   (au moins 1 an d'historique). Sensibilité (non décisionnelle) : 1 an, 5 ans.
R2 « optimisation de Grinold » : rendement attendu de chaque titre
   alpha_i ∝ volatilité_i × z-score du momentum_i (loi de Grinold-Kahn ;
   l'échelle de l'IC ne change pas le résultat car on maximise le Sharpe).
   Covariance : Ledoit-Wolf sur 252 jours. Portefeuille long-only au Sharpe
   ex-ante maximal parmi les 150 meilleurs scores, poids max 10 % ; les
   lignes < 0,5 % sont retirées (taille d'ordre minimale). Le nombre de
   lignes en découle. Sensibilité (non décisionnelle) : poids max 5 % et 20 %.

Références : N fixe = 15 (règle actuelle du daemon, choisie avec le recul
par H5, donc référence favorable) et N fixe = 30 (ancienne base).

Décision (fixée avant exécution) : une règle adaptative est adoptée si
(a) son Sharpe net 2018-2026 >= Sharpe(N=15) - 0,05, ET
(b) sur chaque sous-période, Sharpe >= Sharpe(N=30) - 0,05.
Si les deux règles passent, on prend celle au meilleur Sharpe net. Si aucune
ne passe, on garde N = 15 fixe et on documente que l'adaptatif n'apporte rien.
Tests appariés (t de Newey-West) rapportés contre N = 15.

Usage :
    python scripts/research/adaptive_position_count.py --panel /chemin/panel --out h6.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_trading_rules import (  # noqa: E402
    ANN, benchmark_returns, load_panel, momentum_score, momentum_12_1, nw_tstat,
    perf, pit_universe, run_portfolio, top_n_weights,
)

EVAL_START = "2018-01-01"
SIM_START = "2017-01-01"
SPLITS = [("2018-01-01", "2021-06-30"), ("2021-07-01", "2026-12-31")]
GRID = (10, 15, 20, 30, 45, 60, 100, 150)
REB = 5
TOL = 0.05


def periods(r, bench):
    out = {"full": perf(r, bench)}
    for a, b in SPLITS:
        out[f"{a[:7]}..{b[:7]}"] = perf(r.loc[a:b], bench.loc[a:b])
    return out


# --------------------------------------------------------------------------- R1

def walk_forward_rule(fixed_series: dict, window: int, min_hist: int = 252):
    """Renvoie n_of(t) : N au meilleur Sharpe net trailing (données <= t)."""
    df = pd.DataFrame(fixed_series)

    def n_of(t):
        hist = df.loc[:t].iloc[-window:]
        if len(hist) < min_hist:
            return 30
        sr = hist.mean() / hist.std()
        return int(sr.idxmax())
    return n_of


def adaptive_weights(scores, universe, n_of, log):
    def fn(t):
        n = n_of(t)
        log[t] = n
        return top_n_weights(scores, universe, n, "equal")(t)
    return fn


# --------------------------------------------------------------------------- R2

def grinold_weights(mom_raw, universe, rets, cap, log, n_cand=150, min_w=0.005):
    import cvxpy as cp
    from sklearn.covariance import LedoitWolf

    def fn(t):
        s = mom_raw.loc[t].where(universe.loc[t]).dropna()
        if len(s) < 50:
            return pd.Series(dtype=float)
        z = (s - s.mean()) / s.std()
        cand = z.nlargest(n_cand).index
        hist = rets.loc[:t, cand].iloc[-252:]
        cand = hist.columns[hist.notna().mean() >= 0.9]
        hist = hist[cand].fillna(0.0)
        sig = hist.std().values
        alpha = sig * z[cand].values
        cov = LedoitWolf().fit(hist.values).covariance_
        cov = (cov + cov.T) / 2
        k = len(cand)
        y = cp.Variable(k)
        prob = cp.Problem(cp.Minimize(cp.quad_form(y, cp.psd_wrap(cov))),
                          [alpha @ y == 1, y >= 0, y <= cap * cp.sum(y)])
        try:
            prob.solve(solver=cp.CLARABEL)
        except Exception:
            prob.solve(solver=cp.OSQP)
        if y.value is None:
            log[t] = 0
            return pd.Series(dtype=float)
        w = np.clip(y.value, 0, None)
        w = w / w.sum()
        w = pd.Series(w, index=cand)
        w = w[w >= min_w]
        w = w / w.sum()
        log[t] = len(w)
        return w
    return fn


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cost-bps", type=float, default=10.0)
    args = ap.parse_args()

    close, volume, rets = load_panel(Path(args.panel))
    universe = pit_universe(close, volume)
    mom_s = momentum_score(close)
    mom_raw = momentum_12_1(close)
    sim_dates = close.loc[SIM_START:].index
    dates = close.loc[EVAL_START:].index
    bench = benchmark_returns(rets, universe, dates)
    report = {"meta": {"grid": GRID, "rebalance_every": REB, "cost_bps": args.cost_bps,
                       "eval_start": EVAL_START}}
    series = {}

    print("Séries à N fixe (historique pour R1)…", flush=True)
    fixed_hist = {}
    for n in GRID:
        fixed_hist[n] = run_portfolio(top_n_weights(mom_s, universe, n, "equal"),
                                      rets, sim_dates, REB, args.cost_bps)["ret"]

    print("Références sur la fenêtre d'évaluation…", flush=True)
    for n in (15, 30):
        series[f"fixed_{n}"] = run_portfolio(top_n_weights(mom_s, universe, n, "equal"),
                                             rets, dates, REB, args.cost_bps)["ret"]

    n_logs = {}
    for name, window in (("R1_wf_3y", 756), ("R1_wf_1y", 252), ("R1_wf_5y", 1260)):
        print(f"{name}…", flush=True)
        log = {}
        series[name] = run_portfolio(
            adaptive_weights(mom_s, universe, walk_forward_rule(fixed_hist, window), log),
            rets, dates, REB, args.cost_bps)["ret"]
        n_logs[name] = pd.Series(log)

    for name, cap in (("R2_grinold_cap10", 0.10), ("R2_grinold_cap5", 0.05), ("R2_grinold_cap20", 0.20)):
        print(f"{name}…", flush=True)
        log = {}
        series[name] = run_portfolio(grinold_weights(mom_raw, universe, rets, cap, log),
                                     rets, dates, REB, args.cost_bps)["ret"]
        n_logs[name] = pd.Series(log)

    res = {}
    for name, r in series.items():
        res[name] = periods(r, bench)
        if name != "fixed_15":
            d = (r - series["fixed_15"]).dropna()
            res[name]["paired_vs_fixed_15"] = {"diff_ann": float(d.mean() * ANN), "paired_t": nw_tstat(d)}
        if name in n_logs:
            nl = n_logs[name]
            res[name]["n_positions"] = {"mean": float(nl.mean()), "min": int(nl.min()),
                                        "max": int(nl.max()),
                                        "quartiles": [float(x) for x in nl.quantile([.25, .5, .75])],
                                        "by_year": {str(y): float(v) for y, v in nl.groupby(nl.index.year).mean().items()}}
        f = res[name]["full"]
        print(f"  {name}: ret {f['ann_return']:.1%} vol {f['ann_vol']:.1%} Sharpe {f['sharpe']:.2f} "
              f"DD {f['max_dd']:.1%}", flush=True)
    res["benchmark"] = periods(bench, bench)

    def sh(name, p="full"):
        return res[name][p]["sharpe"]

    decision = {}
    for name in ("R1_wf_3y", "R2_grinold_cap10"):
        a = sh(name) >= sh("fixed_15") - TOL
        b = all(sh(name, f"{x[:7]}..{y[:7]}") >= sh("fixed_30", f"{x[:7]}..{y[:7]}") - TOL for x, y in SPLITS)
        decision[name] = {"criterion_a": bool(a), "criterion_b": bool(b), "passes": bool(a and b)}
    passing = [n for n in decision if decision[n]["passes"]]
    decision["adopted"] = max(passing, key=sh) if passing else "fixed_15"
    res["decision"] = decision
    report["results"] = res
    print(f"Décision : {decision}", flush=True)
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
