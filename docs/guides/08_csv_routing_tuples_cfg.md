# docs/guides/08_csv_routing_tuples_cfg.md
# VERSION ID: 03

# Guide 08 — Anatomie Exhaustive de `config/csv/routing_tuples_cfg.csv` (`795` Tuples, `23` Colonnes)

Ce guide documente l'intégralité du contrat paramétrique **`config/csv/routing_tuples_cfg.csv`** (`# VERSION ID: 09`), qui pilote la stratification multi-échelle (`[REG-VAL-08]`), l'extraction des ancres de routage `0D/1D/2D` (`[REG-VAL-05]`, `[REG-VAL-06]`), la sélection K-NN anti-shadowing par groupe fonctionnel (`[REG-VAL-07]`), le routage macro régional `Res 9` et la rétro-propagation cinématique `Res 11/9 -> Res 12`.

---

## 1. Identité & Règles Métier de `routing_tuples_cfg.csv`

### 1.1. Fiche d'Identité SSOT
- **Chemin SSOT** : `config/csv/routing_tuples_cfg.csv` (`# VERSION ID: 09`).
- **Dimensions physiques** : `826` lignes physiques = `2` lignes d'en-tête (`# config/csv/routing_tuples_cfg.csv` + `# VERSION ID: 09`) + `28` lignes de dictionnaire documentaire `# [BUSINESS RULES & ENUMS DICTIONARY]` + `1` ligne d'en-tête CSV + **`795` lignes de données** $\times$ **`23` colonnes** (`col[0]` à `col[22]`).
- **Clé primaire (`col[0]`)** : `tuple_slug` (`795` identifiants uniques déterministes construits par `<role_prefix>_<primary_cat>__<secondary_cat>` pour `BUILDING`/`LAND_USE`/`POI`/`TRANSIT_STOP`, `highway_<class>_<kind>` pour `HIGHWAY_ACCESS`, `route_<mode>_track` pour `TRANSIT_ROUTE`, et `nms_n<1..3>_<slug>` pour `NMS_POLE`).
- **Clés `.ini` associées (`8` fichiers `.ini`)** :
  - `build_pyramid_poles_nms.routing_tuples_cfg_csv` (`config/ini/build_pyramid_poles_nms.ini`)
  - `prep_targets_0d_point.routing_tuples_cfg_csv` (`config/ini/prep_targets_0d_point.ini`)
  - `prep_targets_1d_line.routing_tuples_cfg_csv` (`config/ini/prep_targets_1d_line.ini`)
  - `prep_targets_2d_single_street.routing_tuples_cfg_csv` (`config/ini/prep_targets_2d_single_street.ini`)
  - `prep_targets_2d_multi_street.routing_tuples_cfg_csv` (`config/ini/prep_targets_2d_multi_street.ini`)
  - `route_valhalla_sparse_res11.routing_tuples_cfg_csv` (`config/ini/route_valhalla_sparse_res11.ini`)
  - `probe_regional_macro_routes.routing_tuples_cfg_csv` (`config/ini/probe_regional_macro_routes.ini`)
  - `backprop_tt_edges_res12.routing_tuples_cfg_csv` (`config/ini/backprop_tt_edges_res12.ini`)
- **Étapes DAG consommatrices (`10` étapes sur `20`)** :
  1. `build_pyramid_poles_nms` (étape `25`) : filtre `routing_stratum != 'STRATUM_0_NON_ROUTED'` et rattache chaque entité de `super_magnet_features.parquet` à son `quota_group_slug` pour le calcul des scores `Ring-3` (`01_local_masses_and_ring3_scores.sql`) ;
  2. `prep_targets_0d_point` (étape `31`) : extrait les cibles ponctuelles `0D_POINT` (`knn_quota > 0`) et injecte les `6` centroïdes élus `NMS_POLE` (`01_targets_0d_and_hygiene.sql`) ;
  3. `prep_targets_1d_line` (étape `32`) : extrait les `4` cibles d'accès routier linéaire `1D_ENTRY` (`ONRAMP_JUNCTION_RES11` et `TRUE_INTERSECTION_RES11`) ;
  4. `prep_targets_2d_single_street` (étape `33`) : extrait les ancres de polygones `2D_POLY` bordés par $1$ seule rue selon `entry_strategy`, `s1_facade_tiers`, `area_overflow_m2` et `overflow_target_res` ;
  5. `prep_targets_2d_multi_street` (étape `34`) : extrait les ancres de polygones `2D_POLY` bordés par $\ge 2$ rues selon `sn_perim_tiers` ;
  6. `route_valhalla_sparse_res11` (étape `35`) : mutualise les cibles `31..34` par `quota_group_slug`, applique la sélection K-NN pré-Valhalla à hauteur de `knn_quota + knn_safety_margin`, court-circuite les paires colocalisées $d=0$ et filtre les arêtes post-Valhalla selon `walk_s_m`, `bike_s_m`, `tc_s_m`, `auto_s_m` et `knn_quota` ;
  7. `probe_regional_macro_routes` (étape `36`) : route les ancres représentatives `parent_res9` vers les `12` tuples actifs portant `is_macro_regional_target = true` et `knn_quota > 0` ;
  8. `backprop_tt_edges_res12` (étape `37`) : rétro-propage les temps de parcours `Res 11/9 -> Res 12`, identifie les arrêts de transport public (`stop_stib__stop_tram`, `stop_stib__stop_metro`, `stop_sncb__stop_rail`, `lu_transportation__railway` vs `stop_*__stop_bus`) et synthétise le mode analytique `transit` ;
  9. `compute_tt_matrix_res12` (étape `38`) : joint les temps de parcours dédupliqués par `quota_group_slug` pour pivoter les `75` KPIs de centralité DaaS ;
  10. `build_wide_feature_table_res12` (étape `52`) : vérifie la bijection `1:1` avec `wide_isochrone_tuples_cfg.csv`, propage l'extinction des modes `0:0` vers `OFF` et rattache les tuples diffus `STRATUM_1..3` aux pôles NMS élus.

### 1.2. Ventilation Exacte des `795` Tuples sur les 5 Strates Canoniques (`_VALID_ROUTING_STRATA`)

| Strate `routing_stratum` | Total Tuples | `enabled = true` | `enabled = false` | `knn_quota >= 1` | `knn_quota = 0` | Ventilation `geom_family` $\times$ `entry_strategy` |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`STRATUM_0_DISCRETE_POLE`** | **`51`** | `51` | `0` | `51` | `0` | `26` `0D_POINT` (`SNAP_MAGNET_RES11`), `4` `1D_ENTRY` (`2` `ONRAMP_JUNCTION_RES11` + `2` `TRUE_INTERSECTION_RES11`), `21` `2D_POLY` (`19` `ADDR_OR_FACADE` + `1` `PATH_CROSSING_OR_FACADE` + `1` `TERMINAL_BLD_ONLY`). |
| **`STRATUM_1_PROXIMITY_R11`** | **`35`** | `33` | `2` | `2` (`NMS_POLE`) | `33` | `35` `0D_POINT` (`SNAP_MAGNET_RES11`) : `31` POIs alimentaires/quotidiens actifs (`knn_quota = 0`), `2` pôles NMS (`nms_n1_retail_daily`, `nms_n1_transit_hub_surface` à `knn_quota = 1`) et `2` POIs d'arrêts bus De Lijn/TEC redondants (`enabled = false`). |
| **`STRATUM_2_QUARTER_R10`** | **`267`** | `108` | `159` | `3` (`NMS_POLE`) | `264` | `247` `0D_POINT` (`SNAP_MAGNET_RES11` : `98` POIs actifs, `3` pôles NMS `nms_n2_*` à `knn_quota = 1`, `146` POIs à `enabled = false`), `19` `2D_POLY` (`12` `ADDR_OR_FACADE` + `7` `PATH_CROSSING_OR_FACADE`), `1` `LOCAL_ONLY` (`bld_transportation__parking`). |
| **`STRATUM_3_CATCHMENT_R9`** | **`22`** | `2` | `20` | `1` (`NMS_POLE`) | `21` | `13` `0D_POINT` (`SNAP_MAGNET_RES11` : `1` pôle `nms_n3_urban_core_hub` actif à `knn_quota = 1` + `12` POIs à `enabled = false`), `9` `2D_POLY` (`6` `ADDR_OR_FACADE` + `2` `PATH_CROSSING_OR_FACADE` dont `lu_recreation__stadium` actif + `1` `TERMINAL_BLD_ONLY`). |
| **`STRATUM_0_NON_ROUTED`** | **`420`** | `0` | `420` | `0` | `420` | `401` `LOCAL_ONLY` (`NONE`), `17` `DROP` (`NONE`), `2` `1D_TRACE` (`NONE` : `route_tram_track` & `route_rail_track`). Tous portent `quota_group_slug = 'NONE'`. |
| **TOTAL** | **`795`** | **`194`** | **`601`** | **`57`** | **`738`** | `402` `LOCAL_ONLY`, `321` `0D_POINT`, `49` `2D_POLY`, `17` `DROP`, `4` `1D_ENTRY`, `2` `1D_TRACE`. |

### 1.3. Mutualisation en `27` `quota_group_slug` Actifs & Théorie de l'Anti-Shadowing (`knn_quota` vs `knn_safety_margin` `[REG-VAL-07]`, `[REG-VAL-08]`)
Le routage K-NN n'opère **ni** au grain atomique du `tuple_slug` (qui multiplierait inutilement les requêtes Valhalla entre un bâtiment `bld_medical__pharmacy_and_drug_store` et un POI `poi_pharmacy_and_drug_store__pharmacy` désignant la même pharmacie), **ni** toutes catégories confondues (où une grappe dense d'arrêts de bus ou de commerces saturerait un plafond global et masquerait l'hôpital ou la gare SNCB) :
1. **Mutualisation fonctionnelle par `quota_group_slug`** : les `375` tuples routables sont regroupés en **`27` groupes fonctionnels disjoints** (`21` groupes discrets en `STRATUM_0_DISCRETE_POLE` + `6` groupes pyramidaux `nms_n1..n3`).
2. **Sélection K-NN pré-déduplication Anti-Shadowing (`core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql:88-105`)** : pour chaque bloc `block_res8` et chaque mode éligible (`elig_walk`, `elig_bike`, `elig_auto`), la CTE `knn_per_group` trie les ancres `target_res11` par distance euclidienne quadratique minimale $d_2 = \Delta x^2 + \Delta y^2$ **à l'intérieur de chaque `quota_group_slug` indépendamment** (`PARTITION BY block_res8, quota_group_slug ORDER BY min_d2 ASC, target_res11 ASC`) et retient les **`K = knn_quota + knn_safety_margin`** candidats de chaque groupe *avant* de dédupliquer les cellules `target_res11` distinctes à envoyer à l'API `/sources_to_targets`.
3. **Séparation entre `knn_safety_margin` (pré-Valhalla) et `knn_quota` (post-Valhalla)** :
   - **Pré-Valhalla (`knn_quota + knn_safety_margin`)** : la marge `knn_safety_margin` ($\in \{0, 1\}$) injecte une cible candidate supplémentaire dans la matrice HTTP Valhalla afin d'absorber les effets de coupure topologique (canal, faisceau ferroviaire, sens unique) où la $3^{\text{e}}$ cible à vol d'oiseau s'avère être la $2^{\text{e}}$ plus rapide par le réseau routier réel ;
   - **Post-Valhalla (`core/sql/route_valhalla_sparse_res11/02_finalize_sparse_edges.sql:45-58`)** : après réception des temps de parcours réels `travel_time_sec`, la CTE `target_eval` reclasse les cibles atteintes par `ROW_NUMBER() OVER (PARTITION BY origin_res11, mode, quota_group_slug ORDER BY travel_time_sec ASC, network_dist_m ASC, target_res11 ASC) AS tuple_rk` et conserve toute arête vérifiant `travel_time_sec <= tuple_mode_max_s OR tuple_rk <= knn_quota`.

### 1.4. Cibles Macro Régionales (`is_macro_regional_target = true`, `13` Tuples)
En étape `36` (`probe_regional_macro_routes`, `core/sql/probe_regional_macro_routes/01_macro_parents_and_targets.sql:35-56`), le routage régional longue distance depuis l'ancre représentative `origin_res11` de chaque cellule `parent_res9` filtre `LOWER(TRIM(cfg.is_macro_regional_target)) = 'true' AND CAST(cfg.knn_quota AS INTEGER) > 0` et normalise la catégorie macro via `REPLACE(REPLACE(TRIM(cfg.quota_group_slug), 'highway_motorway_axis', 'motorway_onramp'), 'highway_', '') AS macro_cat` :

| # | `tuple_slug` | `entity_role` | `routing_stratum` | `quota_group_slug` | `macro_cat` (Étape `36`) | `knn_quota` + `margin` | Routé en Étape `36` |
| :---: | :--- | :---: | :--- | :--- | :--- | :---: | :---: |
| `01` | `stop_sncb__stop_rail` | `TRANSIT_STOP` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `02` | `lu_transportation__railway` | `LAND_USE` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `03` | `highway_motorway_onramp` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_motorway_onramp` | `motorway_onramp` | `1 + 1` | Oui (`knn_quota = 1`) |
| `04` | `highway_motorway_axis` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_motorway_axis` | `motorway_onramp` | `1 + 0` | Oui (`knn_quota = 1`) |
| `05` | `highway_primary_road` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_primary_road` | `primary_road` | `2 + 0` | Oui (`knn_quota = 2`) |
| `06` | `highway_secondary_road` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_secondary_road` | `secondary_road` | `1 + 0` | Oui (`knn_quota = 1`) |
| `07` | `lu_medical__hospital` | `LAND_USE` | `STRATUM_0_DISCRETE_POLE` | `hospital` | `hospital` | `2 + 1` | Oui (`knn_quota = 2`) |
| `08` | `bld_medical__hospital` | `BUILDING` | `STRATUM_0_DISCRETE_POLE` | `hospital` | `hospital` | `2 + 1` | Oui (`knn_quota = 2`) |
| `09` | `poi_hospital__hospital` | `POI` | `STRATUM_0_DISCRETE_POLE` | `hospital` | `hospital` | `2 + 1` | Oui (`knn_quota = 2`) |
| `10` | `poi_government_office__government_office` | `POI` | `STRATUM_0_DISCRETE_POLE` | `town_hall` | `town_hall` | `1 + 1` | Oui (`knn_quota = 1`) |
| `11` | `poi_government_office__town_hall` | `POI` | `STRATUM_0_DISCRETE_POLE` | `town_hall` | `town_hall` | `1 + 1` | Oui (`knn_quota = 1`) |
| `12` | `nms_n3_urban_core_hub` | `NMS_POLE` | `STRATUM_3_CATCHMENT_R9` | `nms_n3_urban_core_hub` | `nms_n3_urban_core_hub` | `1 + 1` | Oui (`knn_quota = 1`) |
| `13` | `lu_recreation__stadium` | `LAND_USE` | `STRATUM_3_CATCHMENT_R9` | `nms_n3_urban_core_hub` | `nms_n3_urban_core_hub` | `0 + 0` | Non (`knn_quota = 0`, agrégé via pôle `nms_n3`) |

### 1.5. Garde-Fous *Fail-Fast* (`[REG-VAL-08]`, `[GLOBAL-ARC-25]`, `[GLOBAL-ARC-30]`)
1. **`RelationIntrospectionMixin._validate_routing_stratum_csv()`** (`core/mixins/base_processor/mixin_relation_introspection.py:82-102`) : à chaque appel de `load_cfg_csv_to_temp_table()`, vérifie sur les `795` lignes que :
   - `routing_stratum` $\in$ `_VALID_ROUTING_STRATA` ;
   - Tout tuple `STRATUM_0_DISCRETE_POLE` possède `enabled = true`, `knn_quota >= 1` et `quota_group_slug != 'NONE'` ;
   - Tout tuple `STRATUM_0_NON_ROUTED` possède `enabled = false`, `knn_quota == 0` et `quota_group_slug == 'NONE'` ;
   - Tout tuple ayant `entity_role != 'NMS_POLE'` et `knn_quota > 0` appartient obligatoirement à `STRATUM_0_DISCRETE_POLE` avec `enabled = true`.
2. **`WideRes12TuplesMixin.get_wide_isochrone_tuples_cfg()`** (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py:39-50`) : vérifie la bijection `1:1` des `795` `tuple_slug` et de leurs `routing_stratum` avec `wide_isochrone_tuples_cfg.csv`.
3. **`ExceptionAndSignatureAuditorMixin.collect_traceability_graph_issues()`** (`tools/mixins/audit_workspace/mixin_exception_sig_auditor.py`) : vérifie statiquement lors de `make check-q` que chacun des `5` modules `code_entrypoint` référencés dans `col[22]` existe physiquement sur le disque.

---

## 2. Dictionnaire Exhaustif des 23 Colonnes & Énumérations de `routing_tuples_cfg.csv`

| `col` | Nom de Colonne | Type Logique | Nb Valeurs Distinctes | Distribution Exhaustive des Valeurs & Occurrences Exactes (sur `795` lignes) | Rôle Métier & Consommation SQL |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `tuple_slug` | `VARCHAR` (PK) | `795` | `795` clés uniques : `561` `poi_*`, `175` `bld_*`, `41` `lu_*`, `6` `stop_*`, `6` `nms_n*`, `4` `highway_*`, `2` `route_*`. | Clé primaire de jointure avec `super_magnet_features.tuple_slug` (`étapes 19, 25, 31, 33, 34, 52`) et `wide_isochrone_tuples_cfg.csv`. |
| `col[1]` | `entity_role` | `VARCHAR` | `7` | `POI` (`561`), `BUILDING` (`175`), `LAND_USE` (`41`), `TRANSIT_STOP` (`6`), `NMS_POLE` (`6`), `HIGHWAY_ACCESS` (`4`), `TRANSIT_ROUTE` (`2`). | Discriminant géométrique et sémantique principal (`01_targets_0d_and_hygiene.sql`, `01_poly_perimeter_candidates.sql`). |
| `col[2]` | `primary_cat` | `VARCHAR` | `106` | `restaurant` (`98`), `commercial` (`50`), `entertainment` (`31`), `hardware_home_and_garden_store` (`28`), `education` (`25`), `sport_or_fitness_facility` (`25`), `specialized_health_care` (`25`), `fashion_and_apparel_store` (`24`), `civic` (`23`), `personal_or_beauty_service` (`21`), `professional_service` (`21`), `food_and_beverage_store` (`21`), `financial_service` (`21`), `religious` (`19`), `casual_eatery` (`19`), `residential` (`18`), `bar` (`17`), `specialty_school` (`16`), `corporate_or_business_office` (`15`), `medical` (`14`), `wellness_service` (`13`), `behavioral_or_mental_health_clinic` (`13`), `museum` (`11`), `green_space_unnamed` (`10`), `sporting_goods_store` (`10`), `real_estate_service` (`9`), `transportation` (`8`), `dental_clinic` (`8`), `christian_place_of_worship` (`7`), `sport_or_recreation_club` (`7`), `stadium_arena` (`7`), `park` (`6`), `family_service` (`6`), `electronics_store` (`6`), `pyramid_nms` (`6`), `recreation` (`5`), `place_of_learning` (`5`), `diagnostics_imaging_or_lab_service` (`5`), `lodging` (`5`), `sport_court` (`5`), `STIB` (`4`), `protected` (`4`), `physical_medicine_and_rehabilitation` (`4`), `fitness_studio` (`4`), `sport_field` (`4`), `vision_or_eye_care_clinic` (`4`), `personal_care_and_beauty_store` (`4`), `bank_or_credit_union` (`3`), `government_office` (`3`), `college_university` (`3`), `primary_care_or_general_clinic` (`3`), `SNCB` (`2`), `motorway` (`2`), `pedestrian` (`2`), `cemetery` (`2`), `industrial` (`2`), `cafe` (`2`), `pharmacy_and_drug_store` (`2`), `gas_station` (`2`), `public_transit_facility_or_service` (`2`), `campus_building` (`2`), `swimming_pool` (`2`), `garden` (`2`), `pediatric_clinic` (`2`), `educational_facility` (`2`), `coffee_shop` (`2`), `movie_theater` (`2`), `fueling_station` (`2`), et `38` catégories à `1` occurrence (`De Lijn`, `TEC`, `primary`, `secondary`, `unclassified`, `parking`, `hotel`, `hospital`, `fast_food_restaurant`, `gym`, `art_gallery`, `elementary_school`, `outpatient_care_facility`, `convenience_store`, `public_plaza`, `library`, `train_station`, `cultural_center`, `sports_and_recreation`, `health_care`, `theatre_venue`, `shipping_or_delivery_service`, `community_center`, `high_school`, `muslim_place_of_worship`, `preschool`, `playground`, `middle_school`, `nature_reserve`, `jewish_place_of_worship`, `books_music_and_video_store`, `ev_charging_station`, `atm`, `discount_store`, `shopping_mall`, `parking_garage`, `department_store`, `park_and_ride`). | Dimension sémantique primaire `dim1` (`basic_category` Overture pour `POI`, `subtype` pour `BUILDING`/`LAND_USE`, opérateur GTFS pour `TRANSIT_*`, classe routière pour `HIGHWAY_ACCESS`, `pyramid_nms` pour `NMS_POLE`). |
| `col[3]` | `secondary_cat` | `VARCHAR` | `655` | `655` sous-catégories distinctes (`stop_bus`, `stop_tram`, `stop_metro`, `stop_rail`, `onramp`, `axis`, `road`, `retail_daily`, `transit_hub_surface`, `quarter_commercial`, `health_care_local`, `leisure_green_culture`, `urban_core_hub`, et les taxonomies `categories.primary` / `class` Overture). | Dimension sémantique secondaire `dim2` permettant le ciblage bi-niveau (`[REG-FLT-SEM-01]`). |
| `col[4]` | `routing_stratum` | `VARCHAR` | `5` | `STRATUM_0_NON_ROUTED` (`420`), `STRATUM_2_QUARTER_R10` (`267`), `STRATUM_0_DISCRETE_POLE` (`51`), `STRATUM_1_PROXIMITY_R11` (`35`), `STRATUM_3_CATCHMENT_R9` (`22`). | Pont de stratification inter-CSV (`[REG-VAL-08]`) gouvernant l'éligibilité au routage K-NN vs agrégation pyramidale NMS. |
| `col[5]` | `quota_group_slug` | `VARCHAR` | `28` | `NONE` (`420`), `nms_n2_quarter_commercial` (`174`), `nms_n2_leisure_green_culture` (`55`), `nms_n2_health_care_local` (`38`), `nms_n1_retail_daily` (`32`), `nms_n3_urban_core_hub` (`22`), `edu_higher_university` (`6`), `edu_general_school` (`5`), `edu_creche_preschool` (`4`), `edu_kindergarten_primary` (`4`), `edu_secondary_school` (`4`), `gas_station` (`4`), `stop_bus_any` (`3`), `hospital` (`3`), `pharmacy` (`3`), `nms_n1_transit_hub_surface` (`3`), `sncb_rail` (`2`), `supermarket_anchor` (`2`), `town_hall` (`2`), `stop_tram_any` (`1`), `stop_metro` (`1`), `highway_motorway_onramp` (`1`), `highway_motorway_axis` (`1`), `highway_primary_road` (`1`), `highway_secondary_road` (`1`), `major_park` (`1`), `ev_charging` (`1`), `park_and_ride` (`1`). | Clé de mutualisation K-NN (`étapes 25, 35, 36, 37, 38`). Partitionne les `375` tuples routables en `27` groupes fonctionnels. |
| `col[6]` | `geom_family` | `VARCHAR` | `6` | `LOCAL_ONLY` (`402`), `0D_POINT` (`321`), `2D_POLY` (`49`), `DROP` (`17`), `1D_ENTRY` (`4`), `1D_TRACE` (`2`). | Oriente chaque tuple vers l'exécuteur de préparation `31` (`0D_POINT`), `32` (`1D_ENTRY`), `33/34` (`2D_POLY`), `20` (`1D_TRACE`), `21` (`LOCAL_ONLY`) ou l'exclusion (`DROP`). |
| `col[7]` | `entry_strategy` | `VARCHAR` | `7` | `NONE` (`421`), `SNAP_MAGNET_RES11` (`321`), `ADDR_OR_FACADE` (`37`), `PATH_CROSSING_OR_FACADE` (`10`), `ONRAMP_JUNCTION_RES11` (`2`), `TRUE_INTERSECTION_RES11` (`2`), `TERMINAL_BLD_ONLY` (`2`). | Algorithme de sélection des points d'accès routiers `Res 11` (`étapes 31..34`). |
| `col[8]` | `compute_perim_dist` | `BOOLEAN` | `2` | `false` (`770`), `true` (`25`). | Active la mesure de distance euclidienne au périmètre/tracé en étape `20` (`compute_local_nuisances_res12`). |
| `col[9]` | `base_target_res` | `INTEGER` | `2` | `12` (`421` : les `420` `STRATUM_0_NON_ROUTED` + `bld_transportation__parking`), `11` (`374` : tous les tuples `0D_POINT`, `1D_ENTRY` et `2D_POLY`). | Résolution H3 nominale des ancres de routage (`11` pour Valhalla, `12` pour présence locale). |
| `col[10]` | `s1_facade_tiers` | `VARCHAR` | `2` | `NONE` (`746`), `1-3:1@11\|4-10:2@11\|11+:2@10` (`49` : exactement les `49` tuples `2D_POLY`). | Paliers d'échantillonnage `R1/R2/R3` des polygones `2D_POLY` bordés par une seule rue (étape `33` `02_single_street_tiers.sql`). |
| `col[11]` | `sn_perim_tiers` | `VARCHAR` | `2` | `NONE` (`746`), `1-3:1@11\|4-10:3@11\|11+:ALL@10` (`49` : exactement les `49` tuples `2D_POLY`). | Paliers d'échantillonnage `R1/R2/R3` des polygones `2D_POLY` bordés par plusieurs rues (étape `34` `02_multi_street_tiers.sql`). |
| `col[12]` | `area_overflow_m2` | `INTEGER` | `2` | `0` (`746`), `10000` (`49` : les `49` tuples `2D_POLY`). | Seuil de surface ($10\,000\text{ m}^2 = 1\text{ ha}$) au-delà duquel un polygone `2D_POLY` bascule d'office dans le palier `R3` (`11+`). |
| `col[13]` | `overflow_target_res` | `INTEGER` | `3` | `12` (`421`), `11` (`325` : `321` `0D_POINT` + `4` `1D_ENTRY`), `10` (`49` : les `49` `2D_POLY`). | Résolution H3 de sous-échantillonnage (`10`) appliquée aux grands polygones en palier `R3` (`11+`). |
| `col[14]` | `walk_s_m` | `VARCHAR` | `3` | `0:0` (`430`), `900:1200` (`360`), `600:800` (`5` : les `3` `stop_*__stop_bus`, `poi_ev_charging_station__ev_charging_station`, `poi_park_and_ride__park_and_ride`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `pedestrian` (`0:0` désactive le mode). |
| `col[15]` | `bike_s_m` | `VARCHAR` | `5` | `0:0` (`433`), `600:2500` (`348`), `900:3500` (`9` : `stop_sncb__stop_rail`, `lu_transportation__railway`, `2` `town_hall`, `poi_park_and_ride__park_and_ride`, `3` `nms_n2_*`, `poi_train_station__train_station`), `900:4000` (`4` : `3` `hospital` + `bld_transportation__train_station`), `1200:5000` (`1` : `nms_n3_urban_core_hub`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `bicycle`. |
| `col[16]` | `tc_s_m` | `VARCHAR` | `6` | `0:0` (`437`), `900:3500` (`286`), `1200:4500` (`58`), `1800:8000` (`10` : `2` `sncb_rail`, `3` `hospital`, `2` `town_hall`, `park_and_ride`, `2` `train_station` désactivés), `1200:5000` (`3` : les `3` `nms_n2_*`), `1800:10000` (`1` : `nms_n3_urban_core_hub`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `transit` (active aussi `elig_walk` si `tc_max_s > 0`). |
| `col[17]` | `auto_s_m` | `VARCHAR` | `8` | `0:0` (`428`), `600:3500` (`286`), `600:4500` (`59`), `900:6000` (`6` : `2` `sncb_rail`, `2` `town_hall`, `highway_secondary_road`, `poi_train_station`), `900:8000` (`6` : `3` `hospital`, `highway_primary_road`, `park_and_ride`, `bld_transportation__train_station`), `600:6000` (`4` : les `4` `gas_station`), `900:10000` (`3` : `highway_motorway_onramp`, `highway_motorway_axis`, `nms_n3_urban_core_hub`), `600:5000` (`3` : les `3` `nms_n2_*`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `auto`. |
| `col[18]` | `knn_quota` | `INTEGER` | `4` | `0` (`738`), `2` (`33`), `1` (`23`), `3` (`1` : exclusivement `lu_park__park`). | Nombre minimal de cibles K-NN retenues post-Valhalla par `quota_group_slug` (`> 0` sur exactement `57` tuples = `51` `STRATUM_0_DISCRETE_POLE` + `6` `NMS_POLE`). |
| `col[19]` | `knn_safety_margin` | `INTEGER` | `2` | `0` (`769`), `1` (`26` : `21` tuples `STRATUM_0_DISCRETE_POLE` + `5` tuples `NMS_POLE` hors `nms_n1_transit_hub_surface`). | Marge additive pré-Valhalla plafonnée en étape `35` par `LEAST(knn_safety_margin, valhalla_fetch_margin_cap)` ($K = \texttt{knn\_quota} + \min(\texttt{knn\_safety\_margin}, \texttt{cap})$) absorbant les détours routiers (seuls les candidats de marge `rk > knn_quota` sont élagués par le pré-filtre isochrone Stage 35 ; exemption absolue `rk <= knn_quota`). |
| `col[20]` | `is_macro_regional_target` | `BOOLEAN` | `2` | `false` (`782`), `true` (`13`). | Active le routage macro régional depuis les ancres parentes `Res 9` en étape `36` (si `knn_quota > 0`). |
| `col[21]` | `enabled` | `BOOLEAN` | `2` | `false` (`601`), `true` (`194` : `51` `STRATUM_0_DISCRETE_POLE` + `33` `STRATUM_1` + `108` `STRATUM_2` + `2` `STRATUM_3`). | Active le tuple dans l'agrégation pyramidale (étape `25`) et dans l'extraction des cibles `31..34` (si `knn_quota > 0`). |
| `col[22]` | `code_entrypoint` | `VARCHAR` | `5` | `core/logic_build_daas_index_res12.py` (`419`), `core/logic_prep_targets_0d_point.py` (`321`), `core/logic_prep_targets_2d_single_street.py` (`49`), `core/logic_prep_targets_1d_line.py` (`4`), `core/logic_compute_local_nuisances_res12.py` (`2`). | Point d'entrée Python souverain audité statiquement par `tools/audit_workspace.py`. |

### Liste Exhaustive des `25` Tuples avec `compute_perim_dist = true` (`col[8]`)
Les `25` tuples activant la mesure de distance euclidienne au périmètre/tracé se répartissent en :
- **`2` accès routiers `1D_ENTRY`** : `highway_motorway_axis`, `highway_primary_road` ;
- **`2` tracés ferroviaires/tramways `1D_TRACE`** : `route_tram_track`, `route_rail_track` ;
- **`16` polygones d'usages du sol `LAND_USE`** : `lu_park__park`, `lu_transportation__railway`, `lu_recreation__pitch`, `lu_recreation__playground`, `lu_protected__nature_reserve`, `lu_education__college`, `lu_recreation__recreation_ground`, `lu_park__dog_park`, `lu_medical__hospital`, `lu_protected__national_park`, `lu_education__university`, `lu_recreation__stadium`, `lu_protected__species_management_area`, `lu_protected__wilderness_area`, `lu_recreation__track`, `lu_park__village_green` ;
- **`5` polygones de bâtiments `BUILDING`** : `bld_industrial__industrial`, `bld_medical__hospital`, `bld_education__university`, `bld_education__college`, `bld_education__college_university`.

---

## 3. Projection de `routing_tuples_cfg.csv` dans l'Hypercube `4 Axes × 6 Modalités`

| Dimension de l'Hypercube | Colonnes de `routing_tuples_cfg.csv` | Rôle de Contrôle & Paramétrage | Cellules Forcées à Vide (`NONE` / `0:0` / `0` / `false`) |
| :--- | :--- | :--- | :--- |
| **Axe $A_1$ (`level_id`)** | `base_target_res` (`12`, `11`), `overflow_target_res` (`12`, `11`, `10`), `is_macro_regional_target` (`Res 9`) | Fixe la résolution d'ancrage cible (`Res 12` local, `Res 11` routable, `Res 10` grands polygones $\ge 1\text{ ha}$, `Res 9` macro régional). | `782` tuples ont `is_macro_regional_target = false` (exclus du niveau macro `Res 9` en étape `36`) ; `746` tuples ont `area_overflow_m2 = 0` (aucun débordement vers `Res 10`). |
| **Axe $A_2$ (`routing_stratum`)** | `routing_stratum`, `enabled` | Répartit les `795` tuples sur les `5` strates canoniques `_VALID_ROUTING_STRATA`. | `420` tuples `STRATUM_0_NON_ROUTED` sont forcés à `enabled = false`, `knn_quota = 0`, `quota_group_slug = 'NONE'`. |
| **Axe $A_3$ (`quota_group_slug`)** | `quota_group_slug` (`27` groupes actifs + `NONE`) | Agrège les tuples en `27` groupes fonctionnels K-NN pour l'anti-shadowing et l'étape `38`. | `420` tuples non routés sont forcés à `quota_group_slug = 'NONE'`. |
| **Axe $A_4$ (`calc_rule_enum`)** | `geom_family`, `entry_strategy`, `compute_perim_dist` | Alimente les temps de parcours K-NN (`tt1_*`, `tt2_*`), les distances de périmètre (`compute_perim_dist = true`) et les ratios de barrière/dispersion. | `770` tuples ont `compute_perim_dist = false` (exclus des calculs de périmètre); `17` tuples `DROP` sont totalement purgés. |
| **Modalité $M_1$ (`routing_mode`)** | `walk_s_m`, `bike_s_m`, `tc_s_m`, `auto_s_m` | Fixe les budgets cinématiques `<max_s>:<max_m>` par mode et détermine l'éligibilité `elig_walk`, `elig_bike`, `elig_auto`. | **Extinction modale sélective (`0:0`)** : `430` tuples à `walk_s_m = 0:0` (dont les `4` `highway_*`, les `4` `gas_station` et `nms_n3_urban_core_hub`) ; `433` tuples à `bike_s_m = 0:0` (dont `stop_bus_any`, `highway_*`, `gas_station`, `ev_charging`) ; `437` tuples à `tc_s_m = 0:0` (dont `stop_bus_any`, `stop_tram_any`, `stop_metro`, `nms_n1_*`, `highway_*`, `gas_station`, `ev_charging`) ; `428` tuples à `auto_s_m = 0:0` (dont `stop_bus_any`, `stop_tram_any`, `stop_metro`, `nms_n1_*`). |
| **Modalité $M_2$ (`Rang K-NN`)** | `knn_quota` (`0..3`), `knn_safety_margin` (`0..1`) | Contrôle la taille de fenêtre pré-Valhalla ($q+m \in [1, 4]$) et le filtre post-Valhalla ($\text{rk} \le q$). | **`738` tuples sur `795` (`92,8 %`) sont forcés à `knn_quota = 0` et `knn_safety_margin = 0`** (`420` `STRATUM_0_NON_ROUTED` + `318` tuples diffus `STRATUM_1..3` dont le routage est délégué aux `6` pôles `NMS_POLE`). |
| **Modalité $M_3$ (`Horizon Spatial`)** | `s1_facade_tiers`, `sn_perim_tiers`, `walk_s_m..auto_s_m` | Borne la portée maximale en secondes et en mètres de chaque arête routée. | `746` tuples non-polygonaux ont `s1_facade_tiers = 'NONE'` et `sn_perim_tiers = 'NONE'`. |
| **Modalité $M_4$ (`Pondération`)** | `enabled`, `quota_group_slug` | Sélectionne les `143` tuples actifs de `STRATUM_1..3` et les locomotives `STRATUM_0_DISCRETE_POLE` qui alimentent les masses `raw/aff/loco` en étape `25`. | `181` tuples diffus de `STRATUM_1..3` ont `enabled = false` dans `routing_tuples_cfg.csv` (exclus de l'élection NMS en étape `25` pour éviter le bruit gravitaire, mais rattachés par couture diffuse en étape `52`). |
| **Modalité $M_5$ (`Urbain/Rural`)** | `knn_quota`, `knn_safety_margin`, `is_macro_regional_target` | Assure en zone rurale belge (`BE`) un repli systématique sur les `knn_quota` équipements les plus proches même au-delà de `max_s`, complété par le routage macro `Res 9`. | Les `45` tuples discrets locaux/urbains (`is_macro_regional_target = false`) ne déclenchent aucun appel macro régional en étape `36`. |
| **Modalité $M_6$ (`Typage Physique`)** | `code_entrypoint`, `geom_family` | Mappe chaque famille géométrique vers son contrat GeoParquet typé (`targets_0d_point_res11`, `targets_1d_line_res11`, `targets_2d_*`). | Aucune table cible n'est générée pour les `420` tuples `STRATUM_0_NON_ROUTED`. |

---

## 4. Décodage de 2 Lignes Représentatives (Cas Nominaux)

### 4.1. Cas Nominal 1 — Cible Ponctuelle Multimodale Régionale (`stop_sncb__stop_rail`, ligne 37)

```csv
stop_sncb__stop_rail,TRANSIT_STOP,SNCB,stop_rail,STRATUM_0_DISCRETE_POLE,sncb_rail,0D_POINT,SNAP_MAGNET_RES11,false,11,NONE,NONE,0,11,900:1200,900:3500,1800:8000,900:6000,2,1,true,true,core/logic_prep_targets_0d_point.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0]` | `tuple_slug` | `stop_sncb__stop_rail` | Identifiant canonique des gares ferroviaires voyageurs SNCB/NMBS issues du baseline GTFS. |
| `col[1]` | `entity_role` | `TRANSIT_STOP` | Arrêt de transport public snappé sur un aimant de voirie `h3_res12` en étape `19` (`snap_max_dist_m = 50.0 m`). |
| `col[2]` | `primary_cat` | `SNCB` | Opérateur ferroviaire national belge (extrait par préfixe d'identifiant GTFS `[REG-GTFS-01]`). |
| `col[3]` | `secondary_cat` | `stop_rail` | Sous-catégorie ferroviaire distinguant le rail lourd (`stop_rail`) du métro/tram/bus. |
| `col[4]` | `routing_stratum` | `STRATUM_0_DISCRETE_POLE` | Pôle structurant discret de Niveau 0 routé individuellement. |
| `col[5]` | `quota_group_slug` | `sncb_rail` | Mutualisé avec `lu_transportation__railway` au sein du groupe fonctionnel `sncb_rail`. |
| `col[6]` | `geom_family` | `0D_POINT` | Géométrie ponctuelle traitée par l'étape `31` (`prep_targets_0d_point`). |
| `col[7]` | `entry_strategy` | `SNAP_MAGNET_RES11` | Projection sur `f_res11 = h3_to_parent_macro(f.h3_res12, 11)` avec colocalisation prioritaire sur `origins_res11`. |
| `col[8]` | `compute_perim_dist` | `false` | Non utilisé pour le bruit ferroviaire (qui est mesuré sur le tracé continu `1D_TRACE` `route_rail_track` et le polygone `lu_transportation__railway`). |
| `col[9]` | `base_target_res` | `11` | Ancre routière extraite à la résolution H3 `11`. |
| `col[10..13]` | `s1_facade_tiers` .. `overflow_target_res` | `NONE, NONE, 0, 11` | Sans objet pour une entité ponctuelle `0D_POINT` (aucun palier polygonal ni débordement `Res 10`). |
| `col[14]` | `walk_s_m` | `900:1200` | Budget piéton : $900\text{ s}$ ($15\text{ min}$) et $1\,200\text{ m}$. |
| `col[15]` | `bike_s_m` | `900:3500` | Budget cyclable étendu pour le rabattement gare : $900\text{ s}$ ($15\text{ min}$) et $3\,500\text{ m}$. |
| `col[16]` | `tc_s_m` | `1800:8000` | Budget transport en commun : $1\,800\text{ s}$ ($30\text{ min}$) et $8\,000\text{ m}$. |
| `col[17]` | `auto_s_m` | `900:6000` | Budget automobile : $900\text{ s}$ ($15\text{ min}$) et $6\,000\text{ m}$. |
| `col[18]` | `knn_quota` | `2` | Retient au moins les `2` gares SNCB les plus rapides post-Valhalla (permettant le calcul de `tt1`, `tt2` et `disp_ratio_sncb_auto`). |
| `col[19]` | `knn_safety_margin` | `1` | Interroge $2 + 1 = 3$ gares candidates pré-Valhalla par bloc `h3_res8`. |
| `col[20]` | `is_macro_regional_target` | `true` | Active le routage macro régional `Res 9` en étape `36` pour garantir la couverture des communes rurales éloignées d'une gare. |
| `col[21]` | `enabled` | `true` | Tuple actif sur toute la chaîne `25 -> 31 -> 35 -> 36 -> 37 -> 38 -> 52`. |
| `col[22]` | `code_entrypoint` | `core/logic_prep_targets_0d_point.py` | Processeur Python responsable de l'extraction de la cible en étape `31`. |

- **Trace SQL et GeoParquet de bout en bout** :
  1. **Étape `31` (`targets_0d_point_res11.parquet`)** : `01_targets_0d_and_hygiene.sql` extrait chaque gare SNCB depuis `super_magnet_features.parquet` (exemptée du filtre d'hygiène POI car `entity_role = 'TRANSIT_STOP'`), la rattache à son `target_res11` et calcule `d_tgt_offset_m`.
  2. **Étape `35` (`sparse_edges_res11.parquet`)** : `01_unify_targets_and_blocks.sql` sélectionne les $2+1=3$ ancres `sncb_rail` les plus proches par `block_res8` sur les 3 profils Valhalla (`pedestrian`, `bicycle`, `auto`), puis `02_finalize_sparse_edges.sql` filtre selon `900:1200`, `900:3500`, `900:6000` ou `tuple_rk <= 2`.
  3. **Étape `36` (`macro_edges_res9.parquet` & `transit_hub_probes_res9.parquet`)** : `01_macro_parents_and_targets.sql` route chaque représentant `parent_res9` vers les $2+1=3$ gares SNCB régionales (`macro_cat = 'sncb_rail'`). De plus, si aucun pôle `nms_n3_urban_core_hub` n'est disponible sur un petit TOI, `_resolve_dynamic_hub_coords()` (`core/logic_probe_regional_macro_routes.py`) utilise `stop_sncb__stop_rail` comme hub multimodal de repli pour les sondes `/route`.
  4. **Étape `37` (`res12_tt_edges.parquet`)** : dans `01_prepare_backprop_targets.sql:40`, `stop_sncb__stop_rail` est marqué `is_tram_rail_stop = TRUE`, alimentant `tmp_bp_origin_stop_access` (`walk_to_tram_rail_sec`) pour la synthèse du mode `transit` à vitesse commerciale $6{,}50\text{ m/s}$ (`transit_tram_rail_speed_mps = 6.5` dans `backprop_tt_edges_res12.ini` et `02_backprop_res12_edges.sql`).
  5. **Étape `38` (`res12_tt_matrix.parquet`)** : génère les 7 colonnes DaaS `tt1_sncb_rail_walk_s`, `tt1_sncb_rail_bike_s`, `tt1_sncb_rail_tc_s`, `tt1_sncb_rail_auto_s`, `tt2_sncb_rail_auto_s`, `disp_ratio_sncb_auto` et `modal_tc_vs_auto_sncb_rail`.
  6. **Étape `52` (`wide_feature_bool_res12.parquet` & `wide_feature_count_res12.parquet`)** : émet la colonne locale, les 11 colonnes d'isochrones individuelles `stop_sncb__stop_rail_*` (`min_footprint_pct_override = 0.0`) et alimente `macro_cat_public_transit`.

### 4.2. Cas Nominal 2 — Polygone `2D_POLY` à Paliers `R1/R2/R3` et Quota Maximal `3+1` (`lu_park__park`, ligne 47)

```csv
lu_park__park,LAND_USE,park,park,STRATUM_0_DISCRETE_POLE,major_park,2D_POLY,PATH_CROSSING_OR_FACADE,true,11,1-3:1@11|4-10:2@11|11+:2@10,1-3:1@11|4-10:3@11|11+:ALL@10,10000,10,900:1200,600:2500,1200:4500,600:4500,3,1,false,true,core/logic_prep_targets_2d_single_street.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..3]` | `tuple_slug` .. `secondary_cat` | `lu_park__park, LAND_USE, park, park` | Parcs publics nommés issus de `base_land_use` (les espaces verts sans nom $< 5\,000\text{ m}^2$ ayant été reclassés en `lu_green_space_unnamed__park` à `STRATUM_0_NON_ROUTED`). |
| `col[4..5]` | `routing_stratum`, `quota_group_slug` | `STRATUM_0_DISCRETE_POLE, major_park` | Unique tuple du groupe fonctionnel `major_park`. |
| `col[6..7]` | `geom_family`, `entry_strategy` | `2D_POLY, PATH_CROSSING_OR_FACADE` | Polygone `2D` privilégiant les intersections réelles entre l'enveloppe du parc et un sentier piéton (`path_crossing_max_dist_m = 5.0 m`), avec repli sur les aimants de façade adjacents (`facade_max_dist_m = 25.0 m`). |
| `col[8]` | `compute_perim_dist` | `true` | Calcule en étape `20` la distance euclidienne exacte à la clôture/bordure du parc (`dist_park_perim_m` dans `magnet_nuisances_res12.parquet`). |
| `col[9]` | `base_target_res` | `11` | Résolution d'ancrage nominale `Res 11` pour les paliers `R1` ($1..3$ cellules) et `R2` ($4..10$ cellules). |
| `col[10]` | `s1_facade_tiers` | `1-3:1@11\|4-10:2@11\|11+:2@10` | En étape `33` (`n_adjacent_streets = 1`), retient $1$ ancre `Res 11` en `R1`, $2$ ancres `Res 11` (extrêmes Z-Order) en `R2`, et $2$ ancres sous-échantillonnées par parent `Res 10` en `R3`. |
| `col[11]` | `sn_perim_tiers` | `1-3:1@11\|4-10:3@11\|11+:ALL@10` | En étape `34` (`n_adjacent_streets > 1`), retient $1$ ancre `Res 11` en `R1`, jusqu'à $3$ ancres `Res 11` réparties sur des rues distinctes en `R2`, et $1$ ancre par cellule parente `Res 10` (`ALL@10`) le long du périmètre en `R3`. |
| `col[12..13]` | `area_overflow_m2`, `overflow_target_res` | `10000, 10` | Tout parc de surface $\ge 10\,000\text{ m}^2$ ($1\text{ ha}$) bascule automatiquement en régime `R3` sous-échantillonné au grain `h3_res = 10`. |
| `col[14..17]` | `walk_s_m` .. `auto_s_m` | `900:1200, 600:2500, 1200:4500, 600:4500` | Ouverture complète des 4 modes ($15\text{ min}$ marche, $10\text{ min}$ vélo, $20\text{ min}$ TC, $10\text{ min}$ auto). |
| `col[18..19]` | `knn_quota`, `knn_safety_margin` | `3, 1` | **L'unique tuple du dépôt doté de `knn_quota = 3`** (fenêtre pré-Valhalla $3+1=4$ ancres), indispensable pour alimenter `tt1_park_walk_s`, `tt2_park_walk_s` et l'écart `delta_tt3_tt1_park_walk_s` ($k=3$ vs $k=1$). |
| `col[20..22]` | `is_macro_regional_target` .. `code_entrypoint` | `false, true, core/logic_prep_targets_2d_single_street.py` | Routage local sparse `Res 11` uniquement ; traité en tandem par les étapes `33` (single-street) et `34` (multi-street). |

- **Trace SQL et GeoParquet de bout en bout** :
  1. **Étape `20` (`magnet_nuisances_res12.parquet`)** : calcule `dist_park_perim_m` par rapport à `ST_Boundary(geom)` du polygone.
  2. **Étape `25` (`elected_nms_poles_res11.parquet`)** : grâce à `input_quota_groups_pipe = nms_n2_leisure_green_culture|major_park` dans `pyramid_strata_nms_cfg.csv`, chaque grand parc injecte sa masse locomotive dans le score `Ring-3` `Res 10` de la strate `nms_n2_leisure_green_culture`.
  3. **Étapes `33` & `34` (`targets_2d_single_street.parquet` & `targets_2d_multi_street.parquet`)** : un grand parc multi-rues (ex. Parc Brugmann ou Bois de la Cambre) génère plusieurs entrées `target_res11` autour de son périmètre (`ALL@10`), partageant toutes le même `entity_id`.
  4. **Étape `38` (`res12_tt_matrix.parquet`)** : dans `02_tt_matrix_and_edges.sql`, la CTE `entity_best` déduplique d'abord par `entity_idx` en prenant `MIN(travel_time_sec)` (l'entrée la plus rapide de chaque parc distinct), puis classe les 3 parcs distincts les plus proches (`rk = 1, 2, 3`) pour calculer `tt1_park_walk_s`, `tt2_park_walk_s`, `delta_tt3_tt1_park_walk_s`, `tt1_park_bike_s`, `tt1_park_tc_s` et le ratio d'enclavement `barrier_ratio_park_walk` (croisant `net_dist_m` vers l'entrée routable et `dist_park_perim_m` à vol d'oiseau).
  5. **Étape `52` (`wide_feature_*_res12.parquet`)** : `03_window_reachability.sql` groupe par `(r12_idx, slug_idx, entity_idx)` (`DISTINCT_ENTITY_ID`) pour qu'un parc doté de 8 entrées accessibles en moins de $10\text{ min}$ compte exactement pour **`1` parc** dans `lu_park__park_10m_walk_count` et `macro_cat_park_10m_walk_count`.

---

## 5. Décodage de 2 Lignes Ésotériques (Cas Limites / Exceptions Métier)

### 5.1. Cas Limite 1 — Polygone Ferroviaire sous Stratégie Restrictive `TERMINAL_BLD_ONLY` (`lu_transportation__railway`, ligne 50 `[REG-SUPER-02]`)

```csv
lu_transportation__railway,LAND_USE,transportation,railway,STRATUM_0_DISCRETE_POLE,sncb_rail,2D_POLY,TERMINAL_BLD_ONLY,true,11,1-3:1@11|4-10:2@11|11+:2@10,1-3:1@11|4-10:3@11|11+:ALL@10,10000,10,900:1200,900:3500,1800:8000,900:6000,2,1,true,true,core/logic_prep_targets_2d_single_street.py
```

- **Anomalie apparente** : `lu_transportation__railway` est un polygone d'occupation du sol (`LAND_USE`, `2D_POLY`) mutualisé dans le même `quota_group_slug = sncb_rail` que les points d'arrêt `stop_sncb__stop_rail`, avec `compute_perim_dist = true`, `is_macro_regional_target = true` et la stratégie ultra-restrictive `entry_strategy = TERMINAL_BLD_ONLY` (partagée uniquement avec `bld_transportation__train_station`, qui est lui-même à `enabled = false`).
- **Justification architecturale (`[REG-SUPER-02]`)** :
  1. Dans Overture Maps (`base_land_use`), les emprises `transportation / railway` ne représentent pas seulement le parvis des gares, mais d'immenses polygones continus de ballast, de faisceaux de voies et de gares de triage qui traversent les communes sur plusieurs kilomètres en longeant des dizaines de rues résidentielles fermées par des clôtures ou des talus.
  2. Si `lu_transportation__railway` utilisait `ADDR_OR_FACADE` ou `PATH_CROSSING_OR_FACADE`, **chaque rue longeant un talus de chemin de fer serait qualifiée comme une « entrée de gare SNCB »**, faussant dramatiquement `tt1_sncb_rail_walk_s` !
  3. Dans `core/sql/prep_targets_2d_single_street/01_poly_perimeter_candidates.sql:80-89` et `prep_targets_2d_multi_street/01_poly_perimeter_candidates.sql:65-73`, la branche `WHEN r.entry_strategy = 'TERMINAL_BLD_ONLY' THEN COALESCE(d.has_terminal_access, FALSE)` exige que la cellule `origin_res11` adjacente au polygone ferroviaire contienne physiquement soit un bâtiment de gare (`bld_transportation__train_station`), soit un arrêt `stop_sncb__stop_rail`, soit une porte BOSA à $\le 5\text{ m}$.
  4. Inversement, `compute_perim_dist = true` conserve l'intégralité de la frontière géométrique du polygone ferroviaire en étape `20` pour mesurer l'exposition réelle des façades riveraines à la nuisance ferroviaire, dissociant ainsi parfaitement **l'accès voyageur (filtré par `TERMINAL_BLD_ONLY`)** de **la proximité au ballast (mesurée par `compute_perim_dist = true`)**.

### 5.2. Cas Limite 2 — Couplage entre Centroïde Pyramidal `NMS_POLE` sans Marche Directe (`nms_n3_urban_core_hub`, ligne 826) et Équipement Macro Diffus à `knn_quota = 0` (`lu_recreation__stadium`, ligne 71)

```csv
nms_n3_urban_core_hub,NMS_POLE,pyramid_nms,urban_core_hub,STRATUM_3_CATCHMENT_R9,nms_n3_urban_core_hub,0D_POINT,SNAP_MAGNET_RES11,false,11,NONE,NONE,0,11,0:0,1200:5000,1800:10000,900:10000,1,1,true,true,core/logic_prep_targets_0d_point.py
lu_recreation__stadium,LAND_USE,recreation,stadium,STRATUM_3_CATCHMENT_R9,nms_n3_urban_core_hub,2D_POLY,PATH_CROSSING_OR_FACADE,true,11,1-3:1@11|4-10:2@11|11+:2@10,1-3:1@11|4-10:3@11|11+:ALL@10,10000,10,900:1200,600:2500,1200:4500,600:4500,0,0,true,true,core/logic_prep_targets_2d_single_street.py
```

- **Justification architecturale du couple `(nms_n3_urban_core_hub, lu_recreation__stadium)` en `STRATUM_3_CATCHMENT_R9`** :
  1. **Pourquoi `nms_n3_urban_core_hub` porte `walk_s_m = 0:0` mais déclenche quand même le routage Valhalla `pedestrian`** :
     - Un cœur métropolitain `LEVEL_3_RES9_RING3` ($37$ hexagones `Res 9` $\approx 3{,}9\text{ km}^2$) est une polarité régionale dont l'accès ne se mesure pas par un KPI de marche directe dans `res12_tt_matrix.parquet` (`walk_s_m = 0:0`, aucun KPI `tt1_nms_n3_urban_core_walk_s`).
     - Toutefois, `tc_s_m = 1800:10000` est strictement positif ! Dans `01_unify_targets_and_blocks.sql:33` (étape `35`) et `01_macro_parents_and_targets.sql:23` (étape `36`), le prédicat d'éligibilité piétonne s'écrit `elig_walk = (walk_max_s > 0 OR tc_max_s > 0)`. Grâce à cette disjonction, Valhalla calcule les arêtes `pedestrian` nécessaires à l'étape `37` (`02_backprop_res12_edges.sql`) pour synthétiser le temps `transit` vers le cœur d'agglomération (`tt1_nms_n3_urban_core_tc_s` et `modal_tc_vs_auto_n3_urban_core`), tout en éteignant les colonnes d'isochrones piétons en étape `52` (`walk_contours_min_m = OFF`).
  2. **Pourquoi `lu_recreation__stadium` est l'unique ligne du CSV ayant simultanément `enabled = true`, `is_macro_regional_target = true` et `knn_quota = 0`** :
     - Dans les étapes de préparation et de routage `31..36`, toutes les requêtes SQL filtrent `CAST(cfg.knn_quota AS INTEGER) > 0`. Avec `knn_quota = 0`, `lu_recreation__stadium` ne génère donc **aucune ancre routée individuelle ni aucun appel HTTP Valhalla** en étapes `33, 34, 35, 36`.
     - En revanche, son drapeau `enabled = true` l'active en étape `25` (`01_local_masses_and_ring3_scores.sql`, qui filtre uniquement `LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) != 'STRATUM_0_NON_ROUTED'`) pour injecter la masse gravitaire des grands stades dans l'élection des pôles `nms_n3_urban_core_hub`, puis en étape `52` où le stade est rattaché par couture diffuse au pôle `nms_n3_urban_core_hub` élu pour alimenter `macro_cat_park`.
