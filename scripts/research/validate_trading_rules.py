"""Validation statistique des règles de décision du daemon (données réelles).

Critères PRÉ-ENREGISTRÉS (fixés avant de voir les résultats) :

Statistique : t-stat de Newey-West (HAC, 21 retards) ; « validé » si |t| >= 3
(seuil de Harvey, Liu & Zhu 2016 pour tenir compte des tests multiples),
« faible » si 2 <= |t| < 3, sinon « non distinguable du bruit ».
Comparaisons de stratégies : t de Newey-West sur la différence quotidienne
des rendements nets (test apparié).

H1 — source `technical` : conservée seulement si (a) son IC est validé (t >= 3)
     ET (b) l'ajouter au momentum améliore l'excès de rendement net long-only
     (t apparié >= 2). Sinon poids 0.
H2 — Black-Litterman : adopté seulement s'il bat l'équipondération en net
     (t apparié >= 2). Sinon on garde l'équipondération (plus simple).
H3 — fréquence de rééquilibrage : on retient celle au meilleur Sharpe net
     d'excès, en signalant que 4 essais ont été faits (tests multiples).
H4 — règles stop-loss / SMA : conservées si elles améliorent le rendement net
     (t apparié >= 2), OU réduisent le drawdown max d'au moins 25 % (relatif)
     sans dégrader le Sharpe net de plus de 0,1. Sinon supprimées.
H5 — nombre de positions (ajouté en déc. 2026, fixé avant exécution) :
     N ∈ {15, 30, 60, 100, 150}, momentum seul, équipondéré, rééquilibrage
     hebdomadaire (config. retenue après H1-H4), 10 pb. On retient le N au
     meilleur Sharpe net sur la période complète ; si un N plus grand a un
     Sharpe à moins de 0,05 du meilleur, on prend le plus grand (même
     rendement ajusté, moins de risque spécifique). Le résultat est accepté
     seulement si le N retenu reste dans les 0,10 de Sharpe du meilleur sur
     chacune des deux sous-périodes ; sinon on garde la règle actuelle du
     daemon et on le documente. 5 essais : écarts non significatifs à ne pas
     sur-lire. Sensibilité à 25 pb rapportée, non décisionnelle.

Protocole :
- Univers point-in-time : chaque jour, les 500 actions US les plus liquides
  (médiane 60 j du volume en dollars), prix >= 5 $, >= 240 barres valides sur
  252 j. Sociétés retirées de la cote incluses (biais de survie réduit).
- Signal calculé à la clôture t, appliqué au rendement t -> t+1.
- Coûts : 10 pb par unité de turnover (aller simple) ; sensibilité à 25 pb.
  Alpaca ne facture pas de commission : c'est un coût d'exécution (écart +
  impact), hypothèse prudente pour des titres liquides.
- Long-only, comme le daemon. Référence : équipondération de l'univers.
- Période d'évaluation : 2017-01 -> 2026-11 (2016 sert au calcul du momentum),
  plus deux sous-périodes pour la stabilité.

Limites assumées : exécution supposée à la clôture ; rendement de sortie nul
pour une action qui disparaît (pas de rendement de radiation) ; le daemon
combine aussi un « score professionnel » (~300 facteurs) non reproduit ici ;
la rotation quotidienne du daemon est approchée par un rééquilibrage périodique.

Usage :
    python scripts/research/validate_trading_rules.py --panel /chemin/panel --out rapport.json
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

warnings.filterwarnings("ignore", category=RuntimeWarning)
import logging
logging.disable(logging.INFO)

ANN = 252
NW_LAGS = 21
EVAL_START = "2017-01-01"
SPLITS = [("2017-01-01", "2021-06-30"), ("2021-07-01", "2026-12-31")]


# --------------------------------------------------------------------------- stats

def nw_tstat(x, lags: int = NW_LAGS) -> float:
    """t-stat de la moyenne avec erreur standard de Newey-West (Bartlett)."""
    x = np.asarray(pd.Series(x).dropna(), dtype=float)
    n = len(x)
    if n < 30:
        return float("nan")
    e = x - x.mean()
    var = e @ e / n
    for lag in range(1, min(lags, n - 1) + 1):
        w = 1.0 - lag / (lags + 1.0)
        var += 2.0 * w * (e[lag:] @ e[:-lag]) / n
    if var <= 0:
        return float("nan")
    return float(x.mean() / np.sqrt(var / n))


def sharpe(r) -> float:
    r = pd.Series(r).dropna()
    return float(r.mean() / r.std(ddof=1) * np.sqrt(ANN)) if len(r) > 2 and r.std() > 0 else float("nan")


def max_drawdown(r) -> float:
    eq = (1 + pd.Series(r).fillna(0)).cumprod()
    return float((eq / eq.cummax() - 1).min())


def verdict(t: float) -> str:
    if not np.isfinite(t):
        return "n/a"
    if abs(t) >= 3:
        return "validé" if t > 0 else "validé (négatif)"
    if abs(t) >= 2:
        return "faible"
    return "bruit"


def perf(r, bench=None) -> dict:
    r = pd.Series(r).dropna()
    out = {
        "ann_return": float(r.mean() * ANN),
        "ann_vol": float(r.std() * np.sqrt(ANN)),
        "sharpe": sharpe(r),
        "max_dd": max_drawdown(r),
    }
    if bench is not None:
        ex = (r - pd.Series(bench).reindex(r.index)).dropna()
        out.update({
            "excess_ann": float(ex.mean() * ANN),
            "info_ratio": sharpe(ex),
            "excess_t": nw_tstat(ex),
        })
    return out


def by_period(r, bench=None) -> dict:
    r = pd.Series(r)
    res = {"full": perf(r, bench)}
    for a, b in SPLITS:
        res[f"{a[:7]}..{b[:7]}"] = perf(r.loc[a:b], None if bench is None else pd.Series(bench).loc[a:b])
    return res


# --------------------------------------------------------------------------- data

def load_panel(path: Path):
    close = pd.read_parquet(path / "close.parquet").astype("float64")
    volume = pd.read_parquet(path / "volume.parquet").astype("float64")
    close = close.loc[:, close.notna().sum() > 260]
    volume = volume.reindex_like(close)
    rets = close.pct_change(fill_method=None)
    # Garde-fou données : rendements absurdes (ticker réutilisé, erreur) -> NaN.
    rets = rets.where(rets.abs() < 1.0)
    return close, volume, rets


def pit_universe(close, volume, size=500, min_price=5.0):
    dv = (close * volume).rolling(60, min_periods=40).median()
    valid = close.notna().rolling(252, min_periods=1).sum() >= 240
    elig = valid & (close >= min_price) & dv.notna()
    rank = dv.where(elig).rank(axis=1, ascending=False)
    return rank <= size


# --------------------------------------------------------------------------- signals

def momentum_12_1(close):
    return close.shift(21) / close.shift(252) - 1.0


def momentum_score(close):
    return 0.5 + 0.5 * np.tanh(3.0 * momentum_12_1(close))


def technical_score(close):
    """Réplique vectorisée de SignalFusionEngine._get_technical_signal."""
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).rolling(14, min_periods=14).mean()
    rsi = 100 - 100 / (1 + gain / loss)
    rsi_sig = pd.DataFrame(0.5, index=close.index, columns=close.columns)
    rsi_sig = rsi_sig.mask(rsi < 30, 0.7).mask(rsi > 70, 0.3)

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    hist = macd - macd.ewm(span=9, adjust=False).mean()
    macd_sig = 0.5 + (hist / close * 50).clip(-0.5, 0.5)

    sma = close.rolling(20, min_periods=20).mean()
    sd = close.rolling(20, min_periods=20).std()
    upper, lower = sma + 2 * sd, sma - 2 * sd
    bb_sig = ((close - lower) / (upper - lower)).clip(0, 1)

    score = 0.4 * rsi_sig + 0.3 * macd_sig + 0.3 * bb_sig
    return score.where(sma.notna() & close.notna())


def fused_score(mom_s, tech_s, w_mom=0.5, w_tech=0.3, c_mom=0.7, c_tech=0.75):
    """Fusion du daemon : poids × confiance, renormalisés sur les sources présentes."""
    a, b = w_mom * c_mom, w_tech * c_tech
    num = mom_s.fillna(0) * a * mom_s.notna() + tech_s.fillna(0) * b * tech_s.notna()
    den = a * mom_s.notna() + b * tech_s.notna()
    return (num / den).where(den > 0)


# --------------------------------------------------------------------------- engines

def ic_series(scores, rets, universe):
    """IC de Spearman quotidien : score(t) vs rendement(t+1), dans l'univers."""
    fwd = rets.shift(-1)
    s = scores.where(universe)
    both = s.notna() & fwd.notna()
    rs = s.where(both).rank(axis=1)
    rf = fwd.where(both).rank(axis=1)
    rs_c = rs.sub(rs.mean(axis=1), axis=0)
    rf_c = rf.sub(rf.mean(axis=1), axis=0)
    num = (rs_c * rf_c).sum(axis=1)
    den = np.sqrt((rs_c ** 2).sum(axis=1) * (rf_c ** 2).sum(axis=1))
    ic = num / den
    return ic.where(rs.notna().sum(axis=1) >= 50).loc[EVAL_START:]


def run_portfolio(weights_fn, rets, dates, rebalance_every, cost_bps, daily_hook=None):
    """Backtest long-only générique.

    weights_fn(t) -> pd.Series de poids cibles (somme <= 1) à la clôture t.
    daily_hook(t, w, state) -> nouveaux poids (ex. stop-loss), appelé chaque jour.
    Les poids dérivent avec les rendements entre deux rééquilibrages.
    """
    cost = cost_bps / 1e4
    w = pd.Series(dtype=float)
    state = {}
    out = []
    for i, t in enumerate(dates[:-1]):
        turnover = 0.0
        if i % rebalance_every == 0:
            target = weights_fn(t)
            idx = w.index.union(target.index)
            turnover = float((target.reindex(idx, fill_value=0) - w.reindex(idx, fill_value=0)).abs().sum())
            # Le P&L Alpaca court depuis l'achat initial : une position conservée
            # garde sa date d'entrée, seules les nouvelles lignes en ont une neuve.
            prev_entry = state.get("entry", {})
            held = set(w.index)
            state["entry"] = {s: (prev_entry.get(s, t) if s in held else t) for s in target.index}
            w = target
        elif daily_hook is not None:
            new_w = daily_hook(t, w, state)
            idx = w.index.union(new_w.index)
            turnover = float((new_w.reindex(idx, fill_value=0) - w.reindex(idx, fill_value=0)).abs().sum())
            w = new_w
        t1 = dates[i + 1]
        r = rets.loc[t1].reindex(w.index).fillna(0.0)  # action disparue -> sortie au dernier prix
        gross = float((w * r).sum())
        out.append((t1, gross - turnover * cost, turnover))
        # dérive des poids ; le cash (1 - somme) reste à rendement nul
        grown = w * (1 + r)
        total = 1.0 + gross
        w = grown / total if total > 0 else grown
        w = w[w > 1e-9]
    df = pd.DataFrame(out, columns=["date", "ret", "turnover"]).set_index("date")
    return df


def top_quantile_weights(scores, universe, q=0.2):
    def fn(t):
        s = scores.loc[t].where(universe.loc[t]).dropna()
        if len(s) < 50:
            return pd.Series(dtype=float)
        k = max(1, int(len(s) * q))
        top = s.nlargest(k).index
        return pd.Series(1.0 / k, index=top)
    return fn


def top_n_weights(scores, universe, n, method, close=None):
    from financial_analyzer.portfolio.signal_allocation import allocate, score_to_signal

    def fn(t):
        s = scores.loc[t].where(universe.loc[t]).dropna()
        if len(s) < n:
            return pd.Series(dtype=float)
        top = s.nlargest(n)
        if method == "equal":
            return pd.Series(1.0 / n, index=top.index)
        signals = {sym: score_to_signal(v) for sym, v in top.items()}
        hist = close.loc[:t, list(top.index)].iloc[-253:]
        w = allocate(signals, prices=hist, method=method)
        return pd.Series(w, dtype=float)
    return fn


def benchmark_returns(rets, universe, dates):
    u = universe.shift(1).reindex(dates).fillna(False).astype(bool)
    return rets.reindex(dates).where(u).mean(axis=1).fillna(0.0)


# --------------------------------------------------------------------------- stop rules

def make_stop_hook(close):
    """Règles de financial_analyzer.daily.position_review (positions longues)."""
    sma20 = close.rolling(20, min_periods=20).mean()
    sma50 = close.rolling(50, min_periods=20).mean()

    def hook(t, w, state):
        keep = {}
        for sym, wt in w.items():
            entry_t = state["entry"].get(sym)
            p0 = close.at[entry_t, sym] if entry_t is not None else np.nan
            p = close.at[t, sym]
            if not (np.isfinite(p0) and np.isfinite(p) and p0 > 0):
                keep[sym] = wt
                continue
            plpc = p / p0 - 1
            s20, s50 = sma20.at[t, sym], sma50.at[t, sym]
            sell = (plpc < -0.08) or (plpc < -0.05 and p < s20) or (plpc < -0.03 and p < s50)
            if not sell:
                keep[sym] = wt
        return pd.Series(keep, dtype=float)
    return hook


# --------------------------------------------------------------------------- H2 / H4

def _run_h2_h4(report, sel, universe, rets, dates, bench, close, args):
    # ---- H2 : Black-Litterman vs équipondération (top N, mensuel)
    print("H2 : Black-Litterman…", flush=True)
    h2 = {}
    h2_series = {}
    for method in ("equal", "black_litterman"):
        res = run_portfolio(top_n_weights(sel, universe, args.n_positions, method, close),
                            rets, dates, 21, args.cost_bps)
        h2_series[method] = res["ret"]
        h2[method] = {**by_period(res["ret"], bench), "avg_turnover": float(res["turnover"].mean())}
        print(f"  {method}: Sharpe {h2[method]['full']['sharpe']:.2f}", flush=True)
    d = (h2_series["black_litterman"] - h2_series["equal"]).dropna()
    h2["paired"] = {"diff_ann": float(d.mean() * ANN), "paired_t": nw_tstat(d)}
    report["H2_black_litterman"] = h2

    # ---- H4 : règles stop-loss / SMA
    print("H4 : stops…", flush=True)
    h4 = {}
    base = run_portfolio(top_n_weights(sel, universe, args.n_positions, "equal"),
                         rets, dates, 21, args.cost_bps)
    stop = run_portfolio(top_n_weights(sel, universe, args.n_positions, "equal"),
                         rets, dates, 21, args.cost_bps, daily_hook=make_stop_hook(close))
    h4["no_rules"] = {**by_period(base["ret"], bench), "avg_turnover": float(base["turnover"].mean())}
    h4["with_rules"] = {**by_period(stop["ret"], bench), "avg_turnover": float(stop["turnover"].mean())}
    d = (stop["ret"] - base["ret"]).dropna()
    h4["paired"] = {"diff_ann": float(d.mean() * ANN), "paired_t": nw_tstat(d)}
    print(f"  sans règles Sharpe {h4['no_rules']['full']['sharpe']:.2f} DD {h4['no_rules']['full']['max_dd']:.1%} | "
          f"avec règles Sharpe {h4['with_rules']['full']['sharpe']:.2f} DD {h4['with_rules']['full']['max_dd']:.1%}", flush=True)
    report["H4_stop_rules"] = h4



# --------------------------------------------------------------------------- H5

H5_SIZES = (15, 30, 60, 100, 150)
H5_TOL_FULL = 0.05
H5_TOL_PERIOD = 0.10


def h5_decide(sharpes_full: dict, sharpes_by_period: dict) -> dict:
    """Règle de décision pré-enregistrée de H5 (voir docstring du module)."""
    best_n = max(sharpes_full, key=sharpes_full.get)
    best = sharpes_full[best_n]
    chosen = max(n for n, s in sharpes_full.items() if s >= best - H5_TOL_FULL)
    stable = all(
        per[chosen] >= max(per.values()) - H5_TOL_PERIOD
        for per in sharpes_by_period.values()
    )
    return {"best_n": best_n, "chosen_n": chosen, "stable_across_periods": stable,
            "accepted": stable}


def _run_h5(report, mom_s, universe, rets, dates, bench, args):
    print("H5 : nombre de positions…", flush=True)
    h5, series = {}, {}
    for n in H5_SIZES:
        for cbps in (args.cost_bps, 25.0):
            res = run_portfolio(top_n_weights(mom_s, universe, n, "equal"), rets, dates, 5, cbps)
            key = f"n={n}|cost={cbps:g}"
            series[key] = res["ret"]
            h5[key] = {**by_period(res["ret"], bench), "avg_turnover": float(res["turnover"].mean())}
            f = h5[key]["full"]
            print(f"  {key}: ret {f['ann_return']:.1%} vol {f['ann_vol']:.1%} Sharpe {f['sharpe']:.2f} "
                  f"DD {f['max_dd']:.1%} excès {f['excess_ann']:+.1%} t={f['excess_t']:+.2f}", flush=True)
    base = f"{args.cost_bps:g}"
    full = {n: h5[f"n={n}|cost={base}"]["full"]["sharpe"] for n in H5_SIZES}
    periods = {f"{a[:7]}..{b[:7]}": {n: h5[f"n={n}|cost={base}"][f"{a[:7]}..{b[:7]}"]["sharpe"]
                                     for n in H5_SIZES} for a, b in SPLITS}
    decision = h5_decide(full, periods)
    ref = series[f"n=30|cost={base}"]
    paired = {}
    for n in H5_SIZES:
        if n == 30:
            continue
        d = (series[f"n={n}|cost={base}"] - ref).dropna()
        paired[f"n={n}_minus_n=30"] = {"diff_ann": float(d.mean() * ANN), "paired_t": nw_tstat(d)}
    h5["paired_vs_30"] = paired
    h5["decision"] = decision
    print(f"  décision : {decision}", flush=True)
    report["H5_position_count"] = h5


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--universe", type=int, default=500)
    ap.add_argument("--cost-bps", type=float, default=10.0)
    ap.add_argument("--n-positions", type=int, default=30)
    ap.add_argument("--signal", choices=["fused", "momentum"], default="fused",
                    help="Signal de sélection pour H2/H4")
    ap.add_argument("--only-h2h4", action="store_true", help="Ne lancer que H2 et H4")
    ap.add_argument("--only-h5", action="store_true", help="Ne lancer que H5")
    args = ap.parse_args()

    close, volume, rets = load_panel(Path(args.panel))
    universe = pit_universe(close, volume, size=args.universe)
    dates = close.loc[EVAL_START:].index
    bench = benchmark_returns(rets, universe, dates)
    print(f"Panel {close.shape}, univers moyen {universe.loc[EVAL_START:].sum(axis=1).mean():.0f}", flush=True)

    mom_s = momentum_score(close)
    tech_s = technical_score(close)
    fused = fused_score(mom_s, tech_s)
    report = {"meta": {
        "panel_shape": list(close.shape), "eval_start": EVAL_START, "universe": args.universe,
        "cost_bps": args.cost_bps, "n_positions": args.n_positions, "nw_lags": NW_LAGS,
    }}

    if args.only_h5:
        _run_h5(report, mom_s, universe, rets, dates, bench, args)
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False, default=float))
        print(f"Rapport -> {args.out}", flush=True)
        return

    sel = fused if args.signal == "fused" else mom_s
    report["meta"]["h2h4_signal"] = args.signal
    if args.only_h2h4:
        _run_h2_h4(report, sel, universe, rets, dates, bench, close, args)
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False, default=float))
        print(f"Rapport -> {args.out}", flush=True)
        return

    # ---- H1 : IC des signaux
    print("H1 : IC…", flush=True)
    ics = {}
    for name, sc in (("momentum_12_1", mom_s), ("technical", tech_s), ("fused", fused)):
        ic = ic_series(sc, rets, universe)
        t = nw_tstat(ic)
        ics[name] = {"ic_mean": float(ic.mean()), "ic_nw_t": t, "verdict": verdict(t),
                     "ic_naive_t": float(ic.mean() / ic.std() * np.sqrt(ic.count())),
                     "by_period": {f"{a[:7]}..{b[:7]}": {"ic_mean": float(ic.loc[a:b].mean()),
                                                         "ic_nw_t": nw_tstat(ic.loc[a:b])}
                                   for a, b in SPLITS}}
        print(f"  {name}: IC={ic.mean():+.4f} t_NW={t:+.2f} ({verdict(t)})", flush=True)
    report["H1_ic"] = ics

    # ---- H1b + H3 : portefeuilles long-only top quintile, plusieurs fréquences
    print("H1b/H3 : portefeuilles…", flush=True)
    port = {}
    series = {}
    for name, sc in (("momentum_12_1", mom_s), ("technical", tech_s), ("fused", fused)):
        for k in (1, 5, 10, 21):
            for cbps in (args.cost_bps, 25.0):
                res = run_portfolio(top_quantile_weights(sc, universe), rets, dates, k, cbps)
                key = f"{name}|k={k}|cost={cbps:g}"
                series[key] = res["ret"]
                port[key] = {**by_period(res["ret"], bench), "avg_turnover": float(res["turnover"].mean())}
                print(f"  {key}: excès {port[key]['full']['excess_ann']:+.2%} "
                      f"IR={port[key]['full']['info_ratio']:+.2f} t={port[key]['full']['excess_t']:+.2f}", flush=True)
    report["portfolios_quintile"] = port
    report["benchmark"] = by_period(bench)

    inc = {}
    for k in (1, 5, 10, 21):
        a = series[f"fused|k={k}|cost={args.cost_bps:g}"]
        b = series[f"momentum_12_1|k={k}|cost={args.cost_bps:g}"]
        d = (a - b).dropna()
        inc[f"k={k}"] = {"diff_ann": float(d.mean() * ANN), "paired_t": nw_tstat(d)}
    report["H1_incremental_fused_minus_momentum"] = inc

    _run_h2_h4(report, sel, universe, rets, dates, bench, close, args)

    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False, default=float))
    print(f"Rapport -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
