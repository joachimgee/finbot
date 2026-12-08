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
        from financial_analyzer.integration.performance_attribution import PerformanceAttributor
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
        from financial_analyzer.backtest.finbot_strategy import FinBotBacktester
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
        
        # 8. OPTIMISATION & MODULES COMPLÉMENTAIRES (obligatoires).
        # Chaque module doit fonctionner : un échec fait échouer le run
        # (code de sortie 1, run rouge sur GitHub). Rien ici n'alimente la
        # décision de l'étape 10, donc la rotation validée est quand même
        # exécutée (sinon un rapport cassé laissait les shorts hérités ouverts,
        # comme le 08/12/2026), puis le run est déclaré en échec à la fin.
        report_failures = []
        print(f"\n📐 OPTIMISATION + MODULES COMPLÉMENTAIRES (TOUS ACTIVÉS)...")
        orchestration_result = None
        
        # 8.1 Master Orchestrator
        try:
            print(f"  🎯 Master Orchestrator...")
            subset_syms = top_syms[: min(50, len(top_syms))]
            orchestrator = MasterOrchestrator(symbols=subset_syms, mode='paper')
            # dry_run=True : l'orchestrateur sert UNIQUEMENT à l'analyse/reporting
            # (construction de portefeuille, Sharpe, validation risque). Il NE
            # soumet PAS d'ordres. La soumission réelle est faite plus bas, à
            # l'étape 10, à partir de portfolio_decisions + des signaux de fusion
            # (composite_score/confidence). C'est la source unique d'ordres.
            #
            # Auparavant cet appel était dry_run=False : l'orchestrateur soumettait
            # une première salve d'ordres sur des signaux internes nuls
            # (RL/ML/sentiment codés à 0.0), PUIS l'étape 10 soumettait une seconde
            # salve — double exécution sur le même compte. Voir _run_signal_generation.
            orchestration_result = orchestrator.run_complete_analysis(
                start_date=(datetime.now() - timedelta(days=365)).strftime('%Y-%m-%d'),
                end_date=datetime.now().strftime('%Y-%m-%d'),
                skip_if_no_drift=False,
                use_rl_signals=True,
                use_ml_signals=True,
                use_sentiment=True,
                optimization_method='mean_variance',
                enable_options_hedge=True,
                dry_run=True,
            )
            if orchestration_result.portfolio_construction:
                print(f"     ✅ Sharpe: {orchestration_result.portfolio_construction.expected_sharpe:.2f}")
                print(f"     ✅ Return: {orchestration_result.portfolio_construction.expected_return:.2%}")
                print(f"     ✅ Vol: {orchestration_result.portfolio_construction.expected_volatility:.2%}")
            if orchestration_result.execution:
                # dry_run : ordres seulement préparés/validés, pas soumis (l'étape 10 soumet)
                print(f"     ✅ Ordres préparés (analyse, non soumis): {len(orchestration_result.execution.orders_submitted)}")
                if orchestration_result.execution.risk_score:
                    print(f"     ✅ Risk score: {orchestration_result.execution.risk_score:.1f}")
        except Exception as e:
            print(f"     ❌ Master Orchestrator ÉCHEC : {e} (le run sera marqué en échec)")
            import traceback
            traceback.print_exc()
            report_failures.append("Master Orchestrator")
        
        # 8.2 Performance Attribution (ACTIF) - EXÉCUTION FORCÉE
        try:
            if not modules_status['perf_attr']:
                raise Exception(f"Module perf_attr OBLIGATOIRE manquant: {modules_errors.get('perf_attr')}")
            
            print(f"  📊 Performance Attribution...")
            attributor = PerformanceAttributor()
            
            # Calculer attribution sur portfolio réel
            attr_syms = top_syms[:min(10, len(top_syms))]
            returns_attr = prices[attr_syms].pct_change().dropna()
            
            if len(returns_attr) >= 20 and orchestration_result and orchestration_result.portfolio_construction:
                # Utiliser weights du portfolio
                target_weights = orchestration_result.portfolio_construction.target_weights
                
                # Calculer returns pondérés
                portfolio_returns = (returns_attr * pd.Series(target_weights)).sum(axis=1)
                
                # Attribution par facteur (simplified - juste par position)
                attribution_by_position = {}
                for sym in attr_syms:
                    if sym in target_weights:
                        sym_return = returns_attr[sym].mean() * 252  # Annualisé
                        weight = target_weights[sym]
                        contribution = sym_return * weight
                        attribution_by_position[sym] = {
                            'weight': weight,
                            'return': sym_return,
                            'contribution': contribution
                        }
                
                total_contrib = sum(a['contribution'] for a in attribution_by_position.values())
                print(f"     ✅ Attribution calculée: {len(attribution_by_position)} positions")
                print(f"     ✅ Contribution totale annualisée: {total_contrib:.2%}")
                
                # Top 3 contributeurs
                top_contributors = sorted(attribution_by_position.items(), 
                                        key=lambda x: x[1]['contribution'], 
                                        reverse=True)[:3]
                for sym, attr in top_contributors:
                    print(f"        • {sym}: {attr['contribution']:+.2%} (weight {attr['weight']:.1%}, return {attr['return']:+.2%})")
            else:
                print(f"     ⚠️ Pas assez de données pour attribution (besoin 20+ jours)")
        except Exception as e:
            print(f"     ❌ Performance Attribution ÉCHEC : {e} (le run sera marqué en échec)")
            import traceback
            traceback.print_exc()
            report_failures.append("Performance Attribution")
        
        # 8.3 Portfolio Rebalancer (OBLIGATOIRE)
        try:
            if not modules_status['rebalancer']:
                raise Exception(f"Module rebalancer OBLIGATOIRE manquant: {modules_errors.get('rebalancer')}")
            
            print(f"  ⚖️  Portfolio Rebalancer...")
            # Calculer returns pour top symbols
            rebal_syms = top_syms[:min(10, len(top_syms))]
            returns_rebal = prices[rebal_syms].pct_change().dropna()
            if len(returns_rebal) < 20:
                raise Exception(f"Pas assez de données pour rebalancing: {len(returns_rebal)} périodes")
            
            rebalancer = PortfolioRebalancer(returns=returns_rebal)
            # Créer target weights (pandas Series)
            target_w = pd.Series(1.0/len(rebal_syms), index=rebal_syms)
            rebal_result = rebalancer.rebalance_periodic(
                target_weights=target_w,
                freq='ME',
                transaction_cost=0.001
            )
            # rebal_result a .weights (DataFrame) et .trades (DataFrame)
            print(f"     ✅ Rebalance: {len(rebal_result.weights)} périodes, {rebal_result.trades.sum().sum():.3f} trades totaux")
        except Exception as e:
            print(f"     ❌ Rebalancer ÉCHEC : {e} (le run sera marqué en échec)")
            import traceback
            traceback.print_exc()
            report_failures.append("Rebalancer")
        
        # 8.4 Analytics Engine (OBLIGATOIRE)
        try:
            if not modules_status['analytics']:
                raise Exception(f"Module analytics OBLIGATOIRE manquant: {modules_errors.get('analytics')}")
            
            print(f"  📈 Analytics Engine...")
            analyzer = PerformanceAnalyzer()
            # Analyser returns du portfolio
            analytics_syms = top_syms[:min(10, len(top_syms))]
            returns_analytics = prices[analytics_syms].pct_change().dropna()
            if len(returns_analytics) < 30:
                raise Exception(f"Pas assez de données pour analytics: {len(returns_analytics)} périodes")
            
            # Portfolio returns (equal weight)
            portfolio_returns = returns_analytics.mean(axis=1)
            analytics_result = analyzer.analyze_returns(
                portfolio_returns=portfolio_returns,
                benchmark_returns=None,
                trades=None
            )
            print(f"     ✅ Sharpe: {analytics_result.get('ratios', {}).get('sharpe_ratio', 0):.2f}")
            print(f"     ✅ Max Drawdown: {analytics_result.get('risk', {}).get('max_drawdown', 0):.2%}")
            print(f"     ✅ Annual Return: {analytics_result.get('returns', {}).get('annualized', 0):.2%}")
        except Exception as e:
            print(f"     ❌ Analytics ÉCHEC : {e} (le run sera marqué en échec)")
            import traceback
            traceback.print_exc()
            report_failures.append("Analytics")
        
        # 8.5 Report Generator (OBLIGATOIRE)
        try:
            if not modules_status['reports']:
                raise Exception(f"Module reports OBLIGATOIRE manquant: {modules_errors.get('reports')}")
            
            print(f"  📄 Report Generator (Tearsheet)...")
            # Générer tearsheet pour portfolio
            tearsheet_syms = top_syms[:min(5, len(top_syms))]
            returns_tearsheet = prices[tearsheet_syms].pct_change().dropna()
            if len(returns_tearsheet) < 30:
                raise Exception(f"Pas assez de données pour tearsheet: {len(returns_tearsheet)} périodes")
            
            portfolio_rets_ts = returns_tearsheet.mean(axis=1)
            # Calculer portfolio values
            portfolio_values = (1 + portfolio_rets_ts).cumprod().tolist()
            tearsheet_path = generate_tearsheet(
                portfolio_values=portfolio_values,
                returns=portfolio_rets_ts.tolist(),
                metrics=None,
                output_path=f'/tmp/finbot_tearsheet_{datetime.now().strftime("%Y%m%d")}.html'
            )
            print(f"     ✅ Tearsheet généré: {tearsheet_path}")
        except Exception as e:
            print(f"     ❌ Report ÉCHEC : {e} (le run sera marqué en échec)")
            import traceback
            traceback.print_exc()
            report_failures.append("Report")
        
        # 8.6 Backtesting (OBLIGATOIRE)
        try:
            if not modules_status['backtest']:
                raise Exception(f"Module backtest OBLIGATOIRE manquant: {modules_errors.get('backtest')}")
            
            print(f"  🔙 Backtesting (FinBotStrategy)...")
            from financial_analyzer.backtest.finbot_strategy import FinBotBacktester
            # Run backtest sur subset
            backtest_syms = top_syms[:min(5, len(top_syms))]
            if len(prices) < 60:
                raise Exception(f"Pas assez de données pour backtest: {len(prices)} périodes")
            
            # Préparer data dict avec OHLCV (simuler avec Close uniquement)
            data_dict = {}
            for sym in backtest_syms:
                if sym in prices.columns:
                    # Extraire close prices et créer OHLCV
                    # IMPORTANT: FinBotBacktester attend colonnes avec Capital: Close, Open, High, Low, Volume
                    close_series = prices[sym].dropna()
                    df = pd.DataFrame({
                        'Close': close_series,
                        'Open': close_series,
                        'High': close_series * 1.01,
                        'Low': close_series * 0.99,
                        'Volume': 1000000
                    }, index=close_series.index)
                    data_dict[sym] = df
            
            if len(data_dict) == 0:
                raise Exception("Aucune donnée backtest préparée")
            
            backtester = FinBotBacktester(
                data=data_dict,
                initial_cash=100000,
                universe=backtest_syms,
                lookback_days=60
            )
            # Utiliser init() et next() pour simuler
            backtester.init()
            num_periods = len(list(data_dict.values())[0])
            for i in range(num_periods):
                backtester.next(i)
            
            final_equity = backtester.equity_curve[-1] if backtester.equity_curve else backtester.initial_cash
            total_return = (final_equity / backtester.initial_cash - 1.0) * 100
            print(f"     ✅ Backtest: {num_periods} périodes, Return: {total_return:.2f}%, Equity final: ${final_equity:,.0f}")
        except Exception as e:
            print(f"     ❌ Backtest ÉCHEC : {e} (le run sera marqué en échec)")
            import traceback
            traceback.print_exc()
            report_failures.append("Backtest")
        
        if report_failures:
            print(f"  ❌ Modules complémentaires en échec : {', '.join(report_failures)} "
                  f"— le run sera marqué en échec après les ordres")
        else:
            print(f"  ✅ Tous les modules complémentaires exécutés")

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
    
    args = parser.parse_args()
    
    # Parse regions
    regions = parse_regions(args.regions)
    
    if args.once:
        # Single run
        print("🚀 MODE EXÉCUTION UNIQUE")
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
