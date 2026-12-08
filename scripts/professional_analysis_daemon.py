#!/usr/bin/env python3
"""
PROFESSIONAL ANALYSIS - DAEMON MODE
====================================

Lance professional_analysis.py en mode daemon avec planification quotidienne.
Support multi-régions global.

Usage:
    # Lancement mode daemon (quotidien à 09:35)
    python scripts/professional_analysis_daemon.py \\
        --limit 10000 \\
        --regions "United States,United Kingdom,Germany,Japan,Canada" \\
        --schedule-time "09:35"
    
    # Exécution unique
    python scripts/professional_analysis_daemon.py --once --limit 5000

Author: FinBot Professional Edition
Date: 2025-01-20
"""

import os
import sys
import argparse
import logging
import time
import signal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger("finbot.daemon")

# Setup path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Charger .env
env_file = Path('/workspaces/finbot/.env')
if env_file.exists():
    with open(env_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                value = value.split('#')[0].strip()
                if key and value:
                    os.environ[key] = value

# Signal handler
should_stop = False
def signal_handler(sig, frame):
    global should_stop
    print("\n⚠️  Signal reçu, arrêt en cours...")
    should_stop = True

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


def parse_regions(regions_arg: str) -> List[str] | None:
    """Parse l'argument --regions."""
    if regions_arg == 'global':
        return None  # Toutes régions
    elif regions_arg == 'us':
        return ['United States']
    elif regions_arg == 'eu':
        return ['United Kingdom', 'Germany', 'France', 'Switzerland', 'Netherlands', 'Sweden', 'Spain', 'Italy']
    elif regions_arg == 'asia':
        return ['Japan', 'China', 'South Korea', 'Singapore', 'Hong Kong', 'India']
    elif regions_arg == 'americas':
        return ['United States', 'Canada', 'Brazil', 'Mexico']
    else:
        # CSV custom
        return [r.strip() for r in regions_arg.split(',')]


def run_professional_analysis(
    limit: int,
    regions: List[str] | None,
    top: int = 100,
    days: int = 365,
    risk_level: str = 'medium-high',
    sectors: str = 'all',
    weighting: str = 'ic-weighted',
    output: str = None,
    allocation: str = 'optimal',
    universe: str = 'validated',
    dry_run: bool = False,
) -> bool:
    """
    Exécute professional_analysis.py + pré-analyse (drift + options) + optimisation portefeuille.
    
    Returns:
        True si succès, False sinon
    """
    from financial_analyzer.trading.alpaca_adapter import AlpacaAdapter
    from financial_analyzer.analysis.master_orchestrator import MasterOrchestrator
    from financial_analyzer.preanalysis.daily_preanalysis import run_daily_preanalysis
    from financial_analyzer.integration.signal_fusion_engine import SignalFusionEngine
    from financial_analyzer.learning.portfolio_learner import PortfolioLearner
    from financial_analyzer.daily import (
        review_positions, count_decisions, merge_fused_score,
        target_position_count, rank_candidates, buy_budget, max_position_value,
        liquid_symbols, select_target,
        plan_buy_orders, submit_planned_orders, close_order_for_position,
        fit_orders_to_budget, optimal_target_weights,
    )
    from financial_analyzer.daily.universe import us_equity_universe
    from financial_analyzer.daily.allocation import DEFAULT_CASH_RESERVE
    from financial_analyzer.portfolio.signal_allocation import allocate, score_to_signal
    from financedatabase import Equities
    import pandas as pd
    import numpy as np
    
    # Import tous les modules secondaires avec gestion d'erreurs détaillée
    modules_status = {'core': True}
    modules_errors = {}
    
    try:
        from financial_analyzer.integration.performance_attribution import PerformanceAttributor  # noqa: F401 (contrôle de disponibilité)
        modules_status['perf_attr'] = True
    except Exception as e:
        modules_status['perf_attr'] = False
        modules_errors['perf_attr'] = str(e)
    
    try:
        from financial_analyzer.portfolio.rebalancer import PortfolioRebalancer
        modules_status['rebalancer'] = True
    except Exception as e:
        modules_status['rebalancer'] = False
        modules_errors['rebalancer'] = str(e)
    
    try:
        from financial_analyzer.analytics.performance_analyzer import PerformanceAnalyzer
        modules_status['analytics'] = True
    except Exception as e:
        modules_status['analytics'] = False
        modules_errors['analytics'] = str(e)
    
    try:
        from financial_analyzer.reports.generate_tearsheet import generate_tearsheet
        modules_status['reports'] = True
    except Exception as e:
        modules_status['reports'] = False
        modules_errors['reports'] = str(e)
    
    try:
        from financial_analyzer.universe.universe_selector_enhanced import EnhancedUniverseSelector
        modules_status['universe'] = True
    except Exception as e:
        modules_status['universe'] = False
        modules_errors['universe'] = str(e)
    
    try:
        from financial_analyzer.trading.risk_guard import RiskGuard
        from financial_analyzer.trading.account_monitor import AccountMonitor
        modules_status['risk'] = True
    except Exception as e:
        modules_status['risk'] = False
        modules_errors['risk'] = str(e)
    
    try:
        from financial_analyzer.daily.report import (
            backtest_strategy, summary_stats, selection_allocation_attribution,
            position_contributions, risk_contributions, rebalance_plan_summary,
            account_equity_series, large_daily_moves, in_sample_stats, TRADING_DAYS, COST_BPS,
        )
        modules_status['backtest'] = True
    except Exception as e:
        modules_status['backtest'] = False
        modules_errors['backtest'] = str(e)
    
    # Import compute_professional_score from professional_analysis
    sys.path.insert(0, str(Path(__file__).parent))
    from professional_analysis import (
        compute_professional_score,
        build_prices_frame,
        shuffle_universe,
        RISK_PROFILES
    )
    
    # Sanitize env vars
    for key in ('APCA_API_BASE_URL', 'APCA_API_KEY_ID', 'APCA_API_SECRET_KEY'):
        if os.getenv(key):
            os.environ[key] = os.getenv(key).strip().strip('"').strip("'")
    
    risk_profile = RISK_PROFILES[risk_level]
    
    # Variables globales pour tracking
    portfolio_decisions = {}
    drift_flag = False
    
    # Banner
    region_txt = ', '.join(regions) if regions else 'GLOBAL (toutes régions)'
    print(f"""
╔══════════════════════════════════════════════════════════════════════════════╗
║           PROFESSIONAL ANALYSIS - EXÉCUTION DAEMON {datetime.now().strftime('%Y-%m-%d %H:%M')}      ║
╚══════════════════════════════════════════════════════════════════════════════╝

Configuration :
  🌍 Régions      : {region_txt}
  📊 Limite       : {limit:,} symboles
  🎯 Top positions: {top}
  📅 Période      : {days} jours
  ⚖️  Risque       : {risk_level}
  🏭 Secteurs     : {sectors}
  📐 Pondération  : {weighting}
  ⚖️  Allocation   : {allocation}
  🌍 Univers      : {universe}
  🧪 Dry-run      : {'OUI (aucun ordre soumis)' if dry_run else 'non'}
  💾 Output       : {output or 'professional_analysis_daemon.csv'}
    """)
    
    try:
        # Module inventory audit (evidence of full coverage)
        print("\n🧪 Audit modules principaux...")
        try:
            from financial_analyzer.integration.module_inventory_audit import audit_modules, format_audit
            audit_results = audit_modules()
            print(format_audit(audit_results))
        except Exception as e:
            print(f"  ⚠️ Audit modules échoué: {e}")
        
        # 0. ANALYSE DU PORTFOLIO ACTUEL (AVANT analyse 12K)
        print(f"\n💼 ANALYSE DU PORTFOLIO ACTUEL...")
        adapter = AlpacaAdapter.from_env(mode='paper')
        adapter.connect()
        
        current_positions = adapter.get_positions()
        account = adapter.get_account()
        portfolio_equity = float(account.get('equity', 0))
        
        print(f"  💰 Equity totale: ${portfolio_equity:,.2f}")
        print(f"  📊 Positions actuelles: {len(current_positions)}")
        
        # Les décisions (rotation) sont prises à l'étape 10, une fois les scores
        # connus : voir financial_analyzer.daily.position_review.
        portfolio_decisions = {}
        for pos in current_positions:
            print(f"    • {pos['symbol']}: {float(pos['qty']):.2f} shares, "
                  f"${float(pos['market_value']):,.2f} ({float(pos.get('unrealized_plpc', 0)):+.2%})")
        if not current_positions:
            print(f"  ℹ️  Portfolio vide - démarrage nouvelle allocation")
        
        adapter.disconnect()
        
        held_syms = [p['symbol'] for p in current_positions]
        if universe == 'validated':
            # Univers de la validation : actions US des grandes places (hors ETF,
            # fonds), puis top 500 liquidité après récupération des cours.
            print(f"\n🌍 Univers validé (actions US Alpaca, hors ETF/fonds)...")
            adapter = AlpacaAdapter.from_env(mode='paper')
            adapter.connect()
            tickers = us_equity_universe(adapter.api)
            print(f"✅ {len(tickers):,} actions éligibles avant filtre de liquidité")
        else:
            # 1. Sélection univers global (12K tickers)
            print(f"\n🌍 Sélection univers...")
            eq = Equities()
            all_symbols = []
        
            # Première passe : collecter TOUS les symboles disponibles
            if regions:
                for region in regions:
                    print(f"  • Scan {region}...")
                    if sectors == 'all':
                        df = eq.search(country=region)
                    else:
                        df = eq.search(country=region, sector=sectors.title())

                    if df is not None and not df.empty:
                        for sym in df.index:
                            if isinstance(sym, str) and '.' not in sym and sym.count('-') <= 1 and len(sym) <= 6:
                                all_symbols.append(sym)
            else:
                # Global
                print("  • Scan toutes régions...")
                if sectors == 'all':
                    df = eq.search()
                else:
                    df = eq.search(sector=sectors.title())
            
                if df is not None and not df.empty:
                    for idx, sym in enumerate(df.index):
                        if isinstance(sym, str) and '.' not in sym and sym.count('-') <= 1 and len(sym) <= 6:
                            all_symbols.append(sym)
                            if (idx + 1) % 10000 == 0:
                                print(f"    ↳ Progress scan: {idx+1} lignes scannées, {len(all_symbols)} symboles valides")
        
            if not all_symbols:
                print("❌ Aucun symbole trouvé")
                return False
        
            print(f"✅ {len(all_symbols):,} symboles disponibles au total")
        
            # Randomiser AVANT de sélectionner (élimine le biais alphabétique)
            print(f"🎲 Randomisation (seed basée sur date du jour)...")
            all_symbols = shuffle_universe(all_symbols, seed=None)
        
            # Prendre les N premiers après randomisation
            symbols = all_symbols[:limit]
            print(f"✅ {len(symbols):,} symboles sélectionnés aléatoirement")
        
            # 2. Filtre Alpaca tradable (robuste, batch + timeout)
            print(f"\n🔍 Filtrage symboles tradables sur Alpaca...")
            adapter = AlpacaAdapter.from_env(mode='paper')
            adapter.connect()

            from concurrent.futures import ThreadPoolExecutor, as_completed
            import threading

            candidate_syms = symbols[:min(len(symbols), limit)]
            tradable = []
            checked = 0
            lock = threading.Lock()

            def check_asset(sym: str):
                try:
                    asset = adapter.api.get_asset(sym)
                    return sym if getattr(asset, 'tradable', False) and getattr(asset, 'status', '') == 'active' else None
                except Exception:
                    return None

            # Bounded concurrency to avoid rate limits; per-call timeout
            max_workers = 8
            progress_every = 500
            futures = []
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                for sym in candidate_syms:
                    futures.append(executor.submit(check_asset, sym))
                for i, fut in enumerate(as_completed(futures)):
                    try:
                        res = fut.result(timeout=5)
                        with lock:
                            checked += 1
                            if res:
                                tradable.append(res)
                            if checked % progress_every == 0:
                                print(f"  ↳ Filtrage Alpaca: {checked} examinés, {len(tradable)} tradables")
                    except Exception:
                        with lock:
                            checked += 1
                            if checked % progress_every == 0:
                                print(f"  ↳ Filtrage Alpaca: {checked} examinés, {len(tradable)} tradables")

            print(f"✅ {len(tradable)} symboles tradables")
            tickers = tradable[:limit]
        
        # Les titres détenus sont toujours chargés : sans cours, la rotation ne
        # pourrait pas les vendre (position_review les conserverait).
        tickers = list(dict.fromkeys(list(tickers) + held_syms))

        # 3. Récupération prix
        print(f"\n📥 Récupération historique {days} jours...")
        end = datetime.now()
        start = end - timedelta(days=days)
        
        bars_dict = {}
        failed = []
        chunk_size = 50
        
        for i in range(0, len(tickers), chunk_size):
            batch = tickers[i:i + chunk_size]
            try:
                batch_bars = adapter.get_bars_multi(batch, start, end, timeframe='1Day', chunk_size=len(batch))
                bars_dict.update(batch_bars)
                print(f"  Progress: {len(bars_dict)}/{len(tickers)} ({len(failed)} failed)")
            except Exception as e:
                print(f"  Batch {i}-{i+len(batch)} failed: {e}")
                for sym in batch:
                    try:
                        sym_bars = adapter.get_bars(sym, start, end, timeframe='1Day')
                        if not sym_bars.empty:
                            bars_dict[sym] = sym_bars
                    except:
                        failed.append(sym)
        
        print(f"✅ {len(bars_dict)} symboles avec données prix")
        priced_symbols = {sym for sym, df in bars_dict.items() if df is not None and not df.empty}
        if universe == 'validated':
            # Top 500 liquidité dès maintenant : le scoring ne porte que sur
            # l'univers de validation (et va beaucoup plus vite).
            _liquid = set(liquid_symbols(bars_dict))
            bars_dict = {sym: df for sym, df in bars_dict.items() if sym in _liquid}
            print(f"✅ Univers validé : {len(bars_dict)} titres les plus liquides (prix >= 5 $)")
        
        # 4. Build prices DataFrame
        prices = build_prices_frame(bars_dict)
        if prices.empty:
            print("❌ Aucun prix récupéré")
            adapter.disconnect()
            return False
        
        print(f"✅ DataFrame prix: {prices.shape[0]} jours × {prices.shape[1]} symboles")
        
        # 5. PRÉ-ANALYSE COMPLÈTE (TOUS MODULES ACTIVÉS)
        print(f"\n🔎 PRÉ-ANALYSE COMPLÈTE (TOUS MODULES)...")
        print(f"  Modules disponibles: {[k for k,v in modules_status.items() if v]}")
        drift_flag = False
        
        # 5.1 Portfolio Learning
        try:
            print(f"  📚 Portfolio Learning...")
            learner = PortfolioLearner(mode='paper', lookback_days=90)
            learning_result = learner.analyze_morning_pre_analysis()
            print(f"     ✅ Insights: {len(learning_result.insights)}, Warnings: {len(learning_result.warning_messages)}")
        except Exception as e:
            print(f"     ⚠️ Portfolio Learning échoué: {e}")
        
        # 5.2 Universe Selection - OBLIGATOIRE
        try:
            if not modules_status['universe']:
                raise Exception(f"Module universe OBLIGATOIRE manquant: {modules_errors.get('universe')}")
            
            print(f"  🌍 Universe Selection...")
            selector = EnhancedUniverseSelector()
            universe_result = selector.select(
                limit=len(prices.columns),
                regions=['us']
            )
            print(f"     ✅ Universe sélectionné: {len(universe_result)} symbols")
            
            if len(universe_result) == 0:
                raise Exception("Universe selection a retourné 0 symboles - ÉCHEC CRITIQUE")
        except Exception as e:
            print(f"     ❌ Universe selection ÉCHEC CRITIQUE: {e}")
            raise  # FORCER l'arrêt
        
        # 5.3 Daily Preanalysis (Drift + Options) - EXÉCUTION FORCÉE
        try:
            print(f"  🔬 Daily Preanalysis (Drift + Options)...")
            from financial_analyzer.preanalysis.daily_preanalysis import run_daily_preanalysis
            
            # EXÉCUTER RÉELLEMENT avec subset de symboles
            preanalysis_syms = prices.columns.tolist()[:min(50, len(prices.columns))]
            preanalysis_result = run_daily_preanalysis(
                symbols=preanalysis_syms,
                start_date=(datetime.now() - timedelta(days=90)).strftime('%Y-%m-%d'),
                end_date=datetime.now().strftime('%Y-%m-%d'),
                check_drift=True,
                analyze_options=False,  # Options peut échouer
                risk_free_rate=0.05
            )
            
            # Extraire drift flag
            drift_check = preanalysis_result.get('drift_check') or {}
            if drift_check.get('checked', bool(drift_check)):
                drift_flag = bool(drift_check.get('drift_detected', False))
                print(f"     ✅ Drift détecté: {drift_flag}")
            else:
                print(f"     ⚠️ Drift NON vérifié: {drift_check.get('reason', 'drift check désactivé')}")
            
            if 'recommendations' in preanalysis_result:
                print(f"     ✅ Recommandations: {len(preanalysis_result['recommendations'])}")
            
            print(f"     ✅ Daily preanalysis EXECUTÉE avec {len(preanalysis_syms)} symboles")
        except Exception as e:
            print(f"     ⚠️ Daily preanalysis échouée: {e}")
            import traceback
            traceback.print_exc()
        
        # 5.4 Risk Analysis - OBLIGATOIRE
        try:
            if not modules_status['risk']:
                raise Exception(f"Module risk OBLIGATOIRE manquant: {modules_errors.get('risk')}")
            
            print(f"  ⚠️  Risk Analysis...")
            adapter_risk = AlpacaAdapter.from_env(mode='paper')
            adapter_risk.connect()
            monitor = AccountMonitor(adapter_risk, initial_capital=100000)
            monitor.update()
            risk_guard = RiskGuard(
                account_monitor=monitor,
                max_position_size=5000,
                max_position_pct=0.20,
                max_total_positions=200,
            )
            risk_summary = risk_guard.get_risk_summary()
            risk_score = risk_guard.get_risk_score()
            print(f"     ✅ Risk score: {risk_score:.1f}")
            
            # Valider que le risk score est dans les limites acceptables
            if risk_score > 80:
                print(f"     ⚠️  ATTENTION: Risk score élevé ({risk_score:.1f}) - Portefeuille très risqué")
            
            adapter_risk.disconnect()
        except Exception as e:
            print(f"     ❌ Risk analysis ÉCHEC CRITIQUE: {e}")
            raise  # FORCER l'arrêt
        
        print(f"  ✅ Pré-analyse complète terminée")

        # 6. Calcul scores professionnels (300+ facteurs) + FUSION MULTI-SOURCES
        print(f"\n🧠 Calcul scores professionnels (~300+ facteurs par symbole)...")
        print(f"🔗 Fusion signaux multi-sources: Momentum 12-1 + Technical + Sentiment")
        
        # Initialize fusion engine
        # Historique de performance (placeholder) pour reweighting evidence-based
        # Dans une version future, charger depuis stockage persistant.
        performance_history = None
        fusion_engine = SignalFusionEngine(
            # Sources réelles uniquement (les placeholders fundamental/ml_lstm/
            # ml_factor/rl s'abstiennent) ; momentum 12-1 = facteur validé OOS.
            source_weights=dict(SignalFusionEngine.DEFAULT_WEIGHTS),
            min_sources=2,
            fallback_mode=True,
            weighting_history=performance_history,
            auto_reweight=True,
        )
        
        # Générer signaux fusionnés (en batch pour performance)
        print(f"  Génération signaux fusionnés (batch)...")
        fused_signals_df = fusion_engine.generate_signals_batch(
            symbols=prices.columns.tolist(),
            price_data_dict=bars_dict,
            progress_callback=lambda idx, total: print(f"    Progress fusion: {idx}/{total}") if idx % 100 == 0 else None
        )
        
        # Collecter stats fusion engine
        fusion_stats = fusion_engine.get_stats()
        print(f"  ✅ Sources actives: {', '.join(fusion_stats['active_sources'])}")
        print(f"  ✅ Signaux fusionnés: {len(fused_signals_df)}")
        
        # Calcul scores professionnels originaux (backup/enrichment)
        signals = []
        
        for idx, symbol in enumerate(prices.columns):
            if idx % 50 == 0 and idx > 0:
                print(f"  Progress scores pro: {idx}/{len(prices.columns)}")
            
            signal_data = compute_professional_score(
                symbol=symbol,
                bars=bars_dict.get(symbol, pd.DataFrame()),
                weighting_method=weighting
            )
            
            # Merger avec signal fusionné si disponible (70 % fusionné / 30 % pro)
            if not fused_signals_df.empty and symbol in fused_signals_df['symbol'].values:
                fused_row = fused_signals_df[fused_signals_df['symbol'] == symbol].iloc[0]
                merge_fused_score(signal_data, fused_row, fusion_engine.source_weights)
            
            signals.append(signal_data)
        
        signals_df = pd.DataFrame(signals)
        print(f"✅ Scores calculés pour {len(signals_df)} symboles")
        print(f"   Facteurs moyens/symbole: {signals_df['num_factors_computed'].mean():.0f}")
        print(f"   Confiance moyenne: {signals_df['confidence'].mean():.2f}")
        if 'fused_score' in signals_df.columns:
            print(f"   Fused score moyen: {signals_df['fused_score'].mean():.3f}")
            print(f"   Fused confidence moyenne: {signals_df['fused_confidence'].mean():.3f}")
        
        # 7. Univers éligible = conditions de la validation (docs/research/VALIDATION_2026-12.md) :
        #    signal momentum 12-1 disponible ET parmi les 500 titres les plus liquides (prix >= 5 $).
        #    Un titre sans signal validé n'est jamais classé sur le score professionnel seul.
        liquid = set(liquid_symbols(bars_dict))
        has_signal = signals_df['fused_score'].notna() if 'fused_score' in signals_df.columns \
            else pd.Series(False, index=signals_df.index)
        eligible_df = signals_df[has_signal & signals_df['symbol'].isin(liquid)]
        print(f"\n✅ Univers éligible: {len(eligible_df)} titres "
              f"(signal momentum + top {len(liquid)} liquidité)")

        # Sélection top (reporting + candidats)
        top_syms = eligible_df.nlargest(top, 'composite_score')['symbol'].tolist()
        print(f"\n🎯 Top {len(top_syms)} sélectionnés")
        
        # (L'étape 8, rapport, s'exécute après les ordres : voir plus bas.)

        # 9. Export results
        output_file = output or f'professional_analysis_daemon_{datetime.now().strftime("%Y%m%d_%H%M")}.csv'
        signals_df.to_csv(output_file, index=False)
        print(f"💾 Résultats exportés: {output_file}")
        
        # 10. Application au compte Alpaca Paper Trading
        print(f"\n📤 APPLICATION AU COMPTE ALPACA PAPER TRADING...")
        
        adapter = AlpacaAdapter.from_env(mode='paper')
        adapter.connect()

        # Route TOUTE soumission d'ordres par le chokepoint unique audité
        # (mode-gate + RiskGuard + idempotence + audit), au lieu d'appeler
        # adapter.submit_order en direct. Les limites du RiskGuard sont calées
        # sur l'equity et sur le nombre de positions visé par ce daemon (jusqu'à
        # ~60) pour ne pas rejeter d'ordres légitimes, tout en gardant circuit
        # breaker / drawdown / perte quotidienne.
        from financial_analyzer.trading.account_monitor import AccountMonitor
        from financial_analyzer.trading.risk_guard import RiskGuard
        from financial_analyzer.trading.order_gateway import OrderGateway
        from financial_analyzer.trading.journal import TradingJournal
        from financial_analyzer.trading.run_manifest import build_run_manifest
        _monitor = AccountMonitor(adapter)
        _monitor.update()
        _equity_now = float(getattr(_monitor, 'portfolio_value', 0.0) or 0.0)
        _risk_guard = RiskGuard(
            account_monitor=_monitor,
            max_position_size=max(_equity_now, 50000.0),
            max_position_pct=0.35,
            max_total_positions=100,
            max_drawdown=-0.25,
            max_daily_loss=max(_equity_now * 0.10, 1000.0),
            max_leverage=1.5,
            enable_circuit_breaker=True,
        )
        # Persistent execution journal (order audit trail + account snapshots for
        # P&L / reconciliation). Every order routed through the gateway is recorded.
        _journal_kind = 'execution_journal_dryrun' if dry_run else 'execution_journal'
        _journal = TradingJournal(f"logs/{_journal_kind}_{datetime.now().strftime('%Y%m')}.jsonl")
        # Manifeste de reproductibilité : commit git + versions + mode de ce run.
        _journal.record_manifest(build_run_manifest(mode=adapter.mode))
        _journal.record_snapshot(
            equity=_equity_now,
            cash=float(getattr(_monitor, 'cash', 0.0) or 0.0),
            n_positions=len(getattr(_monitor, 'positions', []) or []),
            event='run_start',
            mode=adapter.mode,
        )
        gateway = OrderGateway(adapter, _risk_guard, journal=_journal)
        # Début des ordres de ce run : la réconciliation ne compare que ceux-là
        # (sinon tout l'historique du compte remonte en « inattendu »).
        _orders_since = datetime.now(timezone.utc) - timedelta(seconds=60)  # marge d'horloge

        # ÉTAPE 1: Nombre de positions visé et sélection cible
        # (financial_analyzer.daily.allocation)
        print(f"\n  📊 SÉLECTION CIBLE...")
        account = adapter.get_account()
        equity = float(account.get('equity', 0))
        cash = float(account.get('cash', 0))
        # Mode « optimal » (validé H6) : portefeuille au Sharpe ex-ante maximal,
        # le nombre de lignes s'adapte à chaque analyse. Repli : 15 lignes
        # équipondérées (H5) si l'optimisation n'a pas assez de données.
        opt_weights = pd.Series(dtype=float)
        if allocation == 'optimal':
            elig_syms = [s for s in eligible_df['symbol'].unique() if s in prices.columns]
            opt_weights = optimal_target_weights(prices[elig_syms])
            if opt_weights.empty:
                print("    ⚠️  Optimisation impossible : repli sur 15 lignes équipondérées")
        if not opt_weights.empty:
            target_syms = list(opt_weights.index)
            optimal_total_positions = len(target_syms)
        else:
            optimal_total_positions = target_position_count()  # 15, validé H5
            target_syms = select_target(eligible_df, optimal_total_positions)

        # ÉTAPE 2: Rotation (règle validée, H4) : on vend ce qui est sorti de la
        # cible et les shorts hérités ; on garde le reste. Plus de stop-loss/SMA.
        held_positions = adapter.get_positions()
        portfolio_decisions = review_positions(
            held_positions, target_syms, priced_symbols,
        )
        counts = count_decisions(portfolio_decisions)
        _rule = "portefeuille optimal H6" if not opt_weights.empty else "repli H5"
        print(f"    • Cible: {len(target_syms)} positions ({_rule})")
        print(f"    • Positions détenues: {len(held_positions)} — 🔴 SELL {counts['SELL']} / 🟡 HOLD {counts['HOLD']}")

        sell_positions = [sym for sym, dec in portfolio_decisions.items() if dec['decision'] == 'SELL']
        closing_submitted = set()
        if sell_positions:
            print(f"\n  🔴 EXÉCUTION ORDRES DE CLÔTURE ({len(sell_positions)} positions)...")
            for sym in sell_positions:
                try:
                    # Long -> SELL qty ; short -> BUY |qty| (couverture).
                    close_side, close_qty = close_order_for_position(adapter.api.get_position(sym).qty)
                    order = gateway.submit(
                        symbol=sym, qty=close_qty, side=close_side, order_type='market', dry_run=dry_run,
                    )
                    if order.get('status') not in ('rejected', 'error'):
                        closing_submitted.add(sym)
                    label = 'BUY (couverture short)' if close_side == 'buy' else 'SELL'
                    print(f"    ✅ {label} {sym}: {close_qty} shares (ordre {order.get('order_id', order.get('status', 'N/A'))})")
                    print(f"       Raison: {', '.join(portfolio_decisions[sym]['reasons'])}")
                except Exception as e:
                    print(f"    ❌ Clôture {sym} échouée: {e}")
        else:
            print(f"\n  ℹ️  Aucune position à clôturer")

        kept = counts['HOLD']
        new_positions_needed = max(0, optimal_total_positions - kept)
        best_candidates = rank_candidates(eligible_df, target_syms, portfolio_decisions, new_positions_needed)
        print(f"    • Equity totale: ${equity:,.2f} — cash: ${cash:,.2f}")
        print(f"    • Risk score: {risk_score:.1f}")
        print(f"    • Positions conservées: {kept}")
        print(f"    • 🎯 Positions à acheter: {len(best_candidates)}")

        # ÉTAPE 3: Poids, budget et ordres d'achat
        # Budget sans levier (cash, exposition brute) ; une ligne ne dépasse pas
        # equity / nombre de positions visé.
        # Exposition qui RESTERA après la rotation : les positions dont l'ordre de
        # clôture est parti ne comptent plus (sinon, ordres en attente avant
        # l'ouverture, le budget du run de transition tombait à ~6 k$ sur 97 k$).
        # Une clôture refusée continue de compter : pas de sur-investissement.
        positions_now = adapter.get_positions()
        gross_exposure = sum(abs(float(p.get('market_value', 0) or 0))
                             for p in positions_now if p['symbol'] not in closing_submitted)
        budget = buy_budget(cash=cash, equity=equity, gross_exposure=gross_exposure)
        position_cap = max_position_value(equity, optimal_total_positions)
        scores = eligible_df.drop_duplicates('symbol').set_index('symbol')['composite_score']
        candidate_signals = {sym: score_to_signal(scores[sym]) for sym in best_candidates}
        if allocation == 'equal':
            # Équipondération historique : tout candidat retenu reçoit un poids.
            candidate_signals = {sym: max(sig, 1e-6) for sym, sig in candidate_signals.items()}
        if not opt_weights.empty:
            # Poids cibles sur toute la cible (y compris les lignes conservées,
            # complétées si sous-pondérées) ; les achats sont ensuite ramenés
            # au cash disponible. Les lignes surpondérées ne sont pas allégées.
            weights = opt_weights.to_dict()
        else:
            weights = allocate(candidate_signals, prices=prices,
                               method='equal' if allocation == 'optimal' else allocation)
        print(f"    • Allocation: {allocation} — budget ${budget:,.2f} sur {len(weights)} positions")

        last_prices = {}
        for sym in weights:
            try:
                last_bars = adapter.get_bars(sym, datetime.now() - timedelta(days=5), datetime.now(), timeframe='1Day')
                if not last_bars.empty:
                    last_prices[sym] = float(last_bars['close'].iloc[-1])
            except Exception as e:
                print(f"  ⚠️ Prix indisponible pour {sym}: {e}")
        current_qty = {
            p['symbol']: float(p['qty']) for p in positions_now if p['symbol'] in weights
        }
        print(f"    • Exposition brute: ${gross_exposure:,.2f} — plafond par ligne: ${position_cap:,.2f}")
        if not opt_weights.empty:
            invest = equity * (1 - DEFAULT_CASH_RESERVE)
            planned = fit_orders_to_budget(
                plan_buy_orders(weights, invest, last_prices, current_qty), budget,
            )
        else:
            planned = plan_buy_orders(
                weights, budget, last_prices, current_qty, max_position_value=position_cap,
            )

        print(f"\n  🟢 SOUMISSION ORDRES BUY ({len(planned)} ordres){' [DRY-RUN]' if dry_run else ''}...")
        orders_submitted, orders_failed = submit_planned_orders(gateway, planned, dry_run=dry_run)

        print(f"\n✅ Ordres soumis: {orders_submitted}, Échecs: {orders_failed}")
        if drift_flag:
            print("⚠️  DRIFT MODEL SIGNALÉ PAR PRÉ-ANALYSE - RETRAIN RECOMMANDÉ")

        # Réconciliation post-exécution : ce qui a été journalisé vs ce qui existe
        # réellement chez le broker. Un écart (ordre perdu, ou ordre présent chez
        # le broker mais absent du journal = contournement du chokepoint) est
        # journalisé et alerté.
        try:
            from financial_analyzer.trading.reconciliation import reconcile_orders
            _broker_orders = adapter.get_orders(status='all', limit=500, after=_orders_since) or []
            _recon = reconcile_orders(_journal.orders(since=_orders_since), _broker_orders)
            _journal.record_reconciliation(_recon.to_dict())
            if _recon.ok:
                print(f"  ✅ {_recon.summary()}")
            else:
                print(f"  🚨 ALERTE — {_recon.summary()}")
                logger.error("Réconciliation en écart: %s", _recon.summary())
        except Exception as _re:
            logger.warning("Réconciliation impossible: %s", _re)

        # Snapshot de fin de run (suivi P&L / réconciliation ultérieure).
        try:
            _monitor.update()
            _journal.record_snapshot(
                equity=float(getattr(_monitor, 'portfolio_value', 0.0) or 0.0),
                cash=float(getattr(_monitor, 'cash', 0.0) or 0.0),
                n_positions=len(getattr(_monitor, 'positions', []) or []),
                event='run_end',
                orders_submitted=orders_submitted,
                orders_failed=orders_failed,
            )
        except Exception as _se:
            logger.warning("Snapshot de fin impossible: %s", _se)

        # 8. RAPPORT (obligatoire) — après les ordres, sur le portefeuille
        # réellement visé et le compte réel (financial_analyzer.daily.report).
        # Chaque module doit fonctionner : un échec est affiché avec sa trace et
        # fait échouer le run (code 1) ; les ordres validés sont déjà partis.
        report_failures = []
        print(f"\n📐 ÉTAPE 8 — RAPPORT (portefeuille visé + compte réel)...")
        report_weights = (opt_weights if not opt_weights.empty
                          else pd.Series(1.0 / len(target_syms), index=target_syms))
        report_prices = None
        strategy_bt = None
        account_eq = pd.Series(dtype=float)

        def _step8_failed(name, err):
            print(f"     ❌ {name} ÉCHEC : {err} (le run sera marqué en échec)")
            import traceback
            traceback.print_exc()
            report_failures.append(name)

        for _mod in ('perf_attr', 'rebalancer', 'analytics', 'reports', 'backtest'):
            if not modules_status.get(_mod):
                _step8_failed(f"Import {_mod}", modules_errors.get(_mod))

        # 8.0 Historique long (3,4 ans) de l'univers liquide, pour le backtest.
        try:
            print(f"  📥 Historique 1 250 jours de l'univers liquide ({len(bars_dict)} titres)...")
            _hist = {}
            _syms = list(bars_dict)
            for _i in range(0, len(_syms), 50):
                _hist.update(adapter.get_bars_multi(
                    _syms[_i:_i + 50], datetime.now() - timedelta(days=1250), datetime.now(),
                    timeframe='1Day', chunk_size=50))
            report_prices = pd.DataFrame({s: df['close'] for s, df in _hist.items()
                                          if df is not None and not df.empty})
            report_prices.index = pd.to_datetime(report_prices.index).tz_localize(None).normalize()
            report_prices = report_prices.sort_index()
            report_prices = report_prices.loc[:, report_prices.notna().mean() >= 0.9].ffill(limit=5)
            print(f"     ✅ {report_prices.shape[0]} séances × {report_prices.shape[1]} titres")
        except Exception as e:
            _step8_failed("Historique", e)

        # 8.1 Master Orchestrator, sur les titres de la cible.
        # Ses sources RL / ML / sentiment sont des valeurs fixes à 0,0
        # (« for demo ») : elles sont désactivées pour ne rien inventer. Sa
        # construction est un max-Sharpe sans contrainte ajusté sur 252 j : on
        # le compare aux poids du daemon sur la MÊME fenêtre. Sa validation de
        # risque applique SA politique (5 % de 100 k$ par ligne), pas celle de
        # l'OrderGateway du daemon : ses rejets sont affichés comme tels.
        try:
            print(f"  🎯 Master Orchestrator (titres de la cible)...")
            orchestrator = MasterOrchestrator(symbols=list(report_weights.index), mode='paper')
            orchestration_result = orchestrator.run_complete_analysis(
                start_date=(datetime.now() - timedelta(days=365)).strftime('%Y-%m-%d'),
                end_date=datetime.now().strftime('%Y-%m-%d'),
                skip_if_no_drift=False, use_rl_signals=False, use_ml_signals=False,
                use_sentiment=False, optimization_method='mean_variance',
                enable_options_hedge=True, dry_run=True,
            )
            pc = orchestration_result.portfolio_construction
            if pc is None:
                raise RuntimeError("aucune construction de portefeuille retournée")
            print(f"     ✅ Max-Sharpe sans contrainte, in-sample 252 j : Sharpe {pc.expected_sharpe:.2f}, "
                  f"{pc.expected_return:+.1%}/an, vol {pc.expected_volatility:.1%} "
                  f"({int((pc.target_weights > 0.005).sum())} lignes, max {pc.target_weights.max():.0%})")
            if report_prices is not None:
                _ours = in_sample_stats(report_weights, report_prices)
                print(f"     • Poids du daemon, même fenêtre : Sharpe {_ours['sharpe']:.2f}, "
                      f"{_ours['annual_return']:+.1%}/an, vol {_ours['annual_vol']:.1%} "
                      f"— un max-Sharpe ajusté sur le passé gagne toujours in-sample")
            ex = orchestration_result.execution
            if ex is not None:
                print(f"     • Sa validation de risque (sa politique : 5 % par ligne) : "
                      f"{len(ex.orders_submitted)} ordres acceptés, {len(ex.orders_rejected)} rejetés"
                      + (f", risk score {ex.risk_score:.1f}" if ex.risk_score is not None else ""))
                for _rej in ex.orders_rejected[:5]:
                    print(f"        – {_rej.get('symbol')}: {_rej.get('reason')}")
        except Exception as e:
            _step8_failed("Master Orchestrator", e)

        # 8.2 Backtest de la stratégie tradée (momentum -> portefeuille optimal, hebdo).
        try:
            if report_prices is None:
                raise RuntimeError("historique indisponible (voir 8.0)")
            print(f"  🔙 Backtest de la stratégie tradée (2 ans, hebdo, 10 pb)...")
            strategy_bt = backtest_strategy(report_prices)
            for _label, _r in (("Stratégie", strategy_bt.portfolio),
                               ("Mêmes titres, poids égaux", strategy_bt.selection_equal_weight),
                               ("Univers équipondéré", strategy_bt.benchmark)):
                _s = summary_stats(_r)
                print(f"     • {_label:<26}: {_s['annual_return']:+.1%}/an, vol {_s['annual_vol']:.1%}, "
                      f"Sharpe {_s['sharpe']:.2f}, DD max {_s['max_drawdown']:.1%}")
            print(f"     • Lignes : {strategy_bt.n_positions.min()}–{strategy_bt.n_positions.max()} "
                  f"(moy. {strategy_bt.n_positions.mean():.0f}), rotation moyenne "
                  f"{strategy_bt.turnover.mean():.0%} par rééquilibrage")
            for _n in strategy_bt.notes:
                print(f"     ⚠️  {_n}")
        except Exception as e:
            _step8_failed("Backtest", e)

        # 8.3 Attribution : sélection momentum vs allocation de l'optimiseur.
        try:
            if strategy_bt is None:
                raise RuntimeError("backtest indisponible (voir 8.2)")
            print(f"  📊 Performance Attribution (sur le backtest)...")
            _a = selection_allocation_attribution(strategy_bt)
            print(f"     ✅ Écart vs univers : {_a['excess_total']:+.1%}/an = sélection "
                  f"{_a['selection_effect']:+.1%} + allocation (optimiseur) {_a['allocation_effect']:+.1%}")
            _pc = position_contributions(report_weights, report_prices)
            _rc = risk_contributions(report_weights, report_prices)
            for _, _mv in large_daily_moves(report_weights, report_prices).iterrows():
                print(f"     ⚠️  {_mv['symbol']} : {_mv['return']:+.0%} le {_mv['date']:%d/%m/%Y} (poids "
                      f"{_mv['weight']:.1%}). L'optimiseur exclut les jours > 100 % (filtre anti-erreur "
                      f"de la validation) : si le mouvement est réel, son risque y est sous-estimé.")
            print(f"     • Poids d'aujourd'hui sur les 63 dernières séances (rétrospectif) : "
                  f"{_pc['contribution'].sum():+.1%}")
            for _sym, _row in _pc.head(3).iterrows():
                print(f"        + {_sym}: {_row['contribution']:+.2%} (poids {_row['weight']:.1%}, "
                      f"cours {_row['return']:+.1%}, part du risque {_rc.get(_sym, 0):.0%})")
            for _sym, _row in _pc.tail(2).iterrows():
                print(f"        − {_sym}: {_row['contribution']:+.2%} (poids {_row['weight']:.1%}, "
                      f"cours {_row['return']:+.1%}, part du risque {_rc.get(_sym, 0):.0%})")
        except Exception as e:
            _step8_failed("Performance Attribution", e)

        # 8.4 Rebalancer : rééquilibrage du jour (réel) et dérive hebdomadaire de la cible.
        try:
            print(f"  ⚖️  Portfolio Rebalancer...")
            _plan = rebalance_plan_summary(held_positions, report_weights, equity,
                                           sell_positions, planned)
            print(f"     ✅ Aujourd'hui : {_plan['n_sells']} clôtures ({_plan['value_sold']:,.0f} $), "
                  f"{_plan['n_buys']} achats ({_plan['value_bought']:,.0f} $), rotation "
                  f"{_plan['turnover_pct_equity']:.0%} de l'equity, coût estimé {_plan['estimated_cost']:,.0f} $")
            if report_prices is None:
                raise RuntimeError("historique indisponible (voir 8.0)")
            _cols = [c for c in report_weights.index if c in report_prices.columns]
            _rets = report_prices[_cols].pct_change(fill_method=None).iloc[-TRADING_DAYS:].fillna(0.0)
            _rb = PortfolioRebalancer(returns=_rets).rebalance_periodic(
                target_weights=report_weights[_cols], freq='W-MON', transaction_cost=COST_BPS / 1e4)
            _weekly = _rb.trades.abs().sum(axis=1)
            _weekly = _weekly[_weekly > 0]
            print(f"     ✅ Cible tenue 1 an, remise aux poids chaque lundi : rotation "
                  f"{_weekly.mean():.1%} par semaine, coût ≈ {_weekly.sum() * COST_BPS / 1e4:.2%} par an")
        except Exception as e:
            _step8_failed("Rebalancer", e)

        # 8.5 Analytics : compte réel (Alpaca) et backtest.
        try:
            print(f"  📈 Analytics Engine...")
            account_eq = account_equity_series(
                adapter.api.get_portfolio_history(period='1A', timeframe='1D'))
            if len(account_eq) < 2:
                raise RuntimeError("historique d'equity du compte vide")
            analyzer = PerformanceAnalyzer()
            _acc = analyzer.analyze_returns(portfolio_returns=account_eq.pct_change().dropna(),
                                            benchmark_returns=None, trades=None)
            print(f"     ✅ Compte réel ({account_eq.index[0].date()} → {account_eq.index[-1].date()}, "
                  f"{len(account_eq)} j) : {_acc['returns']['total_return_pct']:+.2f} % au total, "
                  f"{_acc['returns']['annualized_return_pct']:+.2f} %/an, vol "
                  f"{_acc['risk']['volatility_annual_pct']:.1f} %, Sharpe {_acc['ratios']['sharpe_ratio']:.2f}, "
                  f"DD max {_acc['risk']['max_drawdown_pct']:.2f} %")
            if strategy_bt is not None:
                _bt = analyzer.analyze_returns(portfolio_returns=strategy_bt.portfolio,
                                               benchmark_returns=strategy_bt.benchmark, trades=None)
                _bm = _bt.get('benchmark', {})
                print(f"     ✅ Backtest vs univers : Sortino {_bt['ratios']['sortino_ratio']:.2f}, "
                      f"Calmar {_bt['ratios']['calmar_ratio']:.2f}"
                      + (f", bêta {_bm['beta']:.2f}" if 'beta' in _bm else ""))
        except Exception as e:
            _step8_failed("Analytics", e)

        # 8.6 Tearsheet HTML du compte réel (artefact du workflow).
        try:
            if len(account_eq) < 2:
                raise RuntimeError("historique d'equity du compte vide (voir 8.5)")
            print(f"  📄 Report Generator (Tearsheet du compte réel)...")
            os.makedirs('reports', exist_ok=True)
            tearsheet_path = generate_tearsheet(
                portfolio_values=account_eq.tolist(),
                returns=account_eq.pct_change().dropna().tolist(),
                metrics=None,
                output_path=f'reports/tearsheet_compte_{datetime.now().strftime("%Y%m%d")}.html',
            )
            print(f"     ✅ Tearsheet : {tearsheet_path}")
        except Exception as e:
            _step8_failed("Report", e)

        if report_failures:
            print(f"  ❌ Étape 8 en échec : {', '.join(report_failures)}")
        else:
            print(f"  ✅ Étape 8 complète")

        adapter.disconnect()
        if report_failures:
            print(f"\n❌ RUN EN ÉCHEC : modules de l'étape 8 en erreur ({', '.join(report_failures)}). "
                  f"Les ordres de la rotation ont été traités ; à corriger avant le prochain run.")
            logger.error("Étape 8 en échec : %s", report_failures)
            return False
        return True
    
    except Exception as e:
        print(f"\n❌ ERREUR: {e}")
        import traceback
        traceback.print_exc()
        return False


SKIP_MARKER = "run_skipped.txt"


def market_window_open(scheduled: bool) -> bool:
    """Vérifie l'horloge Alpaca avant tout calcul : pas d'ordre marché fermé.

    Si le run est sauté, écrit ``run_skipped.txt`` (motif) pour le workflow.
    Une erreur de l'API horloge/calendrier arrête le run (exception), plutôt
    que de trader sans savoir si le marché est ouvert.
    """
    from financial_analyzer.trading.alpaca_adapter import AlpacaAdapter
    from financial_analyzer.daily.market_session import check_rebalance_window

    adapter = AlpacaAdapter.from_env(mode='paper')
    adapter.connect()
    try:
        decision = check_rebalance_window(adapter.api, scheduled=scheduled)
    finally:
        adapter.disconnect()
    if decision.proceed:
        print(f"🕘 Fenêtre de rééquilibrage : {decision.reason}")
        return True
    print(f"⏸️  Run sauté, aucun ordre : {decision.reason}")
    with open(SKIP_MARKER, "w", encoding="utf-8") as fh:
        fh.write(decision.reason + "\n")
    return False


def main():
    parser = argparse.ArgumentParser(
        description='Professional Analysis - Daemon Mode (Multi-Regions)',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    
    parser.add_argument('--limit', type=int, default=12000,
                        help='Nombre max de symboles (défaut: 12000)')
    parser.add_argument('--top', type=int, default=200,
                        help='Top N positions (défaut: 200)')
    parser.add_argument('--days', type=int, default=420,
                        help='Historique en jours calendaires (défaut: 420, requis pour le momentum 12-1 = 252 séances)')
    parser.add_argument('--risk-level', type=str, default='medium-high',
                        choices=['low', 'medium', 'medium-high', 'high'],
                        help='Niveau de risque')
    parser.add_argument('--sectors', type=str, default='all',
                        help='Secteurs (all, Technology, etc.)')
    parser.add_argument('--weighting', type=str, default='ic-weighted',
                        choices=['equal', 'ic-weighted', 'bayesian'],
                        help='Méthode de pondération')
    parser.add_argument('--output', type=str, default=None,
                        help='Fichier de sortie CSV')
    parser.add_argument('--regions', type=str, default='global',
                        help='Régions: "global", "us", "eu", "asia", "americas", ou CSV')
    parser.add_argument('--schedule-time', type=str, default='09:35',
                        help='Heure exécution quotidienne (HH:MM)')
    parser.add_argument('--allocation', type=str, default='optimal',
                        choices=['optimal', 'equal', 'black_litterman'],
                        help="optimal (défaut, validé H6) = Sharpe ex-ante max, nombre "
                             "de lignes adaptatif ; equal = 15 lignes égales (H5) ; "
                             "black_litterman = non retenu (H2)")
    parser.add_argument('--universe', type=str, default='validated',
                        choices=['validated', 'legacy'],
                        help="validated (défaut) = actions US Alpaca hors ETF/fonds, top 500 "
                             "liquidité, comme la validation ; legacy = tirage aléatoire "
                             "financedatabase (--limit, --regions)")
    parser.add_argument('--dry-run', action='store_true',
                        help="Run complet (garde, risque, audit) SANS soumettre d'ordre")
    parser.add_argument('--once', action='store_true',
                        help='Exécution unique (pas de daemon)')
    parser.add_argument('--scheduled', action='store_true',
                        help="Run du cron hebdomadaire : ne trade que le lundi "
                             "(ou le mardi si lundi férié), marché ouvert")
    
    args = parser.parse_args()
    
    # Parse regions
    regions = parse_regions(args.regions)
    
    if args.once:
        # Single run
        print("🚀 MODE EXÉCUTION UNIQUE")
        if not args.dry_run and not market_window_open(args.scheduled):
            sys.exit(0)
        success = run_professional_analysis(
            limit=args.limit,
            regions=regions,
            top=args.top,
            days=args.days,
            risk_level=args.risk_level,
            sectors=args.sectors,
            weighting=args.weighting,
            output=args.output,
            allocation=args.allocation,
            universe=args.universe,
            dry_run=args.dry_run,
        )
        sys.exit(0 if success else 1)
    else:
        # Daemon mode
        region_txt = args.regions
        print(f"""
╔══════════════════════════════════════════════════════════════════════════════╗
║              🤖 MODE DAEMON - Analyse Professionnelle Quotidienne           ║
╚══════════════════════════════════════════════════════════════════════════════╝

⏰ Planification : Tous les jours à {args.schedule_time}
🌍 Régions      : {region_txt}
📊 Limite       : {args.limit:,} symboles
🎯 Top positions: {args.top}
⚖️  Risque       : {args.risk_level}
💾 Output       : {args.output or 'auto-generated'}

Appuyez Ctrl+C pour arrêter proprement.
        """)
        
        while not should_stop:
            now = datetime.now()
            target_hour, target_min = map(int, args.schedule_time.split(':'))
            
            # Calculer prochaine exécution
            next_run = now.replace(hour=target_hour, minute=target_min, second=0, microsecond=0)
            if next_run <= now:
                next_run += timedelta(days=1)
            
            wait_seconds = (next_run - now).total_seconds()
            print(f"\n⏳ Prochaine exécution: {next_run.strftime('%Y-%m-%d %H:%M:%S')} (dans {wait_seconds/3600:.1f}h)")
            
            # Sleep avec checks périodiques
            slept = 0
            while slept < wait_seconds and not should_stop:
                time.sleep(min(60, wait_seconds - slept))
                slept += 60
            
            if should_stop:
                break
            
            # Exécution
            print(f"\n" + "="*80)
            print(f"🚀 EXÉCUTION PLANIFIÉE - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print("="*80)
            
            try:
                run_professional_analysis(
                    limit=args.limit,
                    regions=regions,
                    top=args.top,
                    days=args.days,
                    risk_level=args.risk_level,
                    sectors=args.sectors,
                    weighting=args.weighting,
                    output=args.output,
                    allocation=args.allocation,
                    universe=args.universe,
                    dry_run=args.dry_run,
                )
            except Exception as e:
                print(f"\n❌ ERREUR durant exécution: {e}")
                import traceback
                traceback.print_exc()
        
        print("\n✅ Daemon arrêté proprement.")


if __name__ == '__main__':
    main()
