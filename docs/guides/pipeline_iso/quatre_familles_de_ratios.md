# docs/guides/pipeline_iso/quatre_familles_de_ratios.md

# Les `4` Familles de Ratios de Centralité (+ Ratios d'Accès Silencieux, Sinuosité & Gravité de Hansen) : Formules Exactes, Régularisation des Dénominateurs & Interprétation Urbaine

Ce guide formalise la mathématique, l'implémentation SQL (`core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql` et `03_tt_matrix_pivot.sql`), les bornes théoriques, la régularisation des dénominateurs (`floor_or_cap_val` dans `config/csv/wide_daas_kpis_cfg.csv`) et l'interprétation géomarketing/urbanistique des **`4` familles de ratios analytiques** (ainsi que des ratios d'accès silencieux, de la sinuosité piétonne et du potentiel gravitaire de Hansen) au sein de la topologie **`4` DAGs / `29` étapes** (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS`, projections **`EPSG:3035`** / **`OGC:CRS84`** `always_xy = true` `[GLOBAL-ARC-10]`). La baseline commerciale certifiée est **`benelux_fr_de`** (`14.97M` / `14 968 592` cellules `H3 Res 12`, `2 682` tuiles `H3 Res 6`), validée en développement sur la double sentinelle canonique **`TEST_ONLY`** (**`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t`) ; les quantiles Bruxelles (`266,702` aimants `h3_res12`) ci-dessous constituent une référence historique d'étalonnage **`TEST_ONLY`** (`[REG-VAL-05]`, `[REG-VAL-08]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-50]`).

---

## 1. Famille 1 — Dispersion & Redondance Spatiale (`DISPERSION_RATIO_TT2_TT1`, `4` Colonnes + `DELTA_TT_K_MINUS_1_S`, `2` Colonnes)

### 1.1. Formules Mathématiques et SQL Exactes (`03_tt_matrix_pivot.sql`)
Un temps d'accès au 1er équipement le plus proche ($tt_1$) ne suffit pas à caractériser la résilience d'une localisation résidentielle : si cet équipement unique ferme, est saturé ou ne correspond pas au besoin du ménage, quelle est la pénalité pour atteindre une alternative physiquement distincte ($tt_2$ ou $tt_3$) ?

La Famille 1 combine **quatre ratios multiplicatifs de dispersion ($tt_2 / tt_1$)** et **deux écarts additifs de redondance ($\Delta(tt_3 - tt_1)$)** :

$$\text{disp\_ratio}_{g, m}(o_{12}) = \text{ROUND}\!\left(\max\!\left(1.0,\; \frac{tt_2(o_{12}, g, m)}{\max(30.0,\; tt_1(o_{12}, g, m))}\right),\; 2\right) \in [1.00,\; +\infty)$$

$$\Delta(tt_3 - tt_1)_{g, \text{walk}}(o_{12}) = \max\!\Big(0,\; \text{COALESCE}\big(tt_3(o_{12}, g) - tt_1(o_{12}, g),\; tt_2(o_{12}, g) - tt_1(o_{12}, g),\; 0\big)\Big) \in [0,\; 32000]\text{ s}$$

```sql
ROUND(GREATEST(1.0, COALESCE(p.ho_au2, p.ho_au1, p.ho_tc1, 300)::DOUBLE / GREATEST(30.0, COALESCE(p.ho_au1, p.ho_tc1, 300)::DOUBLE)), 2)::DOUBLE AS disp_ratio_hospital_auto,
ROUND(GREATEST(1.0, COALESCE(p.sn_au2, p.sn_au1, p.sn_tc1, 300)::DOUBLE / GREATEST(30.0, COALESCE(p.sn_au1, p.sn_tc1, 300)::DOUBLE)), 2)::DOUBLE AS disp_ratio_sncb_auto,
ROUND(GREATEST(1.0, COALESCE(p.sm_tt2, p.sm_tt1, 600)::DOUBLE / GREATEST(30.0, COALESCE(p.sm_tt1, 600)::DOUBLE)), 2)::DOUBLE AS disp_ratio_supermarket_walk,
ROUND(GREATEST(1.0, COALESCE(p.ep_tt2, p.ep_tt1, 600)::DOUBLE / GREATEST(30.0, COALESCE(p.ep_tt1, 600)::DOUBLE)), 2)::DOUBLE AS disp_ratio_edu_primary_walk
```

### 1.2. Rôle Régularisateur du Plancher `floor_or_cap_val = 30.0 s`
Lorsqu'un aimant routier `h3_res12` est situé immédiatement devant la porte du 1er supermarché ou de la 1re école primaire ($tt_1 \in [0, 15]\text{ s}$ grâce au court-circuit $d=0$), diviser $tt_2$ (ex. $450\text{ s}$) par $tt_1$ produirait une division par zéro ou un ratio aberrant $> 300\times$ sans signification urbaine. Fixer le plancher du dénominateur à **`GREATEST(30.0, tt_1)`** ($30\text{ s}$) borne supérieurement le ratio par $tt_2 / 30\text{ s}$ (soit un maximum théorique de $1800 / 30 = 60.0$ sur un horizon piéton de $30\text{ min}$).

### 1.3. Quantiles Réels sur Bruxelles & Interprétation Géomarketing

| Colonne (`kpi_col_name`) | Groupe Cible & Mode | `Min` | `P10` | `Median` | `P90` | `Max` | `Mean` | Lecture Urbaine sur les `266,702` Aimants de Bruxelles |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`disp_ratio_hospital_auto`** | `hospital` (`auto`) | `1.00` | `1.00` | **`1.13`** | `2.19` | `17.13` | `1.48` | En médiane, le 2e hôpital bruxellois n'est qu'à $+13\%$ de temps de conduite du 1er (`251 s` vs `195 s`). |
| **`disp_ratio_sncb_auto`** | `sncb_rail` (`auto`) | `1.00` | `1.00` | **`1.26`** | `2.68` | `20.97` | `1.66` | Forte redondance ferroviaire (jonction Nord-Midi, Schuman, Etterbeek, Uccle-Calevoet/Stalle). |
| **`disp_ratio_supermarket_walk`** | `supermarket_anchor` (`walk`) | `1.00` | `1.00` | **`1.20`** | `2.52` | `53.33` | `1.65` | Concurrence alimentaire intense au centre (`Median = 1.20`), monopole local en périphérie (`P90 = 2.52`). |
| **`disp_ratio_edu_primary_walk`** | `edu_kindergarten_primary` (`walk`) | `1.00` | `1.00` | **`1.11`** | `2.23` | `55.10` | `1.51` | Maillage scolaire ultra-dense (`Median = 1.11`, soit `664 s` pour la 2e école vs `501 s` pour la 1re). |
| **`delta_tt3_tt1_park_walk_s`** | `major_park` ($tt_3 - tt_1$, `walk`) | `0 s` | `21 s` | **`282 s`** | `1014 s` | `8048 s` | `520.86 s` | Écart médian de $4{,}7\text{ min}$ à pied entre le 1er et le 3e parc distinct. |
| **`delta_tt3_tt1_pharmacy_walk_s`** | `pharmacy` ($tt_3 - tt_1$, `walk`) | `0 s` | `0 s` | **`245 s`** | `1157 s` | `5093 s` | `483.15 s` | Écart médian de $4{,}1\text{ min}$ à pied entre la 1re et la 3e pharmacie. |

---

## 2. Famille 2 — Compétitivité Intermodale (`MODAL_RATIO_A_OVER_B`, `4` Colonnes & `MODAL_COMPETITIVENESS`, `1` Colonne)

### 2.1. Formules Mathématiques et SQL Exactes (`03_tt_matrix_pivot.sql`)
La Famille 2 mesure le coût temporel relatif des modes durables (`transit`, `bicycle`) face à l'automobile individuelle (`auto`) vers les pôles structurants de destination quotidienne ou régionale :

$$\text{modal\_ratio}_{A/\text{auto}, g}(o_{12}) = \text{ROUND}\!\left(\max\!\left(0.1,\; \frac{tt_{A, 1}(o_{12}, g)}{\max(60.0,\; tt_{\text{auto}, 1}(o_{12}, g))}\right),\; 2\right) \in [0.10,\; +\infty)$$

$$\text{tc\_vs\_car\_ratio}(o_{12}) = \text{ROUND}\!\left(\text{COALESCE}\!\left(\frac{tt_{\text{transit\_hub\_s}}(r_9)}{\max(1.0,\; tt_{\text{auto\_hub\_s}}(r_9))},\; 1.0\right),\; 2\right) \in [0.10,\; +\infty)$$

- **Justification du plancher `floor_or_cap_val = 60.0 s` ($1\text{ min}$)** : en voiture, un trajet de moins de $60\text{ s}$ correspond à une cible située à moins de $500\text{ m}$ (où personne ne prend sa voiture en pratique en raison du temps de stationnement non modélisé par le graphe routier libre). Plafonner inférieurement le dénominateur automobile à $60.0\text{ s}$ stabilise le ratio intermodal à courte portée.

### 2.2. Quantiles Réels sur Bruxelles & Interprétation Mobilité

| Colonne (`kpi_col_name`) | Modes Comparés & Cible | `Min` | `P10` | `Median` | `P90` | `Max` | `Mean` | Interprétation Mobilité (Profil Hors-Pointe Valhalla) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`modal_bike_vs_auto_n3_urban_core`** | `bicycle / auto` (`nms_n3_urban_core_hub`) | `0.10` | **`1.29`** | **`2.02`** | **`2.79`** | `6.92` | `2.02` | **Forte compétitivité cyclable** : à Bruxelles, rejoindre un cœur métropolitain `N3` à vélo (`Median = 472 s`) ne prend que $2{,}02\times$ le temps automobile fluide (`240 s`), et tombe à $1{,}29\times$ au `P10` (soit une quasi-parité dès que l'on intègre la congestion ou le stationnement !). |
| **`modal_tc_vs_auto_n3_urban_core`** | `transit / auto` (`nms_n3_urban_core_hub`) | `0.10` | `2.10` | **`3.64`** | `6.09` | `13.20` | `3.90` | Temps médian TC de `815 s` ($13{,}6\text{ min}$, incluant marche d'accès + $180\text{ s}$ d'attente) contre `240 s` ($4\text{ min}$) en voiture fluide. |
| **`modal_tc_vs_auto_hospital`** | `transit / auto` (`hospital`) | `0.10` | `2.38` | **`3.73`** | `5.68` | `18.39` | `3.92` | Ratio médian de `3.73` (`744 s` en TC contre `195 s` en voiture). |
| **`modal_tc_vs_auto_sncb_rail`** | `transit / auto` (`sncb_rail`) | `0.10` | `2.55` | **`3.97`** | `6.02` | `30.20` | `4.16` | Ratio médian de `3.97` (`739 s` en TC contre `186 s` en voiture vers la gare la plus proche). |
| **`tc_vs_car_ratio`** | Sonde `/route` `Res 9` (`central_hub`) | **`1.64`** | **`2.22`** | **`3.43`** | `5.31` | `12.97` | `3.65` | Ratio régional issu des sondes `/route` d'**`INFRA 55`** (`infra_build_transit_probes`, `transit_probes_res9_cache` en **`h3_res6_v3`**) vers un hub `N3` distant de $> 500\text{ m}$ (`4,904` parents sur la référence historique `TEST_ONLY` Bruxelles ; `P10 = 2.22` le long des corridors métro/SNCB). |

---

## 3. Famille 3 — Effet Barrière, Enclavement Topologique & Sinuosité (`BARRIER_ENCLAVE_RATIO`, `POLE_BARRIER_RATIO`, `MEDIAN_CIRCUITY_RATIO` & `QUIET_ACCESS_RATIO`)

### 3.1. Formules Exactes d'Enclavement de Polygone et de Coupure de Pôle (`03_tt_matrix_pivot.sql`)
La Famille 3 quantifie l'**effet « mur de clôture »** (*Fence Effect*) et les **coupures urbaines** (canaux, faisceaux ferroviaires, autoroutes urbaines) en divisant la **distance réelle de marche sur le réseau routier $d_{1,\text{net\_walk\_m}}$ jusqu'à la porte d'entrée** par la **distance euclidienne à vol d'oiseau $d_{\text{perim\_m}}$ (ou $d_{\text{euclid\_m}}$)** régularisée par le plancher `floor_or_cap_val = 15.0 m` (`wide_daas_kpis_cfg.csv`) :

$$\text{barrier\_ratio\_park\_walk}(o_{12}) = \text{ROUND}\!\left(\max\!\left(1.0,\; \frac{\text{COALESCE}\big(d_{1,\text{park\_walk\_m}}(o_{12}),\; d_{\text{park\_perim\_m}}(o_{12})\big)}{\max\!\big(15.0,\; d_{\text{park\_perim\_m}}(o_{12}),\; d_{\text{euclid\_park\_m}}(o_{12})\big)}\right),\; 2\right) \ge 1.00$$

$$\text{barrier\_ratio\_campus\_walk}(o_{12}) = \text{ROUND}\!\left(\max\!\left(1.0,\; \frac{\text{COALESCE}\big(d_{1,\text{campus\_walk\_m}}(o_{12}),\; d_{\text{campus\_perim\_m}}(o_{12})\big)}{\max\!\big(15.0,\; \min(d_{\text{campus\_perim\_m}}(o_{12}),\; d_{\text{euclid\_campus\_m}}(o_{12}))\big)}\right),\; 2\right) \ge 1.00$$

$$\text{barrier\_ratio\_n1\_retail / n2\_quarter\_walk}(o_{12}) = \text{ROUND}\!\left(\max\!\left(1.0,\; \frac{d_{1,\text{net\_walk\_m}}(o_{12}, p)}{\max\!\big(15.0,\; d_{\text{euclid\_m}}(o_{12}, p)\big)}\right),\; 2\right) \ge 1.00$$

### 3.2. Analyse du Top-5 Réel des Anomalies d'Enclavement à Bruxelles (`PROBE_BARRIER_ENCLAVE_TOP5`, Table 3 de l'Étape `38`)
La sonde SQL `tmp_tt_barrier_enclave_top5` (`04_block_batches.sql:28-53`) isole les aimants situés à moins de $30\text{ m}$ de la clôture d'un parc (`dist_park_perim_m <= 30.0`) mais nécessitant plus de $5\text{ min}$ de marche (`tt1_park_walk_s >= 300 s`) pour atteindre sa première entrée ouverte au public :

| Rang | `H3_Res12` | `Street_FR` | `Nearest_Park_Label` | `Dist_Park_Perim_m` | `D1_Park_Walk_m` | `TT1_Park_Walk_s` | `Barrier_Ratio_Park_Walk` | Cause Topologique Réelle sur le Terrain |
| :-: | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`1`** | `631060594187086335` | `Luchthaven Brussel Nationaal` | `Memorial Garden` | **`27.6 m`** | **`860 m`** | **`608 s`** ($10{,}1\text{ min}$) | **`31.16x`** | Chaussée d'accès aéroportuaire séparée de l'entrée piétonne du jardin mémoriel par les clôtures de sécurité et bretelles routières. |
| **`2`** | `631060592983475199` | `Medialaan` (Vilvorde) | `Parc Trois Fontaines` | **`0.0 m`** | **`771 m`** | **`550 s`** ($9{,}2\text{ min}$) | **`24.39x`** | Façade industrielle/tertiaire (`Medialaan`) adossée directement à la clôture Sud aveugle du Domaine des Trois Fontaines : oblige à contourner tout le domaine pour trouver un sentier d'entrée (`has_path_crossing = TRUE` en **`OVERTURE 60`**, `overture_build_routing_targets`) ! |
| **`3`** | `631060592937847295` | `Woluwelaan` (Diegem) | `Park van Diegem` | **`20.7 m`** | **`688 m`** | **`491 s`** ($8{,}2\text{ min}$) | **`20.73x`** | Boulevard R22 (`Woluwelaan`) longé par la clôture du parc sans accès piéton direct, doublé d'une coupure vers le pôle commercial `N2` (`Barrier_Ratio_N2_Quarter_Walk = 4.09x`). |
| **`4`** | `631060592983474687` | `Indringingsweg` | `Parc Trois Fontaines` | **`0.0 m`** | **`792 m`** | **`566 s`** ($9{,}4\text{ min}$) | **`16.43x`** | Bordure clôturée Ouest du Domaine des Trois Fontaines le long de la voirie portuaire/canal. |
| **`5`** | `631060592983476223` | `Medialaan` | `Parc Trois Fontaines` | **`0.0 m`** | **`792 m`** | **`566 s`** ($9{,}4\text{ min}$) | **`16.34x`** | Continuation de la clôture Sud aveugle le long de `Medialaan`. |

### 3.3. Sinuosité Piétonne Médiane (`circuity_walk`) & Ratios d'Accès Silencieux (`quiet_*_access_ratio`)
1. **`circuity_walk` (`MEDIAN_CIRCUITY_RATIO`, `02_tt_matrix_and_edges.sql:75-87`)** :
   - Sur toutes les cibles locales atteintes à pied en $\le 900\text{ s}$ dans l'anneau euclidien $[25\text{ m}, 600\text{ m}]$ ($d_{\text{net}} > 15\text{ m}$), calcule la médiane du rapport $d_{\text{net}} / d_{\text{euclid}}$ borné à $[1.000, 4.000]$ (repli `1.250`). À Bruxelles, **`Median = 1.38`** (`P10 = 1.22`, `P90 = 1.71`, `Mean = 1.45`), valeur caractéristique d'une trame viaire européenne radioconcentrique (contre $\sqrt{2} \approx 1.41$ pour une grille de Manhattan pure).
2. **`quiet_motorway_access_ratio`, `quiet_primary_access_ratio` & `quiet_tram_access_ratio` (`QUIET_ACCESS_RATIO`, `03_tt_matrix_pivot.sql`)** :
   $$\text{quiet\_access\_ratio}_{k}(o_{12}) = \text{ROUND}\!\left(\frac{d_{\text{track\_m}}(o_{12})}{\max(\text{floor}_s,\; tt_{1,\text{entry\_s}}(o_{12}))},\; 2\right)\; [\text{m/s}]$$
   Un score élevé (`P90 = 9.83 m/s` sur autoroute, `9.80 m/s` sur artère primaire, `5.00 m/s` sur tram) identifie l'emplacement résidentiel idéal (« calme mais connecté ») : éloigné physiquement du bruit des voies (`dist_*_track_m` élevé) tout en accédant rapidement à l'échangeur ou à l'arrêt (`tt1_*_s` faible).

---

## 4. Famille 4 — Hiérarchie Gravitaire Multi-Échelle (`PYRAMID_GRAVITY_SCALE_RATIO`, `2` Colonnes & `HANSEN_EXP_GRAVITY`, `1` Colonne)

### 4.1. Ratios Gravitaires Inter-Échelles `N1/N2` et `N2/N3` (`02_nms_election_and_origin_attach.sql:29-30` & `03_tt_matrix_pivot.sql`)
Les deux ratios `gravity_scale_ratio_n1_n2` et `gravity_scale_ratio_n2_n3` comparent la masse commerciale et de services locomotive `Ring-3` entre échelles H3 imbriquées (`Res 11` $\subset$ `Res 10` $\subset$ `Res 9`) avec un plancher de dénominateur régularisé à `1.0` :

$$\text{gravity\_scale\_ratio\_n1\_n2}(c_{12}) = \text{ROUND}\!\left(\frac{S_{\text{n1\_retail, loco}}^{\text{Ring-3}}(c_{11}) + S_{\text{n1\_transit, loco}}^{\text{Ring-3}}(c_{11})}{\max\!\Big(1.0,\; S_{\text{n2\_comm, loco}}^{\text{Ring-3}}(c_{10}) + S_{\text{n2\_health, loco}}^{\text{Ring-3}}(c_{10}) + S_{\text{n2\_leisure, loco}}^{\text{Ring-3}}(c_{10})\Big)},\; 3\right)$$

$$\text{gravity\_scale\_ratio\_n2\_n3}(c_{12}) = \text{ROUND}\!\left(\frac{S_{\text{n2\_comm, loco}}^{\text{Ring-3}}(c_{10}) + S_{\text{n2\_health, loco}}^{\text{Ring-3}}(c_{10}) + S_{\text{n2\_leisure, loco}}^{\text{Ring-3}}(c_{10})}{\max\!\Big(1.0,\; S_{\text{n3\_core, loco}}^{\text{Ring-3}}(c_9)\Big)},\; 3\right)$$

- **Bornes géométriques et interprétation sur Bruxelles** :
  - Comme un disque `Ring-3` à `Res 10` couvre $7\times$ l'aire d'un disque `Ring-3` à `Res 11` (et `Res 9` couvre $7\times$ `Res 10`), une densité commerciale spatialement uniforme donne un rapport théorique de $1/7 \approx 0.143$ ;
  - À Bruxelles, **`gravity_scale_ratio_n1_n2`** affiche une médiane de `0.01`, un `P90` de **`0.19`** et culmine à **`Max = 4.80`** au centre exact des micro-noyaux de commerces quotidiens/transports (`N1`) isolés au sein d'un quartier résidentiel calme ;
  - **`gravity_scale_ratio_n2_n3`** affiche une médiane de **`0.09`**, un `P90` de **`0.19`** et monte jusqu'à **`Max = 0.83`** dans les centralités communales autonomes (ex. parvis Saint-Pierre à Uccle, place Dumon à Woluwe-Saint-Pierre) où le cœur de quartier `Res 10` concentre jusqu'à $83\%$ de la masse de tout son bassin `Res 9`.

### 4.2. Potentiel Gravitaire Alimentaire de Hansen (`gravity_food_walk`, `02_tt_matrix_and_edges.sql:88-96`)
Pour mesurer l'abondance alimentaire accessible à pied dans un horizon de $15\text{ min}$ (`max_tt_filter_s = 900 s`), `gravity_food_walk` applique la loi de décroissance exponentielle de Hansen avec $\beta = 0.0025\text{ s}^{-1}$ (demi-vie temporelle $t_{1/2} = \ln(2) / 0.0025 \approx 277{,}3\text{ s} \approx 4{,}6\text{ min}$ à pied) :

$$\text{gravity\_food\_walk}(o_{12}) = \text{ROUND}\!\left(\sum_{e \in \mathcal{E}_{\text{food}}(o_{12}),\; tt_e \le 900\text{ s}} w_e \cdot \exp(-0.0025 \cdot tt_e),\; 3\right)$$

où l'ensemble $\mathcal{E}_{\text{food}}$ unit les supermarchés discrets (`supermarket_anchor`, poids $w_e = 1$) et les pôles commerciaux quotidiens élus (`nms_n1_retail_daily`, poids $w_e = \text{entity\_count\_in\_ring3}$). Sur Bruxelles, `gravity_food_walk` présente une médiane de **`0.65`** (équivalent à un supermarché situé à $\sim 3\text{ min}$ à pied), un `P90` de **`7.42`** dans les quartiers commerçants denses (Ixelles, Saint-Gilles, Schaerbeek) et un maximum de **`68.09`** au cœur de l'hypercentre bruxellois.
