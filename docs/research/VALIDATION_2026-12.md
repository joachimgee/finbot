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

### H5 — Nombre de positions fixe → 15 (critère fixé avant l'exécution ; **remplacé par H6**, 15 lignes reste le repli)

Test ajouté après la première étude, avec un critère enregistré dans le
script et commité **avant** de lancer le calcul (commit `66edceb`).
Configuration : momentum seul, équipondération, rééquilibrage hebdomadaire,
10 pb. Résultats bruts : `validation_2026-12_h5_positions.json`.

**Règle** :
1. On retient le N au meilleur Sharpe net. Si un N plus grand est à moins de
   0,05 de Sharpe, on prend le plus grand.
2. Le N retenu doit rester à moins de 0,10 du meilleur Sharpe sur chaque
   sous-période.

| N | Rendement / an | Vol. | Sharpe | Drawdown max | Excès (t) | Sharpe 2017-21 | Sharpe 2021-26 |
|---|---|---|---|---|---|---|---|
| **15** | **38,2 %** | 48,7 % | **0,78** | -57,1 % | +24,0 % (2,07) | 1,18 | 0,52 |
| 30 | 29,2 % | 41,8 % | 0,70 | -55,2 % | +15,0 % (1,65) | 0,89 | 0,57 |
| 60 | 23,2 % | 34,6 % | 0,67 | -48,2 % | +9,0 % (1,34) | 0,91 | 0,50 |
| 100 | 19,9 % | 29,5 % | 0,68 | -39,5 % | +5,7 % (1,17) | 0,90 | 0,51 |
| 150 | 17,5 % | 25,4 % | 0,69 | -34,2 % | +3,3 % (0,93) | 0,88 | 0,53 |

Différences contre 30 positions (t apparié) :
- 15 positions : +9,0 %/an (t = 2,19) ;
- 60 positions : -6,0 %/an (t = -1,83) ;
- 100 positions : -9,2 %/an (t = -1,85) ;
- 150 positions : -11,7 %/an (t = -1,86).

À 25 pb, l'ordre des N est le même.

→ La règle désigne **15** (Sharpe 0,78, aucun N plus grand à moins de 0,05).
Le test de stabilité est passé : en 2021-26, 15 positions font 0,52 contre
0,57 au mieux. Le daemon vise désormais **15 positions fixes**. L'ancienne
heuristique (15 à 60 selon score de risque, equity et confiance) n'avait
jamais été testée et est supprimée.

**À lire avec prudence** :
- L'avantage de 15 positions vient surtout de 2017-2021 (Sharpe 1,18). En
  2021-2026, toutes les tailles se valent (0,50 à 0,57) et 30 fait un peu
  mieux.
- t = 2,1 à 2,2 est « faible », pas « validé ». Avec 5 tailles essayées, un
  écart de cette ampleur peut venir du hasard.
- Le Sharpe varie peu avec N (0,67 à 0,78). Ce qui change vraiment, c'est le
  risque : 15 lignes, c'est près de 49 % de volatilité et un drawdown
  historique de -57 %. Concentrer fait monter rendement et risque presque
  dans la même proportion.
- Si l'objectif est de **subir moins de pertes** plutôt que de maximiser le
  Sharpe, 100 à 150 lignes donnent le même Sharpe avec un drawdown de -34 à
  -40 %. Ce choix relève de la tolérance au risque, pas de la statistique.

### H6 — Nombre de positions **adaptatif** → **portefeuille optimal** (critère fixé avant l'exécution)

H5 comparait des tailles fixes, et l'écart retenu était fragile. H6 teste une
autre approche : choisir le nombre de lignes **à chaque analyse**, uniquement
avec l'information disponible ce jour-là. Le critère a été commité avant le
calcul (commit `6a5233d`, `scripts/research/adaptive_position_count.py`).
Évaluation 2018-01 → 2026-11, momentum, rééquilibrage hebdomadaire, 10 pb.
Résultats bruts : `validation_2026-12_h6_adaptive.json`.

**Règles testées** :
- **R1, walk-forward** : à chaque rééquilibrage, on prend la taille fixe
  (de 10 à 150) qui a eu le meilleur Sharpe net sur les 3 dernières années.
- **R2, portefeuille optimal** (Grinold-Kahn) : rendement attendu
  ∝ volatilité × z-score du momentum, covariance Ledoit-Wolf, portefeuille
  long-only au Sharpe ex-ante maximal, poids max 10 %. Le nombre de lignes
  découle de l'optimisation.

| Règle | Rendement / an | Vol. | Sharpe | Drawdown max | Sharpe 2018-21 | Sharpe 2021-26 | Lignes (moy., min-max) |
|---|---|---|---|---|---|---|---|
| 15 fixes (H5) | 36,1 % | 50,4 % | 0,72 | -64,4 % | 1,06 | 0,52 | 15 |
| 30 fixes | 29,4 % | 43,5 % | 0,67 | -56,7 % | 0,88 | 0,55 | 30 |
| R1 walk-forward 3 ans | 28,5 % | 44,2 % | 0,64 | -64,4 % | 1,07 | 0,40 | 62 (15-150) |
| **R2 optimal, plafond 10 %** | 26,2 % | **29,8 %** | **0,88** | **-34,6 %** | 1,09 | **0,71** | **18 (12-31)** |
| *R2, plafond 5 % (sensibilité)* | 22,3 % | 25,3 % | 0,88 | -33,0 % | 1,02 | 0,78 | 27 (21-37) |
| *R2, plafond 20 % (sensibilité)* | 29,9 % | 38,7 % | 0,77 | -45,6 % | 1,15 | 0,47 | 13 (6-25) |
| *R1, fenêtre 1 an / 5 ans* | 26,3 / 34,7 % | 44 / 48 % | 0,59 / 0,73 | -68 / -64 % | | | |
| Référence (univers équipondéré) | | | 0,64 | | 0,82 | 0,49 | 500 |

**Décision selon la règle fixée à l'avance** :
- R1 échoue sur les deux critères. Choisir la taille d'après le passé récent
  revient à courir après la performance, et ça fait **moins bien** qu'une
  taille fixe.
- R2 passe les deux critères, donc **R2 est adoptée** : c'est le nouveau mode
  par défaut du daemon (`--allocation optimal`).

**Ce qui est solide et ce qui ne l'est pas** :
- **Solide : la baisse du risque.** Volatilité 30 % au lieu de 50 %, perte
  maximale -35 % au lieu de -64 %, et cela sur les deux sous-périodes. C'est
  l'effet attendu d'une optimisation qui tient compte des corrélations : elle
  évite d'empiler des titres qui bougent ensemble.
- **Pas démontré : un meilleur rendement ajusté du risque.** L'écart de
  Sharpe contre 15 lignes fixes est de +0,16, avec un intervalle de confiance
  à 95 % de [-0,23 ; +0,52] (bootstrap par blocs de 21 jours, 2 000 tirages).
  En rendement brut, R2 fait moins que 15 lignes fixes (26 % contre 36 %/an)
  parce qu'il prend beaucoup moins de risque.
- **Le nombre de lignes s'adapte, mais modérément** : en général de 16 à 20
  (quartiles), jusqu'à 12 ou 31. Il varie avec la dispersion des signaux et
  les corrélations du jour. Au 30/11/2026, il donne 20 lignes sur des secteurs
  variés (santé, énergie, assurance, tabac, tech…).
- **Le plafond de 10 % reste un paramètre choisi.** À 5 %, le Sharpe est le
  même avec un peu moins de risque ; à 20 %, c'est moins bon et plus risqué.
  Le résultat ne repose donc pas sur un réglage fin, mais un plafond plus bas
  serait aussi défendable.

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
- `daily.optimal_portfolio.optimal_target_weights` (H6) : portefeuille cible
  optimal, nombre de lignes adaptatif, mode par défaut du daemon
  (`--allocation optimal`). Les lignes conservées sont complétées jusqu'à leur
  poids cible, et les achats sont ramenés au cash disponible. Les lignes
  surpondérées ne sont pas allégées (écart avec la simulation).
- **Univers de production = univers de validation**
  (`daily.universe`, `--universe validated` par défaut) : actions US actives
  d'Alpaca (NYSE, NASDAQ, AMEX, ARCA, BATS), hors ETF et fonds, puis les 500
  plus liquides avant le scoring. Le même filtre sert au script de recherche.
  Avant, le daemon tirait au hasard des symboles d'une base mondiale : au
  dry-run du 08/12/2026, 139 titres éligibles, dont beaucoup de petites
  valeurs jamais testées. Après correction : 6 322 actions, top 500, et une
  cible de 24 lignes proche du backtest (MRNA, MO, CVX, TGT, SNDK, TWST, KO,
  CB…).
- **Rotation complète** : une position hors cible est vendue, y compris si
  elle est sortie de l'univers liquide. Elle n'est conservée que si ses cours
  sont indisponibles, et les cours des titres détenus sont toujours
  récupérés. Avant, une position « non évaluée » était gardée indéfiniment.
- **Budget du run de transition** : l'exposition des positions dont l'ordre
  de clôture est parti n'est plus déduite du budget d'achat.
- Repli si l'optimisation n'a pas assez de données : 15 lignes équipondérées
  (`TARGET_POSITIONS`, H5), à la place de l'heuristique 15 à 60.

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
3. **Le nombre de positions joue surtout sur le risque** (H5, H6) : en
   tailles fixes, le Sharpe bouge peu et c'est la volatilité qui change. Le
   portefeuille optimal (H6) adapte le nombre de lignes à chaque analyse
   (12 à 31) et **divise le risque presque par deux** (perte maximale -35 %
   au lieu de -64 %) pour un Sharpe au moins égal. Le gain de Sharpe, lui,
   n'est pas significatif.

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
  H2/H4, 5 tailles de portefeuille, 2 règles adaptatives et leurs variantes) :
  les comparaisons non significatives ne doivent pas être sur-lues.
- H5 et H6 ont été testés sur les mêmes données que H1 à H4. Seul le critère a été
  fixé à l'avance : ce n'est pas un échantillon hors-échantillon neuf.
