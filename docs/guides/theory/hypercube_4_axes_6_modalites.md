# docs/guides/theory/hypercube_4_axes_6_modalites.md

# Modèle Mathématique de l'Hypercube Analytique Creux (`4 Axes × 6 Modalités`)

Ce guide formalise l'espace mathématique à 10 dimensions — structuré en **4 Axes structurels** $(A_1, A_2, A_3, A_4)$ et **6 Modalités orthogonales** $(M_1, M_2, M_3, M_4, M_5, M_6)$ — qui gouverne la morphologie et les cibles pré-compilées (`OVERTURE 48/50/58/60`), l'enrichissement GTFS et l'indice DaaS (`ISO 15/21`), l'élection pyramidale NMS (`ISO 25`), la préparation `0D`, les piliers/sondes Valhalla (`ISO 31`, `INFRA 50/55`), la rétro-propagation `0`-HTTP (`ISO 37`), le pivot des 75 KPIs de centralité DaaS (`ISO 38`) et l'assemblage des tables larges duales à résolution H3 12 (`ISO 52`).

---

## 1. Définition Formelle du Tenseur Analytique Creux $\mathcal{H}$

Pour tout aimant de voirie habitable $x \in \Omega_{\text{Res12}}$ (`ov_road_magnets_res12.parquet`), l'état analytique produit par le pipeline `GEO-ETL` s'exprime comme une projection parcimonieuse d'un tenseur d'ordre 10 :

$$\mathcal{H}(x) \subset \underbrace{\big(A_1 \times A_2 \times A_3 \times A_4\big)}_{\text{4 Axes Structurels (Topologie \& Métier)}} \;\otimes\; \underbrace{\big(M_1 \times M_2 \times M_3 \times M_4 \times M_5 \times M_6\big)}_{\text{6 Modalités Orthogonales (Cinématique \& Mesure)}}$$

| Dimension | Symbole | Nom Conceptuel | Source SSOT Primaire (`config/csv/`) | Cardinalité |
| :--- | :---: | :--- | :--- | :---: |
| **Axe 1** | $A_1$ | Niveau d'Échelle Spatiale (`level_id`) | `pyramid_strata_nms_cfg.csv` | `4` niveaux (`L0..L3`) |
| **Axe 2** | $A_2$ | Strate de Routage (`routing_stratum`) | `_VALID_ROUTING_STRATA` (`mixin_relation_introspection.py`) | `5` strates (+ `1` synthétique) |
| **Axe 3** | $A_3$ | Groupe Fonctionnel (`quota_group_slug` / `macro_feature_group`) | `routing_tuples_cfg.csv` / `wide_isochrone_tuples_cfg.csv` | `27` groupes K-NN / `9` macro-groupes |
| **Axe 4** | $A_4$ | Famille de Métriques & Ratios (`calc_rule_enum`) | `wide_daas_kpis_cfg.csv` | `11` familles (`13` enums, `75` cols) |
| **Modalité 1** | $M_1$ | Mode de Transport (`routing_mode`) | `global_routing_cube.ini`, `iso_backprop_tt_edges_res12.ini` | `4` modes routés (+ `local`, `NONE`) |
| **Modalité 2** | $M_2$ | Rang d'Ordre K-NN (`rk`, `knn_quota + knn_safety_margin`) | `routing_tuples_cfg.csv`, `02_tt_matrix_and_edges.sql` | $k \in \{1, 2, 3\}$ et fenêtre K-NN |
| **Modalité 3** | $M_3$ | Horizon Spatial (Présence Locale vs Isochrone Bi-Borné) | `wide_isochrone_tuples_cfg.csv` | `local` (`d=0`) vs `<min>:<dist_m>` |
| **Modalité 4** | $M_4$ | Schéma de Pondération Gravitaire (`raw`, `aff`, `loco`) | `brands_affluence_cfg.csv`, `01_local_masses_and_ring3_scores.sql` | `3` pondérations |
| **Modalité 5** | $M_5$ | Régime Morphologique (`URBAN_ABS` vs `RURAL_REL_RES8`) | `pyramid_strata_nms_cfg.csv`, `02_nms_election_and_origin_attach.sql` | `2` régimes adaptatifs |
| **Modalité 6** | $M_6$ | Nature Sémantique & Typage Physique Arrow/Parquet | `contract_*.yaml` (`ParquetContractValidator`) | `5` natures (`bool`, `count`, `dist`, `tt`, `ratio`) |

---

## 2. Détail Exhaustif des 4 Axes Structurels ($A_1 \times A_2 \times A_3 \times A_4$)

### 2.1. Axe $A_1$ — Niveau d'Échelle Spatiale (`level_id`)
L'Axe $A_1$ organise la hiérarchie urbaine en 4 échelles emboîtées, du point d'adresse/façade jusqu'au cœur métropolitain :

| Niveau $A_1$ | Identifiant `level_id` | Résolution H3 | Voisinage (`ring_k` / `nms_k`) | Emprise Géométrique | Rôle Urbain & Étapes |
| :---: | :--- | :---: | :---: | :---: | :--- |
| **Niveau 0** | `LEVEL_0_DISCRETE_RES12_RES11` *(implicite)* | `Res 12` $\to$ `Res 11` | $k=0$ (cellule exacte / façade) | $\sim 307\text{ m}^2$ (`Res 12`) / $\sim 2\,150\text{ m}^2$ (`Res 11`) | Aimant local `h3_res12`, ancre routière `origin_res11` et équipements structurants discrets (`OVERTURE 48/50/58/60`, `ISO 15/21/31`, `INFRA 50`). |
| **Niveau 1** | `LEVEL_1_RES11_RING3` | `h3_res = 11` | `ring_k = 3`, `nms_k = 3` | Disque de $37$ cellules `Res 11` (rayon $\sim 100\text{ m}$, $\sim 8\text{ ha}$) | Polarités de proximité quotidienne immédiate (`nms_n1_retail_daily`, `nms_n1_transit_hub_surface`, `ISO 25`). |
| **Niveau 2** | `LEVEL_2_RES10_RING3` | `h3_res = 10` | `ring_k = 3`, `nms_k = 3` | Disque de $37$ cellules `Res 10` (rayon $\sim 250\text{ m}$, $\sim 55{,}7\text{ ha}$) | Polarités de quartier (`nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`, `ISO 25`). |
| **Niveau 3** | `LEVEL_3_RES9_RING3` | `h3_res = 9` | `ring_k = 3`, `nms_k = 3` | Disque de $37$ cellules `Res 9` (rayon $\sim 600\text{ m}$, $\sim 3{,}9\text{ km}^2$) | Cœur d'agglomération et bassin d'emploi régional (`nms_n3_urban_core_hub`, `ISO 25/38`, `INFRA 50/55`). |

### 2.2. Axe $A_2$ — Strate de Routage (`routing_stratum` `[REG-VAL-08]`)
L'Axe $A_2$ est verrouillé par l'ensemble invariant `_VALID_ROUTING_STRATA` dans `core/mixins/base_processor/mixin_relation_introspection.py` sur les 5 fichiers CSV du pont de stratification (`routing_tuples_cfg.csv`, `wide_isochrone_tuples_cfg.csv`, `wide_daas_kpis_cfg.csv`, `road_magnets_cfg.csv`, `pyramid_strata_nms_cfg.csv`) :

1. **`STRATUM_0_NON_ROUTED` (`420` tuples dans `routing_tuples_cfg.csv`, `6` classes routières locales dans `road_magnets_cfg.csv`, `9` colonnes dans `wide_daas_kpis_cfg.csv`)** :
   - Entités de contexte morphologique local (bâtiments résidentiels, voirie locale `tertiary`/`residential`/`living_street`/`pedestrian`/`unclassified`/`service`, surfaces d'eau, usages du sol passifs).
   - Invariant *Fail-Fast* : `enabled = false`, `knn_quota = 0`, `quota_group_slug = 'NONE'` dans `routing_tuples_cfg.csv` ; `362` tuples sont activés en mode **présence locale uniquement** (`emit_local_col = true`, `emit_individual_iso_cols = false`) dans `wide_isochrone_tuples_cfg.csv`.
2. **`STRATUM_0_DISCRETE_POLE` (`69` tuples dans `routing_tuples_cfg.csv`, `6` classes routières artérielles/autoroutières dans `road_magnets_cfg.csv`, `50` KPIs dans `wide_daas_kpis_cfg.csv`)** :
   - Équipements structurants routés individuellement vers leurs ancres `0D_POINT`, `1D_ENTRY` ou `2D_POLY`.
   - Invariant *Fail-Fast* : `enabled = true`, `knn_quota >= 1`, `quota_group_slug != 'NONE'`, `emit_local_col = true` et `emit_individual_iso_cols = true` pour les `69` tuples.
3. **`STRATUM_1_PROXIMITY_R11` (`35` tuples dans `routing_tuples_cfg.csv`, `2` strates dans `pyramid_strata_nms_cfg.csv`, `4` KPIs dans `wide_daas_kpis_cfg.csv`)** :
   - `33` tuples diffus de commerces alimentaires/quotidiens et d'arrêts de surface + les **`2` tuples de pôles NMS** (`nms_n1_retail_daily`, `nms_n1_transit_hub_surface`).
4. **`STRATUM_2_QUARTER_R10` (`267` tuples dans `routing_tuples_cfg.csv`, `3` strates dans `pyramid_strata_nms_cfg.csv`, `7` KPIs dans `wide_daas_kpis_cfg.csv`)** :
   - `264` tuples diffus de commerces spécialisés, restaurants, soins ambulatoires, écoles spécialisées et loisirs (`105` contribuant activement à l'élection NMS en étape `25` + `159` tuples locaux rattachés par couture diffuse en étape `52`) + les **`3` tuples de pôles NMS** (`nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`).
5. **`STRATUM_3_CATCHMENT_R9` (`22` tuples dans `routing_tuples_cfg.csv`, `1` strate dans `pyramid_strata_nms_cfg.csv`, `5` KPIs dans `wide_daas_kpis_cfg.csv`)** :
   - `21` tuples d'équipements métropolitains/institutionnels (`1` contribuant directement + `20` locaux rattachés par couture diffuse) + le **`1` tuple de pôle NMS** (`nms_n3_urban_core_hub`, agrégeant `*` toutes les masses en `Res 9`).
6. **`MACRO_GROUP_CONSOLIDATED` (Strate synthétique d'audit en Étape `52`)** :
   - Identifiant attribué dans `WideRes12TuplesMixin.generate_wide_res12_audit_report()` aux **`9` groupes `macro_feature_group`** (`feature_kind = 'MACRO_GROUP'`) qui fusionnent par union dédupliquée (`DISTINCT_ENTITY_ID`) des entités issues de `STRATUM_0_DISCRETE_POLE` et des entités diffuses `STRATUM_1..3` cousues sur leurs pôles NMS.

### 2.3. Axe $A_3$ — Groupe Fonctionnel (`quota_group_slug` & `macro_feature_group`)
L'Axe $A_3$ possède deux niveaux de granularité :

1. **Les `27` groupes de quota K-NN (`quota_group_slug` dans `routing_tuples_cfg.csv`, hors `'NONE'`)** :
   - **`21` groupes en `STRATUM_0_DISCRETE_POLE`** (`69` tuples) :
     - *5 cycles éducatifs (`23` tuples)* : `edu_creche_preschool` (`4`), `edu_kindergarten_primary` (`4`), `edu_secondary_school` (`4`), `edu_higher_university` (`6`), `edu_general_school` (`5`) ;
     - *Santé & Alimentaire (`8` tuples)* : `hospital` (`3`), `pharmacy` (`3`), `supermarket_anchor` (`2`) ;
     - *Transports Publics (`26` tuples)* : `sncb_rail` (`6`), `stop_metro` (`2`), `stop_tram_any` (`6`), `stop_bus_any` (`11`), `park_and_ride` (`1`) ;
     - *Accès Routier & Mobilité Auto (`9` tuples)* : `highway_motorway_onramp` (`1`), `highway_motorway_axis` (`1`), `highway_primary_road` (`1`), `highway_secondary_road` (`1`), `gas_station` (`4`), `ev_charging` (`1`) ;
     - *Civique & Espaces Verts (`3` tuples)* : `town_hall` (`2`), `major_park` (`1`).
   - **`2` groupes en `STRATUM_1_PROXIMITY_R11`** (`35` tuples) : `nms_n1_retail_daily` (`32`), `nms_n1_transit_hub_surface` (`3`).
   - **`3` groupes en `STRATUM_2_QUARTER_R10`** (`267` tuples) : `nms_n2_quarter_commercial` (`174`), `nms_n2_leisure_green_culture` (`55`), `nms_n2_health_care_local` (`38`).
   - **`1` groupe en `STRATUM_3_CATCHMENT_R9`** (`22` tuples) : `nms_n3_urban_core_hub` (`22`).

2. **Les `9` macro-groupes fonctionnels (`macro_feature_group` dans `wide_isochrone_tuples_cfg.csv`, `543` tuples rattachés + `270` à `'NONE'` = `813` tuples)** :
   - `macro_cat_restaurant_all` (`148` tuples), `macro_cat_quarter_commercial` (`117` tuples), `macro_cat_healthcare` (`75` tuples), `macro_cat_park` (`59` tuples), `macro_cat_education` (`54` tuples), `macro_cat_grocery` (`29` tuples), `macro_cat_public_transit` (`29` tuples), `macro_cat_urban_core` (`23` tuples), `macro_cat_highway_access` (`9` tuples).

### 2.4. Axe $A_4$ — Famille de Métriques & Ratios (`calc_rule_enum` dans `wide_daas_kpis_cfg.csv`, `75` Colonnes)
Les `75` colonnes de `res12_tt_matrix.parquet` (étape `38`) sont gouvernées par **11 familles fonctionnelles** correspondant à **13 valeurs distinctes de `calc_rule_enum`** dans `config/csv/wide_daas_kpis_cfg.csv`, matérialisées par `core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql` et `03_tt_matrix_pivot.sql` :

| # | Valeur `calc_rule_enum` | Nb Cols | Colonnes Cibles dans `res12_tt_matrix.parquet` | Formule Mathématique & SQL Exacte (`02_*.sql` / `03_*.sql`) |
| :---: | :--- | :---: | :--- | :--- |
| **1** | `SPINE_IDENTITY` | `5` | `h3_res12`, `h3_res9`, `street_fr`, `road_class`, `dist_to_parent_anchor_m` | Identité spatiale `Res 12`/`Res 9`, nom de rue FR, classe de voirie et distance euclidienne à l'ancre parente `Res 9`. |
| **2** | `KTH_NEAREST_TT_S` | `44` | `tt1_*_s` (`39` cols) et `tt2_*_s` (`5` cols : `park_walk`, `supermarket_walk`, `pharmacy_walk`, `edu_primary_walk`, `sncb_rail_auto`, `hospital_auto` — soit `38` `tt1` + `6` `tt2`) | Temps de parcours $\text{tt}_k \in \mathbb{N}$ (en secondes, `SMALLINT`) vers la $k$-ième entité distincte (`entity_idx`) la plus rapide du groupe `target_group_or_slug` dans le mode `routing_mode` (`rk = param_1` dans `tmp_tt_entity_ranked`). |
| **3** | `DELTA_TT_K_MINUS_1_S` | `2` | `delta_tt3_tt1_park_walk_s`, `delta_tt3_tt1_pharmacy_walk_s` | Écart de redondance $k=3$ vs $k=1$ : $\max\big(0,\; \text{COALESCE}(\text{tt}_3 - \text{tt}_1,\; \text{tt}_2 - \text{tt}_1,\; 0)\big)$. Mesure la perte de temps en cas d'indisponibilité de l'équipement le plus proche. |
| **4** | `STAGE20_NUISANCE_DIST` | `4` | `dist_motorway_track_m`, `dist_primary_track_m`, `dist_rail_track_m`, `dist_tram_track_m` | Distances euclidiennes `1D_TRACE` (en mètres, `DOUBLE`) issues de `ov_magnet_nuisances_res12.parquet` (`OVERTURE 50`) et `gtfs_magnet_nuisances_res12.parquet` (`ISO 15`). |
| **5** | `QUIET_ACCESS_RATIO` *(Ratio Famille 0)* | `3` | `quiet_motorway_access_ratio`, `quiet_primary_access_ratio`, `quiet_tram_access_ratio` | Compromis *Calme vs Accessibilité* croisant l'éloignement euclidien au tracé bruyant et la rapidité d'accès au point d'entrée : $$\text{ROUND}\!\left(\frac{d_{\text{nuisance\_m}}}{\max(f_{\min},\; \text{COALESCE}(\text{tt}_1, \text{fb}_s))},\; 2\right)$$ avec $f_{\min} = 30.0\text{ s}$ (`motorway`, fallback $300\text{ s}$) et $f_{\min} = 15.0\text{ s}$ (`primary` fallback $120\text{ s}$, `tram` fallback $300\text{ s}$). |
| **6** | `DISPERSION_RATIO_TT2_TT1` *(Ratio Famille 1)* | `4` | `disp_ratio_hospital_auto`, `disp_ratio_sncb_auto`, `disp_ratio_supermarket_walk`, `disp_ratio_edu_primary_walk` | Indice de monopole spatial / vulnérabilité au 1er équipement (borné à $\ge 1.0$, plancher dénominateur $30.0\text{ s}$) : $$\text{ROUND}\!\left(\max\!\left(1.0,\; \frac{\text{COALESCE}(\text{tt}_2, \text{tt}_1, 300)}{\max(30.0,\; \text{COALESCE}(\text{tt}_1, 300))}\right),\; 2\right)$$ |
| **7** | `MODAL_RATIO_A_OVER_B` *(Ratio Famille 2a)* | `4` | `modal_tc_vs_auto_n3_urban_core`, `modal_bike_vs_auto_n3_urban_core`, `modal_tc_vs_auto_sncb_rail`, `modal_tc_vs_auto_hospital` | Ratio de compétitivité intermodale Mode $A$ (`transit` ou `bicycle`) sur Mode $B$ (`auto`) : $$\text{ROUND}\!\left(\max\!\left(0.1,\; \frac{\text{COALESCE}(\text{tt}_A, 1800)}{\max(60.0,\; \text{COALESCE}(\text{tt}_{\text{auto}}, \text{tt}_A, 600))}\right),\; 2\right)$$ **Invariant `[MINEUR-04]`** : en l'absence d'offre TC (`n3_uc_tc1 IS NULL` ou `ho_tc1 IS NULL`), le numérateur bascule directement sur la pénalité plafond `1800 s` sans jamais être écrasé par `tt_auto` (évitant un faux ratio $1.00$ en zone dépourvue de TC). |
| **8** | `MODAL_COMPETITIVENESS` *(Ratio Famille 2b)* | `1` | `tc_vs_car_ratio` | Ratio régional `ROUND(COALESCE(pr.tc_vs_car_ratio, 1.0), 2)` issu des sondes multimodales `/route` de `INFRA 55` (`transit_probes_res9_cache`) jointes par `parent_res9`. |
| **9** | `BARRIER_ENCLAVE_RATIO` & `POLE_BARRIER_RATIO` *(Ratio Famille 3)* | `4` | `barrier_ratio_park_walk`, `barrier_ratio_campus_walk`, `barrier_ratio_n1_retail_walk`, `barrier_ratio_n2_quarter_walk` | Effet de coupure urbaine et d'enclavement topologique (plancher `floor_or_cap_val = 15.0 m` dans `wide_daas_kpis_cfg.csv`) : $$\text{ROUND}\!\left(\max\!\left(1.0,\; \frac{d_{\text{net\_walk\_m}}}{\max(\text{barrier\_floor\_m},\; d_{\text{euclid\_perim\_m}})}\right),\; 2\right)$$ Mesure le détour imposé par une clôture, une voie ferrée ou un canal entre la proximité à vol d'oiseau du périmètre (`dist_park_perim_m`, `dist_campus_perim_m`, `euclid_dist_m`) et l'entrée routable réelle. |
| **10** | `MEDIAN_CIRCUITY_RATIO` & `HANSEN_EXP_GRAVITY` | `2` | `circuity_walk`, `gravity_food_walk` | 1) **`circuity_walk`** : médiane du détour topologique piéton $\text{MEDIAN}\big(\min(6.0, \max(1.0, d_{\text{net}} / d_{\text{euclid}}))\big)$ sur les paires locales telles que $d_{\text{net}} > 20\text{ m}$ et $d_{\text{euclid}} \in [25\text{ m}, 600\text{ m}]$ (repli `default_circuity_walk = 1.35`).<br>2) **`gravity_food_walk`** : accessibilité gravitaire de Hansen $\sum_{e} \text{entity\_weight}_e \cdot e^{-0.0025 \cdot \text{tt}_e}$ sur `supermarket_anchor` $\cup$ `nms_n1_retail_daily` pour $\text{tt}_e \le 1200\text{ s}$ (`max_edge_tt_sec`). |
| **11** | `PYRAMID_GRAVITY_SCALE_RATIO` *(Ratio Famille 4)* | `2` | `gravity_scale_ratio_n1_n2`, `gravity_scale_ratio_n2_n3` | Ratios d'équilibre multi-échelle des scores `loco` Ring-3 calculés en étape `25` (`02_nms_election_and_origin_attach.sql`) avec plancher dénominateur `1.0` : $$\text{ratio}_{N1/N2} = \frac{S_{\text{loco}}(N1_{\text{ret}}) + S_{\text{loco}}(N1_{\text{trn}})}{\max\big(1.0,\; S_{\text{loco}}(N2_{\text{com}}) + S_{\text{loco}}(N2_{\text{hlt}}) + S_{\text{loco}}(N2_{\text{lei}})\big)}, \quad \text{ratio}_{N2/N3} = \frac{\sum S_{\text{loco}}(N2)}{\max\big(1.0,\; S_{\text{loco}}(N3_{\text{cor}})\big)}$$ |

---

## 3. Détail Exhaustif des 6 Modalités Orthogonales ($M_1 \times M_2 \times M_3 \times M_4 \times M_5 \times M_6$)

### 3.1. Modalité $M_1$ — Mode de Transport & Cinématique de Rétro-Propagation (`Res 11/9 -> Res 12`)
Le moteur opère sur 4 modes cinématiques actifs (`pedestrian`, `bicycle`, `transit`, `auto`), complétés par le pseudo-mode `local` (présence sur façade en étape `52`) et `NONE` (colonnes d'identité ou ratios inter-échelles).
En étape `37` (`core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql`), le temps de parcours total entre un aimant `origin_res12` (rattaché à `origin_res11` avec un décalage `d_orig_offset_m` et un indicateur `is_oneway_segment`) et une cible `target_res12` (décalage `d_tgt_offset_m`) est rétro-propagé selon les vitesses de `config/ini/iso_backprop_tt_edges_res12.ini` :

$$\Delta t_{\text{offset}}(m) = \text{ROUND}\!\left(\frac{d_{\text{orig\_offset\_m}} \cdot \alpha_{\text{oneway}}(m) + d_{\text{tgt\_offset\_m}}}{v_{\text{offset}}(m)}\right)$$

- **Paramètres cinématiques d'offset (`Res 11 -> Res 12`)** :
  - `pedestrian` : $v_{\text{walk}} = \texttt{offset\_walk\_speed\_mps} = 1.33\text{ m/s}$ ($\approx 4{,}8\text{ km/h}$), $\alpha_{\text{oneway}} = 1.0$ ;
  - `bicycle` : $v_{\text{bike}} = \texttt{offset\_bike\_speed\_mps} = 4.50\text{ m/s}$ ($\approx 16{,}2\text{ km/h}$), $\alpha_{\text{oneway}} = 1.0$ ;
  - `auto` : $v_{\text{auto}} = \texttt{offset\_auto\_speed\_mps} = 9.70\text{ m/s}$ ($\approx 34{,}9\text{ km/h}$), avec pénalité de sens unique $\alpha_{\text{oneway}}(\text{auto}) = \texttt{oneway\_detour\_factor} = 1.35$ lorsque `is_oneway_segment = TRUE`.
- **Synthèse analytique du mode `transit` (`TC`)** :
  Pour toute cible desservie en transport public, le temps `transit` combine la marche jusqu'à l'arrêt de tram/métro/rail ou de bus le plus proche (`tmp_bp_origin_stop_access`), le temps d'attente `transit_wait_penalty_sec = 180 s` ($3\text{ min}$) et la vitesse commerciale sur le réseau (`transit_tram_rail_speed_mps = 6.50 m/s` $\approx 23{,}4\text{ km/h}$, `transit_bus_speed_mps = 4.80 m/s` $\approx 17{,}3\text{ km/h}$), borné supérieurement par le temps de marche directe :
  $$\text{tt}_{\text{transit}} = \min\!\Big(\text{tt}_{\text{walk}},\; t_{\text{walk}\to\text{tram}} + 180 + \frac{d_{\text{net}}}{6.50},\; t_{\text{walk}\to\text{bus}} + 180 + \frac{d_{\text{net}}}{4.80}\Big)$$

### 3.2. Modalité $M_2$ — Rang d'Ordre K-NN ($k \in \{1, 2, 3\}$ & Fenêtre `knn_quota + knn_safety_margin`)
La modalité $M_2$ intervient à deux étages :
1. **Fenêtre de sélection K-NN (`ISO 25/37`, `INFRA 50/55`)** : chaque groupe fonctionnel `quota_group_slug` retient les $K = \texttt{knn\_quota} + \texttt{knn\_safety\_margin}$ cibles les plus proches (ex. $2+1=3$ pour les écoles primaires, hôpitaux, supermarchés et gares SNCB ; $3+1=4$ pour `major_park` ; $1+1=2$ pour les pôles NMS `N1/N2/N3`).
2. **Rang d'ordre exact après déduplication `1NF` par `entity_idx` (`étape 38`, `02_tt_matrix_and_edges.sql`)** :
   $$\text{rk} = \text{ROW\_NUMBER() OVER (PARTITION BY origin\_res12, mode, cat\_key ORDER BY travel\_time\_sec ASC, network\_dist\_m ASC, entity\_idx ASC)} \le 3$$
   alimentant `tt1_*` ($\text{rk}=1$), `tt2_*` ($\text{rk}=2$), les ratios de dispersion $\text{tt}_2/\text{tt}_1$ et les écarts $\Delta(\text{tt}_3 - \text{tt}_1)$.

### 3.3. Modalité $M_3$ — Horizon Spatial (`local` sur Façade vs Isochrone Bi-Borné `<min>:<dist_m>`)
En étape `52` (`build_wide_feature_table_res12`), la modalité $M_3$ sépare physiquement deux régimes de comptage (`02_reachable_counts.sql` & `03_window_reachability.sql`) :
1. **Horizon `local` (`d = 0`, table `tmp_wide12_local_entities`)** : compte exclusivement les entités physiquement rattachées à l'aimant de façade `f.h3_res12` (`has_<slug>` dans `wide_feature_bool_res12.parquet` et `<slug>_local_count` dans `wide_feature_count_res12.parquet`).
2. **Horizon Isochrone Bi-Borné (`<slug>_<c>m_<mode>_count`, table `tmp_wide12_entity_res12_targets`)** : chaque contour `c:d` défini dans `wide_isochrone_tuples_cfg.csv` applique une **double borne conjonctive (Temps $\land$ Distance réseau)** pour interdire toute fuite irréaliste à grande vitesse sur axe routier :
   $$e.\text{travel\_time\_sec} \le c \times 60 \quad \land \quad e.\text{network\_dist\_m} \le d_{\max}$$
   - `walk_contours_min_m` : `5:400|10:800|15:1200` ($5\text{ min} \le 400\text{ m}$, $10\text{ min} \le 800\text{ m}$, $15\text{ min} \le 1\,200\text{ m}$) ;
   - `bike_contours_min_m` : `5:1500|10:3000|15:4500` (ou `10:3000|15:4500` pour `N2`, `15:5000` pour `N3`) ;
   - `tc_contours_min_m` : `15:5000|30:12000` (ou `15:5000` pour `N2`, `15:6000|30:12000` pour `N3`, `NONE` pour les tuples purement locaux) ;
   - `auto_contours_min_m` : `5:3000|10:6000|15:10000` (ou `10:5000|15:8000` pour `N2`, `10:6000|15:10000` pour `N3`).

### 3.4. Modalité $M_4$ — Pondération Gravitaire (`raw`, `aff`, `loco` & `entity_weight`)
- En étape `25` (`build_pyramid_poles_nms`), chaque cellule H3 accumule simultanément trois masses : **brute** (`w_raw = 1.0`), **socio-économique** (`w_aff = affluence_score / 50.0`) et **locomotive gravitaire** (`w_loco = gravity_weight`), exportées dans `magnet_pyramid_scores_res12.parquet` (`19` colonnes).
- Lorsqu'un pôle NMS est élu (`elected_nms_poles_res11.parquet`), il porte sa masse physique `entity_count_in_ring3` (nombre d'entités distinctes agrégées dans son disque `ring_k = 3`). Cette masse est propagée en tant que `entity_weight = GREATEST(1, entity_count_in_ring3)` :
  1. En étape `38` dans l'indice de Hansen `gravity_food_walk = SUM(entity_weight * EXP(-0.0025 * tt_sec))` ;
  2. En étape `52` dans la projection des colonnes d'isochrones individuelles des 6 pôles NMS (`SUM(t.entity_weight)` pour `nms_n1_*`, `nms_n2_*`, `nms_n3_*`, tandis que les tuples discrets et les macro-groupes utilisent `COUNT(DISTINCT t.entity_idx)`).

### 3.5. Modalité $M_5$ — Régime Morphologique (`URBAN_ABS` vs `RURAL_REL_RES8`)
Pour éviter que les seuils absolus calibrés sur l'hypercentre bruxellois (`tau_med_urban`) n'éliminent 100 % des centralités villageoises en Wallonie ou en Flandre rurale, l'étape `25` qualifie chaque bloc parent `h3_res8` par le prédicat morphologique `is_rural_block` (`02_nms_election_and_origin_attach.sql`) :
$$\text{is\_rural\_block}(b_8) \iff \big(\text{n\_orig\_r11}(b_8) \le 60\big) \;\land\; \Big(\max_{c \in b_8} \text{r3\_score\_loco}(c) < \tau_{\text{med\_urban}}\Big)$$
- Si $\text{r3\_score\_loco}(c) \ge \tau_{\text{med\_urban}}$, le pôle est élu sous le régime **`URBAN_ABS`**.
- Sinon, si $\text{is\_rural\_block}(b_8)$ est vrai, que $\text{r3\_score\_loco}(c) \ge \tau_{\text{abs\_floor}}$ et que le ratio de dominance locale $\text{r3\_score\_loco}(c) / \max(0.5, \text{mean\_loco\_res8}(b_8)) \ge 2.0$ (`rel_res8_ratio`), le pôle est élu sous le régime **`RURAL_REL_RES8`**.

### 3.6. Modalité $M_6$ — Nature Sémantique, Typage Arrow/Parquet & Invariant de Monotonie
Chaque cellule active de l'Hypercube est matérialisée avec un typage binaire strict contrôlé par `ParquetContractValidator` (`[GLOBAL-ARC-36]`, `[GLOBAL-ARC-37]`) :
- **`BOOLEAN` (`bool`)** : présence/accessibilité binaire (`has_<slug>`, `has_<slug>_<c>m_<mode>` dans `wide_feature_bool_res12.parquet`, dérivée en Zero-Copy NumPy via `cnt_vec > 0`) ;
- **`INTEGER` (`count`)** : cardinalité d'entités distinctes (`<slug>_local_count`, `<slug>_<c>m_<mode>_count` dans `wide_feature_count_res12.parquet`) soumise à l'**invariant strict de monotonie croissante** vérifié par `PROBE_ISOCHRONE_MONOTONICITY` :
  $$\forall x \in \Omega_{\text{Res12}}, \;\forall m \in M_1, \quad C_{5\text{m}}(x, m) \le C_{10\text{m}}(x, m) \le C_{15\text{m}}(x, m) \le C_{30\text{m}}(x, m)$$
- **`SMALLINT` (`tt`)** : temps de parcours en secondes (`travel_time_sec`, `tt1_*_s`, `tt2_*_s`, `delta_tt3_tt1_*_s` $\in [0, 32\,000]$) ;
- **`DOUBLE` (`dist` / `ratio` / `score`)** : distances euclidiennes en mètres (`dist_*_m` en `EPSG:3035`), scores pyramidaux Ring-3 (`score_n1_*`, `score_n2_*`, `score_n3_*`), indice de Hansen et ratios adimensionnels arrondis à 2 ou 3 décimales.
