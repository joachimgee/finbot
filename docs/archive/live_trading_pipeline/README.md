# Archive — `LiveTradingPipeline` et moteurs concurrents

Archivé en décembre 2026 (option « (b) » de la feuille de route, P0 : un seul
moteur signaux → allocation → ordres).

**Le seul moteur de décision et d'exécution est désormais
`scripts/professional_analysis_daemon.py`.** Rien ici n'est importable depuis
le package `financial_analyzer` ni collecté par pytest (`testpaths = tests`).

## Pourquoi

Le repo comptait trois moteurs capables de passer des ordres :

| Moteur | Utilisé en prod ? | Problème |
|---|---|---|
| `scripts/professional_analysis_daemon.py` | **Oui** (workflow quotidien) | — conservé |
| `live_trading_pipeline.py` (`LiveTradingPipeline`) | Non (scripts de test seulement) | Corrections de signaux faites ici n'atteignaient pas la prod |
| `scripts/run_continuous_alpaca_trading.py` | Non (présenté comme point d'entrée dans le README) | Soumettait les ordres **en direct** à Alpaca, sans `OrderGateway` / `RiskGuard` |

Avoir plusieurs moteurs, c'est corriger un bug d'un côté en le laissant de
l'autre — c'est exactement ce qui s'était produit.

## Ce qui a été récupéré

- **Allocation Black-Litterman pilotée par les signaux** →
  `src/financial_analyzer/portfolio/signal_allocation.py` (testée), disponible
  dans le daemon via `--allocation black_litterman` (désactivée par défaut tant
  qu'elle n'a pas passé le portail de validation OOS).
- **Momentum 12-1, abstention des sources factices** → déjà portés dans
  `integration/signal_fusion_engine.py` (chemin réel du daemon).

## Contenu

- `live_trading_pipeline.py` — l'ancien module `financial_analyzer.trading.live_trading_pipeline`.
- `tests/` — ses tests (non exécutés).
- `scripts/` — scripts et exemples qui ne fonctionnaient qu'avec lui, dont
  `run_continuous_alpaca_trading.py`.

L'historique complet reste disponible dans git.
