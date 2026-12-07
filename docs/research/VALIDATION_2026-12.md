# Validation des règles de décision du daemon — décembre 2026

Étude : `scripts/research/validate_trading_rules.py` (données :
`scripts/research/fetch_research_panel.py`). Résultats bruts :
`validation_2026-12_fused.json` (H1–H4, sélection sur le score fusionné
momentum + technique) et `validation_2026-12_momentum.json` (H2 et H4 rejoués
sur le momentum seul, c'est-à-dire la configuration retenue après H1).

## Protocole

- **Données** : Alpaca, flux consolidé SIP, cours ajustés, 2016-01 → 2026-11.
  7 606 actions US des grandes places, **sociétés retirées de la cote
  comprises** (SVB, First Republic, Twitter…), ETF et fonds exclus.
- **Univers point-in-time** : chaque jour, les 500 actions les plus liquides
  (médiane 60 j du volume en dollars), prix ≥ 5 $, ≥ 240 cours sur 252 jours.
  Le biais de survie est donc fortement réduit.
- **Évaluation** : 2017-01 → 2026-11 (2016 sert au calcul du momentum), plus
  deux sous-périodes (2017-01 → 2021-06 et 2021-07 → 2026-11).
- **Signal** calculé à la clôture t, appliqué au rendement t → t+1.
- **Coûts** : 10 pb par unité de rotation (aller simple), sensibilité à 25 pb.
- **Long-only**, comme le daemon. Référence : équipondération de l'univers
  (rendement 14,3 %/an, volatilité 20,6 %, Sharpe 0,70, drawdown max -38,9 %).
- **Statistique** : t de Newey-West (21 retards). Pour les comparaisons, t
  apparié sur la différence quotidienne des rendements nets.
- **Critères fixés avant les résultats** (docstring du script) :
  - « validé » si |t| ≥ 3 (Harvey, Liu & Zhu 2016) ;
  - « faible » si 2 ≤ |t| < 3 ;
  - « bruit » si |t| < 2.
- **Contrôle** : sur un panel aléatoire, tous les signaux sortent « bruit », et
  une comparaison atteint |t| = 2,3 par pur hasard. C'est la raison du seuil
  à 3 plutôt qu'à 2.

## Résultats

### H1 — Source `technical` (RSI / MACD / Bollinger) → **retirée**

| Signal | IC moyen | t Newey-West | Verdict |
|---|---|---|---|
| momentum 12-1 | +0,0185 | **+4,39** | validé |
| technical | -0,0093 | **-3,05** | validé **négatif** |
| fusionné (momentum + technique) | +0,0165 | +4,21 | validé, mais moins bon que le momentum seul |

Le score technique prédit **à l'envers** : les titres qu'il note bien font en
moyenne moins bien. Le portefeuille long-only du meilleur quintile technique
perd 4,9 à 17,3 %/an contre la référence (t de -1,7 à -5,6 selon la
fréquence). Ajouter la source technique au momentum réduit l'excès de
rendement de 2,3 à 6,1 %/an (t apparié de -1,0 à -2,2).
→ Critère H1 non rempli : **poids 0**.

Le momentum est stable sur les deux sous-périodes (t = 2,3 puis 4,0).

### H3 — Fréquence de rééquilibrage → **hebdomadaire**

Momentum, long-only, meilleur quintile (environ 100 titres), coûts de 10 pb :

| Rééquilibrage | Sharpe net | Excès / an | t | Rotation moyenne / jour |
|---|---|---|---|---|
| quotidien (k=1) | 0,61 | +3,9 % | 0,8 | 0,117 |
| **hebdo (k=5)** | **0,68** | **+5,8 %** | 1,2 | 0,054 |
| 2 semaines (k=10) | 0,65 | +4,8 % | 1,0 | 0,039 |
| mensuel (k=21) | 0,63 | +4,5 % | 0,9 | 0,027 |

Le quotidien est le pire dès que les coûts montent : avec 25 pb, son excès de
rendement tombe à -0,6 %/an. Les écarts entre 5, 10 et 21 jours ne sont pas
significatifs, et 4 fréquences ont été essayées. → On retient
l'**hebdomadaire** (meilleur Sharpe net, critère H3) ; le workflow passe du
quotidien au lundi.

### H2 — Black-Litterman vs équipondération → **équipondération**

30 positions, rééquilibrage mensuel, momentum seul : différence -0,7 %/an,
t apparié -0,13 (avec le score fusionné : +4,5 %/an, t 0,85). Le critère H2
(t ≥ 2) n'est pas rempli. On garde l'équipondération, plus simple :
`--allocation equal` reste le défaut.

### H4 — Règles stop-loss / SMA → **supprimées**

30 positions, momentum seul :

| | Rendement / an | Vol. | Sharpe | Drawdown max |
|---|---|---|---|---|
| sans règles | 26,0 % | 42,2 % | 0,62 | -58,0 % |
| avec règles | 15,1 % | 29,3 % | 0,52 | -57,7 % |

Les règles coûtent **-10,9 %/an** (t apparié -2,25), baissent le Sharpe de
0,10 et **ne réduisent pas** le drawdown maximal. Le critère H4 n'est pas
rempli. Avec le score fusionné, le critère de drawdown était tout juste
atteint (-27 %, Sharpe -0,05), mais ce n'est pas la configuration retenue.
→ Les stops sont remplacés par la règle de la stratégie testée : la
**rotation** (on vend ce qui sort de la sélection cible).

## Ce qui change dans le code

- `SignalFusionEngine.DEFAULT_WEIGHTS = {'momentum_12_1': 1.0}`. Les sources
  `technical` et `sentiment` ne votent plus que si on leur donne un poids
  explicite. Le sentiment n'a pas pu être testé, faute d'historique de news.
- Score composite = signal fusionné seul (`FUSED_SHARE = 1.0`). Le « score
  professionnel » (~300 facteurs, non validé) est encore calculé et exporté,
  mais ne pèse plus. Le classement des candidats n'utilise plus sa
  « confiance ».
- Univers du daemon restreint aux conditions de la validation : signal
  momentum disponible et top 500 liquidité, prix ≥ 5 $.
- `daily.position_review` : rotation au lieu des stops. Un short hérité est
  toujours clôturé (le daemon est long-only). Une position non évaluée est
  conservée.
- Workflow GitHub : rééquilibrage hebdomadaire (lundi).

## Conclusion honnête

1. **Le momentum 12-1 a un vrai pouvoir prédictif** (t ≈ 4,4, stable dans le
   temps). Les autres règles testées, qui étaient arbitraires, sont soit
   nuisibles (technique, stops), soit sans effet mesurable (Black-Litterman).
2. **Mais aucune stratégie long-only ne bat la référence de façon
   significative en ajustant du risque.** Le meilleur quintile momentum
   hebdomadaire fait +5,8 %/an de plus que l'équipondération de l'univers,
   avec t = 1,2 et un Sharpe de 0,68 contre 0,70 pour la référence. Avec un
   ratio d'information de 0,33, il faudrait de l'ordre de 80 ans de données
   pour atteindre t = 3. L'avantage, s'il existe, n'est **pas démontrable**
   sur 10 ans en long-only. Le daemon se comporte surtout comme un
   portefeuille d'actions liquides plus volatil que le marché.
3. **La concentration coûte cher en risque** : 30 lignes donnent une
   volatilité de 42 % et un drawdown de -58 % ; environ 100 lignes (le
   quintile) donnent 29,5 % et -40 %, pour un rendement comparable. Le nombre
   de positions du daemon (15 à 60, règle non validée) mériterait d'être
   testé. Ce point n'est **pas** pré-enregistré : c'est une piste, pas une
   conclusion.

## Limites

- Exécution supposée à la clôture. Le daemon passe des ordres au marché vers
  l'ouverture.
- Pas de rendement de radiation : une action qui disparaît est supposée vendue
  à son dernier cours, ce qui est optimiste pour les faillites.
- Un ticker réutilisé par une autre société peut raccorder deux séries. C'est
  atténué par l'exigence de 240 cours sur 252 jours et par le filtre des
  rendements journaliers supérieurs à 100 %.
- Le « score professionnel » du daemon n'est pas reproduit. Il a été retiré de
  la décision plutôt que validé.
- La rotation quotidienne de l'ancien daemon est approchée par un
  rééquilibrage périodique.
- Plusieurs configurations ont été comparées (4 fréquences, 2 signaux pour
  H2/H4) : les comparaisons non significatives ne doivent pas être sur-lues.
