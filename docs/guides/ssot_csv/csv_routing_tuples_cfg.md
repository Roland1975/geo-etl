# docs/guides/ssot_csv/csv_routing_tuples_cfg.md

# Anatomie Exhaustive de `config/csv/routing_tuples_cfg.csv` (`813` Tuples, `24` Colonnes)

Ce guide documente l'intégralité du contrat paramétrique **`config/csv/routing_tuples_cfg.csv`**, qui pilote la stratification multi-échelle (`[REG-VAL-08]`), l'extraction des ancres de routage `0D/1D/2D` (`[REG-VAL-05]`, `[REG-VAL-06]`), la sélection K-NN anti-shadowing par groupe fonctionnel (`[REG-VAL-07]`), le routage macro régional `Res 9` et la rétro-propagation cinématique `Res 11/9 -> Res 12`.

---

## 1. Identité & Règles Métier de `routing_tuples_cfg.csv`

### 1.1. Fiche d'Identité SSOT
- **Chemin SSOT** : `config/csv/routing_tuples_cfg.csv`.
- **Dimensions physiques** : `846` lignes physiques = `1` ligne d'en-tête (`# config/csv/routing_tuples_cfg.csv`) + `31` lignes de dictionnaire documentaire `# [BUSINESS RULES & ENUMS DICTIONARY]` + `1` ligne d'en-tête CSV + **`813` lignes de données** $\times$ **`24` colonnes** (`col[0]` à `col[23]`, incluant `canonical_cat_key`, `is_2d_terminal_node`, `contract_ref`, `code_entrypoint`).
- **Clé primaire (`col[0]`)** : `tuple_slug` (`813` identifiants uniques déterministes construits par `<role_prefix>_<primary_cat>__<secondary_cat>` pour `BUILDING`/`LAND_USE`/`POI`/`TRANSIT_STOP`, `highway_<class>_<kind>` pour `HIGHWAY_ACCESS`, `route_<mode>_track` pour `TRANSIT_ROUTE`, et `nms_n<1..3>_<slug>` pour `NMS_POLE`).
- **Clés `.ini` associées (`6` fichiers `.ini` Multi-DAG)** :
  - `overture_build_routing_targets.routing_tuples_cfg_csv` (`config/ini/overture_build_routing_targets.ini`)
  - `infra_build_routing_pillars.routing_tuples_cfg_csv` (`config/ini/infra_build_routing_pillars.ini`)
  - `build_pyramid_poles_nms.routing_tuples_cfg_csv` (`config/ini/iso_build_pyramid_poles_nms.ini`)
  - `prep_targets_0d_point.routing_tuples_cfg_csv` (`config/ini/iso_prep_targets_0d_point.ini`)
  - `backprop_tt_edges_res12.routing_tuples_cfg_csv` (`config/ini/iso_backprop_tt_edges_res12.ini`)
  - `exp_build_canonical_packs.routing_tuples_cfg_csv` (`config/ini/exp_build_canonical_packs.ini`)
- **Étapes Multi-DAG consommatrices (`OVERTURE 60`, `INFRA 50/55`, `ISO 25/31/37/38/52` `0` HTTP, `EXPORTS 10`)** :
  1. `OVERTURE 60` (`overture_build_routing_targets`) : extrait en amont les `4` cibles d'accès routier linéaire `1D_ENTRY` (`ONRAMP_JUNCTION_RES11` et `TRUE_INTERSECTION_RES11` dans `ov_targets_1d_line_res11`, `01_ov_origins_and_targets_0d_1d.sql`), les cibles `0D` Overture (`targets_0d_overture_res11`) et les ancres de polygones `2D_POLY` mono-rue (`ov_targets_2d_single_street`, `s1_facade_tiers`) et multi-rues (`ov_targets_2d_multi_street`, `sn_perim_tiers`, `area_overflow_m2`, `overflow_target_res`, `is_2d_terminal_node` dans `02_ov_targets_2d_and_nms_masses.sql`) ;
  2. `INFRA 50` (`infra_build_routing_pillars`) : mutualise les cibles Overture/GTFS par `quota_group_slug`, applique la sélection K-NN pré-Valhalla (`knn_quota + knn_safety_margin`), route les matrices sparse `Res 11` (`edges_res11_cache`) et les ancres représentatives macro `parent_res9` (`macro_edges_res9_cache`) vers les tuples portant `is_macro_regional_target = true` ;
  3. `INFRA 55` (`infra_build_transit_probes`) : complète les sondes multimodales `/route` (`transit_probes_res9_cache`) et publie `infra_manifest.json` ;
  4. `ISO 25` (`build_pyramid_poles_nms`) : filtre `routing_stratum != 'STRATUM_0_NON_ROUTED'` et rattache chaque entité de `ov_super_magnet_features` + `gtfs_magnet_features` à son `quota_group_slug` pour le calcul des scores `Ring-3` (`01_local_masses_and_ring3_scores.sql`) ;
  5. `ISO 31` (`prep_targets_0d_point`) : extrait les cibles ponctuelles `0D_POINT` (`knn_quota > 0`) et injecte les `6` centroïdes élus `NMS_POLE` (`01_targets_0d_and_hygiene.sql`) ;
  6. `ISO 37` (`backprop_tt_edges_res12`, `0` HTTP) : consomme les partitions `h3_res6_v3` `INFRA`, rétro-propage les temps de parcours `Res 11/9 -> Res 12`, identifie les arrêts lourds vs bus (`gtfs_route_types_cfg.csv`) et synthétise le mode analytique `transit` ;
  7. `ISO 38` (`compute_tt_matrix_res12`, `0` HTTP) : joint les temps de parcours dédupliqués par `canonical_cat_key` / `quota_group_slug` pour pivoter les `75` KPIs de centralité DaaS ;
  8. `ISO 52` (`build_wide_feature_table_res12`, `0` HTTP) : vérifie la bijection `1:1` avec `wide_isochrone_tuples_cfg.csv`, propage l'extinction des modes `0:0` vers `NONE` et rattache les tuples diffus `STRATUM_1..3` aux pôles NMS élus ;
  9. `EXPORTS 10` (`exp_build_canonical_packs`) : lit le référentiel de routage pour la projection des packs commerciaux canoniques.

### 1.2. Ventilation Exacte des `813` Tuples sur les 5 Strates Canoniques (`_VALID_ROUTING_STRATA`)

| Strate `routing_stratum` | Total Tuples | `enabled = true` | `enabled = false` | `knn_quota >= 1` | `knn_quota = 0` | Ventilation `geom_family` $\times$ `entry_strategy` |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`STRATUM_0_DISCRETE_POLE`** | **`69`** | `69` | `0` | `69` | `0` | `44` `0D_POINT` (`SNAP_MAGNET_RES11`, dont `24` `TRANSIT_STOP` sur `13/13` opérateurs GTFS multi-pays), `4` `1D_ENTRY` (`2` `ONRAMP_JUNCTION_RES11` + `2` `TRUE_INTERSECTION_RES11`), `21` `2D_POLY` (`19` `ADDR_OR_FACADE` + `1` `PATH_CROSSING_OR_FACADE` + `1` `TERMINAL_BLD_ONLY`). |
| **`STRATUM_1_PROXIMITY_R11`** | **`35`** | `33` | `2` | `2` (`NMS_POLE`) | `33` | `35` `0D_POINT` (`SNAP_MAGNET_RES11`) : `31` POIs alimentaires/quotidiens actifs (`knn_quota = 0`), `2` pôles NMS (`nms_n1_retail_daily`, `nms_n1_transit_hub_surface` à `knn_quota = 1`) et `2` POIs d'arrêts bus redondants (`enabled = false`). |
| **`STRATUM_2_QUARTER_R10`** | **`267`** | `108` | `159` | `3` (`NMS_POLE`) | `264` | `247` `0D_POINT` (`SNAP_MAGNET_RES11` : `98` POIs actifs, `3` pôles NMS `nms_n2_*` à `knn_quota = 1`, `146` POIs à `enabled = false`), `19` `2D_POLY` (`11` `ADDR_OR_FACADE` + `8` `PATH_CROSSING_OR_FACADE`), `1` `LOCAL_ONLY` (`bld_transportation__parking`). |
| **`STRATUM_3_CATCHMENT_R9`** | **`22`** | `2` | `20` | `1` (`NMS_POLE`) | `21` | `13` `0D_POINT` (`SNAP_MAGNET_RES11` : `1` pôle `nms_n3_urban_core_hub` actif à `knn_quota = 1` + `12` POIs à `enabled = false`), `9` `2D_POLY` (`7` `ADDR_OR_FACADE` + `1` `PATH_CROSSING_OR_FACADE` [`lu_recreation__stadium` actif] + `1` `TERMINAL_BLD_ONLY`). |
| **`STRATUM_0_NON_ROUTED`** | **`420`** | `0` | `420` | `0` | `420` | `401` `LOCAL_ONLY` (`NONE`), `17` `DROP` (`NONE`), `2` `1D_TRACE` (`NONE` : `route_tram_track` & `route_rail_track`). Tous portent `quota_group_slug = 'NONE'`. |
| **TOTAL** | **`813`** | **`212`** | **`601`** | **`75`** | **`738`** | `402` `LOCAL_ONLY`, `339` `0D_POINT`, `49` `2D_POLY`, `17` `DROP`, `4` `1D_ENTRY`, `2` `1D_TRACE`. |

### 1.3. Mutualisation en `27` `quota_group_slug` Actifs & Théorie de l'Anti-Shadowing (`knn_quota` vs `knn_safety_margin` `[REG-VAL-07]`, `[REG-VAL-08]`)
Le routage K-NN n'opère **ni** au grain atomique du `tuple_slug` (qui multiplierait inutilement les requêtes Valhalla entre un bâtiment `bld_medical__pharmacy_and_drug_store` et un POI `poi_pharmacy_and_drug_store__pharmacy` désignant la même pharmacie), **ni** toutes catégories confondues (où une grappe dense d'arrêts de bus ou de commerces saturerait un plafond global et masquerait l'hôpital ou la gare ferroviaire) :
1. **Mutualisation fonctionnelle par `quota_group_slug`** : les `393` tuples routables (`813 - 420`) sont regroupés en **`27` groupes fonctionnels disjoints** (`21` groupes discrets en `STRATUM_0_DISCRETE_POLE` + `6` groupes pyramidaux `nms_n1..n3`). La colonne `canonical_cat_key` (`col[20]`, `27` valeurs distinctes dont `NONE`) unifie les alias analytiques aval en `ISO 38` (notamment `highway_motorway_axis -> highway_motorway_onramp`).
2. **Sélection K-NN pré-déduplication Anti-Shadowing (`core/sql/infra_build_routing_pillars/01_nms_fusion_and_sparse_p3.sql`)** : pour chaque bloc `block_res8` et chaque mode éligible (`elig_walk`, `elig_bike`, `elig_auto`), la CTE `pair_dedup` trie les ancres `target_res11` par distance euclidienne quadratique minimale $d_2 = \Delta x^2 + \Delta y^2$ **à l'intérieur de chaque `quota_group_slug` indépendamment** (`PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC`) et retient les **`K = knn_quota + knn_safety_margin`** candidats de chaque groupe *avant* de dédupliquer les cellules `target_res11` distinctes à envoyer à l'API `/sources_to_targets`.
3. **Séparation entre `knn_safety_margin` (pré-Valhalla) et `knn_quota` (post-Valhalla)** :
   - **Pré-Valhalla (`knn_quota + knn_safety_margin`)** : la marge `knn_safety_margin` ($\in \{0, 1, 2\}$, avec `2` sur `highway_motorway_onramp` et `highway_motorway_axis` pour absorber l'asymétrie directionnelle des bretelles d'autoroute) injecte des cibles candidates supplémentaires dans la matrice HTTP Valhalla (`INFRA 50`) afin d'absorber les effets de coupure topologique (canal, faisceau ferroviaire, sens unique) ;
   - **Post-Valhalla (`core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql` en `ISO 37`)** : après réception des temps de parcours réels `travel_time_sec`, la rétro-propagation reclasse les cibles atteintes par `ROW_NUMBER() OVER (PARTITION BY origin_res12, mode, quota_group_slug ORDER BY travel_time_sec ASC, network_dist_m ASC, target_res12 ASC) AS slug_rk` et conserve toute arête vérifiant `travel_time_sec <= LEAST(tuple_mode_max_s, max_edge_tt_sec) OR slug_rk <= tuple_knn_quota`.

### 1.4. Cibles Macro Régionales (`is_macro_regional_target = true`, `17` Tuples)
En `INFRA 50` (`infra_build_routing_pillars`, `core/sql/infra_build_routing_pillars/02_macro_hybrid_and_p3.sql`), le routage régional longue distance depuis l'ancre représentative `origin_res11` de chaque cellule `parent_res9` filtre `LOWER(TRIM(cfg.is_macro_regional_target)) = 'true' AND CAST(cfg.knn_quota AS INTEGER) > 0` (`16` tuples routés sur `17`) :

| # | `tuple_slug` | `entity_role` | `routing_stratum` | `quota_group_slug` | `canonical_cat_key` | `knn_quota` + `margin` | Routé en `INFRA 50` |
| :---: | :--- | :---: | :--- | :--- | :--- | :---: | :---: |
| `01` | `stop_sncb__stop_rail` | `TRANSIT_STOP` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `02` | `stop_mobiliteit_lu__stop_rail` | `TRANSIT_STOP` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `03` | `stop_sncf_opendata__stop_rail` | `TRANSIT_STOP` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `04` | `stop_ovapi_nl__stop_rail` | `TRANSIT_STOP` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `05` | `stop_delfi_de__stop_rail` | `TRANSIT_STOP` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `06` | `lu_transportation__railway` | `LAND_USE` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `sncb_rail` | `2 + 1` | Oui (`knn_quota = 2`) |
| `07` | `highway_motorway_onramp` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_motorway_onramp` | `highway_motorway_onramp` | `1 + 2` | Oui (`knn_quota = 1`) |
| `08` | `highway_motorway_axis` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_motorway_axis` | `highway_motorway_onramp` | `1 + 2` | Oui (`knn_quota = 1`) |
| `09` | `highway_primary_road` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_primary_road` | `highway_primary_road` | `2 + 0` | Oui (`knn_quota = 2`) |
| `10` | `highway_secondary_road` | `HIGHWAY_ACCESS` | `STRATUM_0_DISCRETE_POLE` | `highway_secondary_road` | `highway_secondary_road` | `1 + 0` | Oui (`knn_quota = 1`) |
| `11` | `lu_medical__hospital` | `LAND_USE` | `STRATUM_0_DISCRETE_POLE` | `hospital` | `hospital` | `2 + 1` | Oui (`knn_quota = 2`) |
| `12` | `bld_medical__hospital` | `BUILDING` | `STRATUM_0_DISCRETE_POLE` | `hospital` | `hospital` | `2 + 1` | Oui (`knn_quota = 2`) |
| `13` | `poi_hospital__hospital` | `POI` | `STRATUM_0_DISCRETE_POLE` | `hospital` | `hospital` | `2 + 1` | Oui (`knn_quota = 2`) |
| `14` | `poi_government_office__government_office` | `POI` | `STRATUM_0_DISCRETE_POLE` | `town_hall` | `town_hall` | `1 + 1` | Oui (`knn_quota = 1`) |
| `15` | `poi_government_office__town_hall` | `POI` | `STRATUM_0_DISCRETE_POLE` | `town_hall` | `town_hall` | `1 + 1` | Oui (`knn_quota = 1`) |
| `16` | `nms_n3_urban_core_hub` | `NMS_POLE` | `STRATUM_3_CATCHMENT_R9` | `nms_n3_urban_core_hub` | `nms_n3_urban_core_hub` | `1 + 1` | Oui (`knn_quota = 1`) |
| `17` | `lu_recreation__stadium` | `LAND_USE` | `STRATUM_3_CATCHMENT_R9` | `nms_n3_urban_core_hub` | `NONE` | `0 + 0` | Non (`knn_quota = 0`, agrégé via pôle `nms_n3`) |

### 1.5. Garde-Fous *Fail-Fast* (`[REG-VAL-08]`, `[GLOBAL-ARC-25]`, `[GLOBAL-ARC-30]`)
1. **`RelationIntrospectionMixin._validate_routing_stratum_csv()`** (`core/mixins/base_processor/mixin_relation_introspection.py`) : à chaque appel de `load_cfg_csv_to_temp_table()`, vérifie sur les `813` lignes que :
   - `routing_stratum` $\in$ `_VALID_ROUTING_STRATA` ;
   - Tout tuple `STRATUM_0_DISCRETE_POLE` possède `enabled = true`, `knn_quota >= 1` et `quota_group_slug != 'NONE'` ;
   - Tout tuple `STRATUM_0_NON_ROUTED` possède `enabled = false`, `knn_quota == 0` et `quota_group_slug == 'NONE'` ;
   - Tout tuple ayant `entity_role != 'NMS_POLE'` et `knn_quota > 0` appartient obligatoirement à `STRATUM_0_DISCRETE_POLE` avec `enabled = true`.
2. **`WideRes12TuplesMixin.get_wide_isochrone_tuples_cfg()`** (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py`) : vérifie la bijection `1:1` des `813` `tuple_slug` et de leurs `routing_stratum` avec `wide_isochrone_tuples_cfg.csv`.
3. **`CsvSovereigntyAuditorMixin._collect_csv_fk_issues()` & `ExceptionAndSignatureAuditorMixin`** (`tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py`, `mixin_exception_sig_auditor.py`) : vérifient statiquement lors de `make check-q` que `canonical_cat_key` appartient à `quota_group_slug | {'NONE'}`, que `is_2d_terminal_node` est un booléen strict, que les `6` valeurs de `contract_ref` (`col[22]`) sont valides et que chacun des `4` modules `code_entrypoint` (`col[23]`) existe physiquement sur le disque.

---

## 2. Dictionnaire Exhaustif des 24 Colonnes & Énumérations de `routing_tuples_cfg.csv`

| `col` | Nom de Colonne | Type Logique | Nb Valeurs Distinctes | Distribution Exhaustive des Valeurs & Occurrences Exactes (sur `813` lignes) | Rôle Métier & Consommation SQL |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `tuple_slug` | `VARCHAR` (PK) | `813` | `813` clés uniques : `561` `poi_*`, `175` `bld_*`, `41` `lu_*`, `24` `stop_*`, `6` `nms_n*`, `4` `highway_*`, `2` `route_*`. | Clé primaire de jointure avec `ov_super_magnet_features` / `gtfs_magnet_features` (`OVERTURE 60`, `ISO 25/31/37/38/52`) et `wide_isochrone_tuples_cfg.csv`. |
| `col[1]` | `entity_role` | `VARCHAR` | `7` | `POI` (`561`), `BUILDING` (`175`), `LAND_USE` (`41`), `TRANSIT_STOP` (`24`), `NMS_POLE` (`6`), `HIGHWAY_ACCESS` (`4`), `TRANSIT_ROUTE` (`2`). | Discriminant géométrique et sémantique principal (`01_targets_0d_and_hygiene.sql`, `02_ov_targets_2d_and_nms_masses.sql`). |
| `col[2]` | `primary_cat` | `VARCHAR` | `115` | `restaurant` (`98`), `commercial` (`50`), `entertainment` (`31`), `hardware_home_and_garden_store` (`28`), `education` (`25`), `sport_or_fitness_facility` (`25`), `specialized_health_care` (`25`), `fashion_and_apparel_store` (`24`), `civic` (`23`), ..., incluant les `13` opérateurs GTFS (`STIB`, `SNCB`, `De Lijn`, `TEC`, `Mobiliteit_LU`, `SNCF_OpenData`, `Grand_Est`, `Ilevia`, `DKBus`, `Stibus`, `Transvilles`, `OVapi_NL`, `DELFI_DE`), les classes routières `HIGHWAY_ACCESS` et `pyramid_nms`. | Dimension sémantique primaire `dim1` (`basic_category` Overture pour `POI`, `subtype` pour `BUILDING`/`LAND_USE`, opérateur GTFS pour `TRANSIT_*`, classe routière pour `HIGHWAY_ACCESS`, `pyramid_nms` pour `NMS_POLE`). |
| `col[3]` | `secondary_cat` | `VARCHAR` | `655` | `655` sous-catégories distinctes (`stop_bus` `11`, `unclassified` `11`, `house` `7`, `apartments` `7`, `stop_tram` `6`, `stop_rail` `5`, `stop_metro` `2`, `onramp`, `axis`, `road`, `retail_daily`..`urban_core_hub`, et taxonomies `categories.primary` / `class` Overture). | Dimension sémantique secondaire `dim2` permettant le ciblage bi-niveau (`[REG-FLT-SEM-01]`) et la FK composite de `brands_affluence_cfg.csv`. |
| `col[4]` | `routing_stratum` | `VARCHAR` | `5` | `STRATUM_0_NON_ROUTED` (`420`), `STRATUM_2_QUARTER_R10` (`267`), `STRATUM_0_DISCRETE_POLE` (`69`), `STRATUM_1_PROXIMITY_R11` (`35`), `STRATUM_3_CATCHMENT_R9` (`22`). | Pont de stratification inter-CSV (`[REG-VAL-08]`) gouvernant l'éligibilité au routage K-NN vs agrégation pyramidale NMS. |
| `col[5]` | `quota_group_slug` | `VARCHAR` | `28` | `NONE` (`420`), `nms_n2_quarter_commercial` (`174`), `nms_n2_leisure_green_culture` (`55`), `nms_n2_health_care_local` (`38`), `nms_n1_retail_daily` (`32`), `nms_n3_urban_core_hub` (`22`), `stop_bus_any` (`11`), `stop_tram_any` (`6`), `sncb_rail` (`6`), `edu_higher_university` (`6`), `edu_general_school` (`5`), `edu_kindergarten_primary` (`4`), `gas_station` (`4`), `edu_secondary_school` (`4`), `edu_creche_preschool` (`4`), `hospital` (`3`), `pharmacy` (`3`), `nms_n1_transit_hub_surface` (`3`), `stop_metro` (`2`), `supermarket_anchor` (`2`), `town_hall` (`2`), `highway_motorway_onramp` (`1`), `highway_motorway_axis` (`1`), `highway_primary_road` (`1`), `highway_secondary_road` (`1`), `major_park` (`1`), `ev_charging` (`1`), `park_and_ride` (`1`). | Clé de mutualisation K-NN (`ISO 25`, `INFRA 50`, `ISO 37`, `ISO 38`). Partitionne les `393` tuples routables en `27` groupes fonctionnels. |
| `col[6]` | `geom_family` | `VARCHAR` | `6` | `LOCAL_ONLY` (`402`), `0D_POINT` (`339`), `2D_POLY` (`49`), `DROP` (`17`), `1D_ENTRY` (`4`), `1D_TRACE` (`2`). | Oriente chaque tuple vers `OVERTURE 60` (`1D_ENTRY`, `2D_POLY`, `0D_POINT` Overture), `ISO 31` (`0D_POINT` GTFS/NMS), `ISO 15` (`1D_TRACE`), `ISO 21` (`LOCAL_ONLY`) ou l'exclusion (`DROP`). |
| `col[7]` | `entry_strategy` | `VARCHAR` | `7` | `NONE` (`421`), `SNAP_MAGNET_RES11` (`339`), `ADDR_OR_FACADE` (`37`), `PATH_CROSSING_OR_FACADE` (`10`), `ONRAMP_JUNCTION_RES11` (`2`), `TRUE_INTERSECTION_RES11` (`2`), `TERMINAL_BLD_ONLY` (`2`). | Algorithme de sélection des points d'accès routiers `Res 11` en `OVERTURE 60` (`01_ov_origins_and_targets_0d_1d.sql`, `02_ov_targets_2d_and_nms_masses.sql`) et `ISO 31` (`01_targets_0d_and_hygiene.sql`). |
| `col[8]` | `s1_facade_tiers` | `VARCHAR` | `2` | `NONE` (`764`), `1-3:1@11\|4-10:2@11\|11+:2@10` (`49` : exactement les `49` tuples `2D_POLY`). | Paliers d'échantillonnage `R1/R2/R3` des polygones `2D_POLY` bordés par une seule rue (`OVERTURE 60` `02_ov_targets_2d_and_nms_masses.sql` -> `ov_targets_2d_single_street`). |
| `col[9]` | `sn_perim_tiers` | `VARCHAR` | `2` | `NONE` (`764`), `1-3:1@11\|4-10:3@11\|11+:ALL@10` (`49` : exactement les `49` tuples `2D_POLY`). | Paliers d'échantillonnage `R1/R2/R3` des polygones `2D_POLY` bordés par plusieurs rues (`OVERTURE 60` `02_ov_targets_2d_and_nms_masses.sql` -> `ov_targets_2d_multi_street`). |
| `col[10]` | `area_overflow_m2` | `INTEGER` | `2` | `0` (`764`), `10000` (`49` : les `49` tuples `2D_POLY`). | Seuil de surface ($10\,000\text{ m}^2 = 1\text{ ha}$) au-delà duquel un polygone `2D_POLY` bascule d'office dans le palier `R3` (`11+`). |
| `col[11]` | `overflow_target_res` | `INTEGER` | `3` | `12` (`421` : `420` `STRATUM_0_NON_ROUTED` + `bld_transportation__parking`), `11` (`343` : `339` `0D_POINT` + `4` `1D_ENTRY`), `10` (`49` : les `49` `2D_POLY`). | Résolution H3 cible (`11` nominale pour `0D`/`1D`, sous-échantillonnage `10` pour les grands polygones `2D_POLY` en palier `R3`, `12` pour `LOCAL_ONLY`/`DROP`/`1D_TRACE`). |
| `col[12]` | `walk_s_m` | `VARCHAR` | `3` | `0:0` (`430`), `900:1200` (`370`), `600:800` (`13` : les `11` `stop_*__stop_bus`, `poi_ev_charging_station__ev_charging_station`, `poi_park_and_ride__park_and_ride`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `pedestrian` (`0:0` désactive le mode). |
| `col[13]` | `bike_s_m` | `VARCHAR` | `5` | `0:0` (`441`), `600:2500` (`354`), `900:3500` (`13` : `5` `stop_*__stop_rail`, `lu_transportation__railway`, `2` `town_hall`, `poi_park_and_ride__park_and_ride`, `3` `nms_n2_*`, `poi_train_station__train_station`), `900:4000` (`4` : `3` `hospital` + `bld_transportation__train_station`), `1200:5000` (`1` : `nms_n3_urban_core_hub`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `bicycle`. |
| `col[14]` | `tc_s_m` | `VARCHAR` | `6` | `0:0` (`451`), `900:3500` (`286`), `1200:4500` (`58`), `1800:8000` (`14` : `6` `sncb_rail`, `3` `hospital`, `2` `town_hall`, `park_and_ride`, `2` `train_station` désactivés), `1200:5000` (`3` : les `3` `nms_n2_*`), `1800:10000` (`1` : `nms_n3_urban_core_hub`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `transit` (active aussi `elig_walk` si `tc_max_s > 0`). |
| `col[15]` | `auto_s_m` | `VARCHAR` | `8` | `0:0` (`442`), `600:3500` (`286`), `600:4500` (`59`), `900:6000` (`10` : `6` `sncb_rail`, `2` `town_hall`, `highway_secondary_road`, `poi_train_station`), `900:8000` (`6` : `3` `hospital`, `highway_primary_road`, `park_and_ride`, `bld_transportation__train_station`), `600:6000` (`4` : les `4` `gas_station`), `900:10000` (`3` : `highway_motorway_onramp`, `highway_motorway_axis`, `nms_n3_urban_core_hub`), `600:5000` (`3` : les `3` `nms_n2_*`). | Couple `<max_time_s>:<max_dist_m>` pour le mode `auto`. |
| `col[16]` | `knn_quota` | `INTEGER` | `4` | `0` (`738`), `2` (`51`), `1` (`23`), `3` (`1` : exclusivement `lu_park__park`). | Nombre minimal de cibles K-NN retenues post-Valhalla par `quota_group_slug` (`> 0` sur exactement `75` tuples = `69` `STRATUM_0_DISCRETE_POLE` + `6` `NMS_POLE`). |
| `col[17]` | `knn_safety_margin` | `INTEGER` | `3` | `0` (`782`), `1` (`29` : `24` tuples `STRATUM_0_DISCRETE_POLE` + `5` tuples `NMS_POLE` hors `nms_n1_transit_hub_surface`), `2` (`2` : `highway_motorway_onramp`, `highway_motorway_axis`). | Marge additive pré-Valhalla plafonnée en `INFRA 50` par `LEAST(knn_safety_margin, valhalla_fetch_margin_cap)` ($K = \texttt{knn\_quota} + \min(\texttt{knn\_safety\_margin}, \texttt{cap})$) absorbant les détours routiers (exemption absolue `rk <= knn_quota`). |
| `col[18]` | `is_macro_regional_target` | `BOOLEAN` | `2` | `false` (`796`), `true` (`17`). | Active le routage macro régional depuis les ancres parentes `Res 9` en `INFRA 50` (si `knn_quota > 0`). |
| `col[19]` | `enabled` | `BOOLEAN` | `2` | `false` (`601`), `true` (`212` : `69` `STRATUM_0_DISCRETE_POLE` + `33` `STRATUM_1` + `108` `STRATUM_2` + `2` `STRATUM_3`). | Active le tuple dans l'agrégation pyramidale (`ISO 25`) et dans l'extraction des cibles `OVERTURE 60` / `ISO 31` (si `knn_quota > 0`). |
| `col[20]` | `canonical_cat_key` | `VARCHAR` | `27` | `NONE` (`738`), `stop_bus_any` (`11`), `stop_tram_any` (`6`), `sncb_rail` (`6`), `edu_higher_university` (`6`), `edu_general_school` (`5`), `edu_kindergarten_primary` (`4`), `gas_station` (`4`), `edu_secondary_school` (`4`), `edu_creche_preschool` (`4`), `hospital` (`3`), `pharmacy` (`3`), `stop_metro` (`2`), `highway_motorway_onramp` (`2` : unifie `onramp` + `axis`), `supermarket_anchor` (`2`), `town_hall` (`2`), et `11` groupes à `1` occurrence (`highway_primary_road`, `highway_secondary_road`, `major_park`, `ev_charging`, `park_and_ride`, `6` `nms_*`). | Clé canonique de pivot analytique en `ISO 38` (`01_targets_and_parents.sql`, `03_tt_matrix_pivot.sql`), auditée par `mixin_csv_sovereignty_auditor.py`. |
| `col[21]` | `is_2d_terminal_node` | `BOOLEAN` | `2` | `false` (`806`), `true` (`7`). | Marque les `7` nœuds terminaux ferroviaires autorisés à ouvrir un accès voyageur sur les polygones `TERMINAL_BLD_ONLY` (`OVERTURE 60` `02_ov_targets_2d_and_nms_masses.sql`). |
| `col[22]` | `contract_ref` | `VARCHAR` | `6` | `NONE` (`579`), `targets_0d_point_res11` (`173`), `ov_targets_2d_single_street` (`49`), `elected_nms_poles_res11` (`6`), `ov_targets_1d_line_res11` (`4`), `gtfs_magnet_nuisances_res12` (`2`). | Contrat YAML de sortie tracé par `tools/audit_workspace.py`. |
| `col[23]` | `code_entrypoint` | `VARCHAR` | `4` | `core/logic_build_daas_index_res12.py` (`419`), `core/logic_prep_targets_0d_point.py` (`339`), `core/logic_overture_build_routing_targets.py` (`53`), `core/logic_enrich_gtfs_layer_res12.py` (`2`). | Point d'entrée Python souverain audité statiquement par `tools/audit_workspace.py`. |

### Liste Exhaustive des `7` Tuples avec `is_2d_terminal_node = true` (`col[21]`)
Les `7` nœuds autorisant l'accès voyageur sur une emprise ferroviaire `TERMINAL_BLD_ONLY` (`lu_transportation__railway`) se répartissent en :
- **`5` arrêts ferroviaires `TRANSIT_STOP` actifs (`enabled = true`)** : `stop_sncb__stop_rail` (L39), `stop_mobiliteit_lu__stop_rail` (L42), `stop_sncf_opendata__stop_rail` (L43), `stop_ovapi_nl__stop_rail` (L55), `stop_delfi_de__stop_rail` (L57) ;
- **`1` bâtiment de gare (`BUILDING`, `enabled = false`)** : `bld_transportation__train_station` (L168) ;
- **`1` POI de gare (`POI`, `enabled = false`)** : `poi_train_station__train_station` (L325).

*(Note historique : la mesure de distance euclidienne aux périmètres/tracés n'est plus portée par `routing_tuples_cfg.csv`, mais intégralement déléguée à `config/csv/local_nuisances_cfg.csv` en `OVERTURE 50` et `ISO 15`.)*

---

## 3. Projection de `routing_tuples_cfg.csv` dans l'Hypercube `4 Axes × 6 Modalités`

| Dimension de l'Hypercube | Colonnes de `routing_tuples_cfg.csv` | Rôle de Contrôle & Paramétrage | Cellules Forcées à Vide (`NONE` / `0:0` / `0` / `false`) |
| :--- | :--- | :--- | :--- |
| **Axe $A_1$ (`level_id`)** | `overflow_target_res` (`12`, `11`, `10`), `is_macro_regional_target` (`Res 9`) | Fixe la résolution d'ancrage cible (`Res 12` local, `Res 11` routable `0D`/`1D`, `Res 10` grands polygones $\ge 1\text{ ha}$, `Res 9` macro régional). | `796` tuples ont `is_macro_regional_target = false` (exclus du niveau macro `Res 9` en `INFRA 50`) ; `764` tuples ont `area_overflow_m2 = 0` (aucun débordement vers `Res 10`). |
| **Axe $A_2$ (`routing_stratum`)** | `routing_stratum`, `enabled` | Répartit les `813` tuples sur les `5` strates canoniques `_VALID_ROUTING_STRATA`. | `420` tuples `STRATUM_0_NON_ROUTED` sont forcés à `enabled = false`, `knn_quota = 0`, `quota_group_slug = 'NONE'`. |
| **Axe $A_3$ (`quota_group_slug`)** | `quota_group_slug` (`27` groupes actifs + `NONE`), `canonical_cat_key` (`27` valeurs) | Agrège les `393` tuples routables en `27` groupes fonctionnels K-NN pour l'anti-shadowing (`INFRA 50`) et le pivot `ISO 38`. | `420` tuples non routés ont `quota_group_slug = 'NONE'` ; `738` tuples (`knn_quota = 0`) portent `canonical_cat_key = 'NONE'`. |
| **Axe $A_4$ (`calc_rule_enum`)** | `geom_family`, `entry_strategy`, `is_2d_terminal_node` | Alimente les temps de parcours K-NN (`tt1_*`, `tt2_*`), le filtrage des accès voyageurs ferroviaires (`TERMINAL_BLD_ONLY`) et les ratios de barrière/dispersion. | `806` tuples ont `is_2d_terminal_node = false` ; `17` tuples `DROP` sont totalement purgés. |
| **Modalité $M_1$ (`routing_mode`)** | `walk_s_m`, `bike_s_m`, `tc_s_m`, `auto_s_m` | Fixe les budgets cinématiques `<max_s>:<max_m>` par mode et détermine l'éligibilité `elig_walk`, `elig_bike`, `elig_auto`. | **Extinction modale sélective (`0:0`)** : `430` tuples à `walk_s_m = 0:0` (dont les `4` `highway_*`, les `4` `gas_station` et `nms_n3_urban_core_hub`) ; `441` tuples à `bike_s_m = 0:0` (dont `stop_bus_any`, `highway_*`, `gas_station`, `ev_charging`) ; `451` tuples à `tc_s_m = 0:0` (dont `stop_bus_any`, `stop_tram_any`, `stop_metro`, `nms_n1_*`, `highway_*`, `gas_station`, `ev_charging`) ; `442` tuples à `auto_s_m = 0:0` (dont `stop_bus_any`, `stop_tram_any`, `stop_metro`, `nms_n1_*`). |
| **Modalité $M_2$ (`Rang K-NN`)** | `knn_quota` (`0..3`), `knn_safety_margin` (`0..2`) | Contrôle la taille de fenêtre pré-Valhalla ($q+m \in [1, 4]$) et le filtre post-Valhalla ($\text{rk} \le q$). | **`738` tuples sur `813` (`90,8 %`) sont forcés à `knn_quota = 0` et `knn_safety_margin = 0`** (`420` `STRATUM_0_NON_ROUTED` + `318` tuples diffus `STRATUM_1..3` dont le routage est délégué aux `6` pôles `NMS_POLE`). |
| **Modalité $M_3$ (`Horizon Spatial`)** | `s1_facade_tiers`, `sn_perim_tiers`, `walk_s_m..auto_s_m` | Borne la portée maximale en secondes et en mètres de chaque arête routée. | `764` tuples non-polygonaux ont `s1_facade_tiers = 'NONE'` et `sn_perim_tiers = 'NONE'`. |
| **Modalité $M_4$ (`Pondération`)** | `enabled`, `quota_group_slug` | Sélectionne les `143` tuples actifs de `STRATUM_1..3` et les locomotives `STRATUM_0_DISCRETE_POLE` (`69` tuples) qui alimentent les masses `raw/aff/loco` en `ISO 25`. | `181` tuples diffus de `STRATUM_1..3` ont `enabled = false` dans `routing_tuples_cfg.csv` (exclus de l'élection NMS en `ISO 25` pour éviter le bruit gravitaire, mais rattachés par couture diffuse en `ISO 52`). |
| **Modalité $M_5$ (`Urbain/Rural`)** | `knn_quota`, `knn_safety_margin`, `is_macro_regional_target` | Assure en zone rurale un repli systématique sur les `knn_quota` équipements les plus proches même au-delà de `max_s`, complété par le routage macro `Res 9` (`16` cibles actives). | Les `54` tuples discrets locaux/urbains (`is_macro_regional_target = false`) ne déclenchent aucun appel macro régional en `INFRA 50`. |
| **Modalité $M_6$ (`Typage Physique`)** | `contract_ref`, `code_entrypoint`, `geom_family` | Mappe chaque famille géométrique vers son contrat GeoParquet typé (`targets_0d_point_res11`, `ov_targets_1d_line_res11`, `ov_targets_2d_single_street`, `elected_nms_poles_res11`). | Aucune table cible n'est générée pour les `420` tuples `STRATUM_0_NON_ROUTED` (`contract_ref = NONE` hors `2` tracés `1D_TRACE` -> `gtfs_magnet_nuisances_res12`). |

---

## 4. Décodage de 2 Lignes Représentatives (Cas Nominaux)

### 4.1. Cas Nominal 1 — Cible Ponctuelle Multimodale Régionale & Nœud Terminal (`stop_sncb__stop_rail`, ligne 39)

```csv
stop_sncb__stop_rail,TRANSIT_STOP,SNCB,stop_rail,STRATUM_0_DISCRETE_POLE,sncb_rail,0D_POINT,SNAP_MAGNET_RES11,NONE,NONE,0,11,900:1200,900:3500,1800:8000,900:6000,2,1,true,true,sncb_rail,true,targets_0d_point_res11,core/logic_prep_targets_0d_point.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0]` | `tuple_slug` | `stop_sncb__stop_rail` | Identifiant canonique des gares ferroviaires voyageurs SNCB/NMBS issues du baseline GTFS. |
| `col[1]` | `entity_role` | `TRANSIT_STOP` | Arrêt de transport public snappé sur un aimant de voirie `h3_res12` en `ISO 15` (`enrich_gtfs_layer_res12`, `snap_max_dist_m = 50.0 m`). |
| `col[2]` | `primary_cat` | `SNCB` | Opérateur ferroviaire national belge (extrait par préfixe d'identifiant GTFS `[REG-GTFS-01]`). |
| `col[3]` | `secondary_cat` | `stop_rail` | Sous-catégorie ferroviaire distinguant le rail lourd (`stop_rail`) du métro/tram/bus. |
| `col[4]` | `routing_stratum` | `STRATUM_0_DISCRETE_POLE` | Pôle structurant discret de Niveau 0 routé individuellement. |
| `col[5]` | `quota_group_slug` | `sncb_rail` | Mutualisé avec les `4` autres opérateurs ferroviaires frontaliers (`Mobiliteit_LU`, `SNCF_OpenData`, `OVapi_NL`, `DELFI_DE`) et `lu_transportation__railway` au sein du groupe fonctionnel `sncb_rail`. |
| `col[6]` | `geom_family` | `0D_POINT` | Géométrie ponctuelle traitée par `ISO 31` (`prep_targets_0d_point`). |
| `col[7]` | `entry_strategy` | `SNAP_MAGNET_RES11` | Projection sur `f_res11 = h3_to_parent_macro(f.h3_res12, 11)` avec colocalisation prioritaire sur `ov_origins_res11`. |
| `col[8..11]` | `s1_facade_tiers` .. `overflow_target_res` | `NONE, NONE, 0, 11` | Sans objet pour une entité ponctuelle `0D_POINT` (aucun palier polygonal, résolution nominale `11`). |
| `col[12]` | `walk_s_m` | `900:1200` | Budget piéton : $900\text{ s}$ ($15\text{ min}$) et $1\,200\text{ m}$. |
| `col[13]` | `bike_s_m` | `900:3500` | Budget cyclable étendu pour le rabattement gare : $900\text{ s}$ ($15\text{ min}$) et $3\,500\text{ m}$. |
| `col[14]` | `tc_s_m` | `1800:8000` | Budget transport en commun : $1\,800\text{ s}$ ($30\text{ min}$) et $8\,000\text{ m}$. |
| `col[15]` | `auto_s_m` | `900:6000` | Budget automobile : $900\text{ s}$ ($15\text{ min}$) et $6\,000\text{ m}$. |
| `col[16]` | `knn_quota` | `2` | Retient au moins les `2` gares les plus rapides post-Valhalla (permettant le calcul de `tt1`, `tt2` et `disp_ratio_sncb_auto`). |
| `col[17]` | `knn_safety_margin` | `1` | Interroge $2 + 1 = 3$ gares candidates pré-Valhalla par bloc `h3_res8`. |
| `col[18]` | `is_macro_regional_target` | `true` | Active le routage macro régional `Res 9` en `INFRA 50` pour garantir la couverture des communes rurales éloignées d'une gare. |
| `col[19]` | `enabled` | `true` | Tuple actif sur toute la chaîne `ISO 25 -> ISO 31 -> INFRA 50/55 -> ISO 37 -> ISO 38 -> ISO 52`. |
| `col[20]` | `canonical_cat_key` | `sncb_rail` | Clé canonique de pivot en `ISO 38`. |
| `col[21]` | `is_2d_terminal_node` | `true` | Qualifie chaque gare SNCB comme point d'accès voyageur valide pour les emprises ferroviaires `TERMINAL_BLD_ONLY`. |
| `col[22..23]` | `contract_ref`, `code_entrypoint` | `targets_0d_point_res11`, `core/logic_prep_targets_0d_point.py` | Contrat cible et processeur Python responsable de l'extraction en `ISO 31`. |

- **Trace SQL et GeoParquet de bout en bout** :
  1. **`ISO 31` (`targets_0d_point_res11.parquet`)** : `01_targets_0d_and_hygiene.sql` extrait chaque gare SNCB depuis `gtfs_magnet_features.parquet` (exemptée du filtre d'hygiène POI car `entity_role = 'TRANSIT_STOP'`), la rattache à son `target_res11` et calcule `d_tgt_offset_m`.
  2. **`INFRA 50` (`edges_res11_cache`, `macro_edges_res9_cache`) & `INFRA 55` (`transit_probes_res9_cache`)** : `core/sql/infra_build_routing_pillars/01_nms_fusion_and_sparse_p3.sql` sélectionne les $2+1=3$ ancres `sncb_rail` les plus proches par `block_res8` sur les 3 profils Valhalla (`pedestrian`, `bicycle`, `auto`), `02_macro_hybrid_and_p3.sql` route chaque représentant `parent_res9` vers les gares régionales, et `core/sql/infra_build_transit_probes/01_transit_probes_iso60.sql` (`core/logic_infra_build_transit_probes.py`) utilise `sncb_rail` comme hub multimodal de repli si aucun pôle `nms_n3_urban_core_hub` n'est disponible.
  3. **`ISO 37` (`res12_tt_edges.parquet`, `0` HTTP)** : lit les partitions `h3_res6_v3` `INFRA` ; dans `01_prepare_backprop_targets.sql`, `stop_sncb__stop_rail` est marqué `is_tram_rail_stop = TRUE`, alimentant `tmp_bp_origin_stop_access` (`walk_to_tram_rail_sec`) pour la synthèse du mode `transit` à vitesse commerciale $6{,}50\text{ m/s}$ (`transit_tram_rail_speed_mps = 6.5` dans `iso_backprop_tt_edges_res12.ini` et `02_backprop_res12_edges.sql`).
  4. **`ISO 38` (`res12_tt_matrix.parquet`, `0` HTTP)** : génère les 7 colonnes DaaS `tt1_sncb_rail_walk_s`, `tt1_sncb_rail_bike_s`, `tt1_sncb_rail_transit_s`, `tt1_sncb_rail_auto_s`, `tt2_sncb_rail_auto_s`, `disp_ratio_sncb_auto` et `modal_tc_vs_auto_sncb_rail`.
  5. **`ISO 52` (`wide_feature_bool_res12.parquet` & `wide_feature_count_res12.parquet`, `0` HTTP)** : émet la colonne locale, les colonnes d'isochrones individuelles `stop_sncb__stop_rail_*` (`min_footprint_pct_override = 0.0`) et alimente `macro_cat_public_transit`.

### 4.2. Cas Nominal 2 — Polygone `2D_POLY` à Paliers `R1/R2/R3` et Quota Maximal `3+1` (`lu_park__park`, ligne 67)

```csv
lu_park__park,LAND_USE,park,park,STRATUM_0_DISCRETE_POLE,major_park,2D_POLY,PATH_CROSSING_OR_FACADE,1-3:1@11|4-10:2@11|11+:2@10,1-3:1@11|4-10:3@11|11+:ALL@10,10000,10,900:1200,600:2500,1200:4500,600:4500,3,1,false,true,major_park,false,ov_targets_2d_single_street,core/logic_overture_build_routing_targets.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..3]` | `tuple_slug` .. `secondary_cat` | `lu_park__park, LAND_USE, park, park` | Parcs publics nommés issus de `base_land_use` (les espaces verts sans nom $< 5\,000\text{ m}^2$ ayant été reclassés en `lu_green_space_unnamed__park` à `STRATUM_0_NON_ROUTED`). |
| `col[4..5]` | `routing_stratum`, `quota_group_slug` | `STRATUM_0_DISCRETE_POLE, major_park` | Unique tuple du groupe fonctionnel `major_park`. |
| `col[6..7]` | `geom_family`, `entry_strategy` | `2D_POLY, PATH_CROSSING_OR_FACADE` | Polygone `2D` privilégiant les intersections réelles entre l'enveloppe du parc et un sentier piéton (`path_crossing_max_dist_m = 5.0 m`), avec repli sur les aimants de façade adjacents (`facade_max_dist_m = 25.0 m`). |
| `col[8]` | `s1_facade_tiers` | `1-3:1@11\|4-10:2@11\|11+:2@10` | En `OVERTURE 60` (`02_ov_targets_2d_and_nms_masses.sql`, `n_adjacent_streets = 1`), retient $1$ ancre `Res 11` en `R1`, $2$ ancres `Res 11` (extrêmes Z-Order) en `R2`, et $2$ ancres sous-échantillonnées par parent `Res 10` en `R3`. |
| `col[9]` | `sn_perim_tiers` | `1-3:1@11\|4-10:3@11\|11+:ALL@10` | En `OVERTURE 60` (`n_adjacent_streets > 1`), retient $1$ ancre `Res 11` en `R1`, jusqu'à $3$ ancres `Res 11` réparties sur des rues distinctes en `R2`, et $1$ ancre par cellule parente `Res 10` (`ALL@10`) le long du périmètre en `R3`. |
| `col[10..11]` | `area_overflow_m2`, `overflow_target_res` | `10000, 10` | Tout parc de surface $\ge 10\,000\text{ m}^2$ ($1\text{ ha}$) bascule automatiquement en régime `R3` sous-échantillonné au grain `h3_res = 10`. |
| `col[12..15]` | `walk_s_m` .. `auto_s_m` | `900:1200, 600:2500, 1200:4500, 600:4500` | Ouverture complète des 4 modes ($15\text{ min}$ marche, $10\text{ min}$ vélo, $20\text{ min}$ TC, $10\text{ min}$ auto). |
| `col[16..17]` | `knn_quota`, `knn_safety_margin` | `3, 1` | **L'unique tuple du dépôt doté de `knn_quota = 3`** (fenêtre pré-Valhalla $3+1=4$ ancres), indispensable pour alimenter `tt1_park_walk_s`, `tt2_park_walk_s` et l'écart `delta_tt3_tt1_park_walk_s` ($k=3$ vs $k=1$). |
| `col[18..21]` | `is_macro_regional_target` .. `is_2d_terminal_node` | `false, true, major_park, false` | Routage local sparse `Res 11` uniquement ; clé canonique `major_park` ; non terminal ferroviaire. |
| `col[22..23]` | `contract_ref`, `code_entrypoint` | `ov_targets_2d_single_street`, `core/logic_overture_build_routing_targets.py` | Traité en `OVERTURE 60` (`ov_targets_2d_single_street` et `ov_targets_2d_multi_street`). |

- **Trace SQL et GeoParquet de bout en bout** :
  1. **`OVERTURE 50` (`ov_magnet_nuisances_res12.parquet`)** : calcule `dist_park_perim_m` par rapport à `ST_Boundary(geom)` du polygone via `local_nuisances_cfg.csv` (`02b_ov_nuisances.sql`).
  2. **`OVERTURE 60` (`ov_targets_2d_single_street.parquet` & `ov_targets_2d_multi_street.parquet`)** : `02_ov_targets_2d_and_nms_masses.sql` extrait les entrées `target_res11` autour du périmètre des parcs (`ALL@10` pour les grands parcs multi-rues), partageant toutes le même `entity_id`.
  3. **`ISO 25` (`elected_nms_poles_res11.parquet`)** : grâce à `input_quota_groups_pipe = nms_n2_leisure_green_culture|major_park` dans `pyramid_strata_nms_cfg.csv`, chaque grand parc injecte sa masse locomotive dans le score `Ring-3` `Res 10` de la strate `nms_n2_leisure_green_culture`.
  4. **`ISO 38` (`res12_tt_matrix.parquet`)** : dans `02_tt_matrix_and_edges.sql`, la CTE `entity_best_base` déduplique d'abord par `entity_idx` en prenant `MIN(travel_time_sec)` (l'entrée la plus rapide de chaque parc distinct), puis classe les 3 parcs distincts les plus proches (`rk = 1, 2, 3`) pour calculer `tt1_park_walk_s`, `tt2_park_walk_s`, `delta_tt3_tt1_park_walk_s`, `tt1_park_transit_s` et le ratio d'enclavement `barrier_ratio_park_walk` (croisant `net_dist_m` vers l'entrée routable et `dist_park_perim_m` à vol d'oiseau).
  5. **`ISO 52` (`wide_feature_*_res12.parquet`)** : `03_window_reachability.sql` et `05_res9_isochrone_reachability.sql` groupent par `(r12_idx, slug_idx, entity_idx)` (`DISTINCT_ENTITY_ID`) pour qu'un parc doté de 8 entrées accessibles en moins de $10\text{ min}$ compte exactement pour **`1` parc** dans `lu_park__park_10m_walk_count` et `macro_cat_park_10m_walk_count`.

---

## 5. Décodage de 2 Lignes Ésotériques (Cas Limites / Exceptions Métier)

### 5.1. Cas Limite 1 — Polygone Ferroviaire sous Stratégie Restrictive `TERMINAL_BLD_ONLY` (`lu_transportation__railway`, ligne 70 `[REG-SUPER-02]`)

```csv
lu_transportation__railway,LAND_USE,transportation,railway,STRATUM_0_DISCRETE_POLE,sncb_rail,2D_POLY,TERMINAL_BLD_ONLY,1-3:1@11|4-10:2@11|11+:2@10,1-3:1@11|4-10:3@11|11+:ALL@10,10000,10,900:1200,900:3500,1800:8000,900:6000,2,1,true,true,sncb_rail,false,ov_targets_2d_single_street,core/logic_overture_build_routing_targets.py
```

- **Anomalie apparente** : `lu_transportation__railway` est un polygone d'occupation du sol (`LAND_USE`, `2D_POLY`) mutualisé dans le même `quota_group_slug = sncb_rail` (`canonical_cat_key = sncb_rail`) que les `5` arrêts ferroviaires `stop_*__stop_rail`, avec `is_macro_regional_target = true`, `is_2d_terminal_node = false` et la stratégie ultra-restrictive `entry_strategy = TERMINAL_BLD_ONLY` (partagée uniquement avec `bld_transportation__train_station`, qui est lui-même à `enabled = false`).
- **Justification architecturale (`[REG-SUPER-02]`)** :
  1. Dans Overture Maps (`base_land_use`), les emprises `transportation / railway` ne représentent pas seulement le parvis des gares, mais d'immenses polygones continus de ballast, de faisceaux de voies et de gares de triage qui traversent les communes sur plusieurs kilomètres en longeant des dizaines de rues résidentielles fermées par des clôtures ou des talus.
  2. Si `lu_transportation__railway` utilisait `ADDR_OR_FACADE` ou `PATH_CROSSING_OR_FACADE`, **chaque rue longeant un talus de chemin de fer serait qualifiée comme une « entrée de gare »**, faussant dramatiquement `tt1_sncb_rail_walk_s` !
  3. Dans `core/sql/overture_build_routing_targets/02_ov_targets_2d_and_nms_masses.sql`, la branche `WHEN r.entry_strategy = 'TERMINAL_BLD_ONLY' THEN COALESCE(d.has_terminal_access, FALSE)` exige que la cellule `origin_res11` adjacente au polygone ferroviaire contienne physiquement soit l'un des `7` nœuds marqués `is_2d_terminal_node = true` (`5` `stop_*__stop_rail`, `bld_transportation__train_station`, `poi_train_station__train_station`), soit une porte BOSA à $\le 5\text{ m}$.
  4. En parallèle, l'exposition acoustique au ballast est mesurée indépendamment en `OVERTURE 50` (`dist_aerodrome_perim_m`) et en `ISO 15` (`dist_rail_track_m` via `local_nuisances_cfg.csv`), dissociant parfaitement **l'accès voyageur (filtré par `TERMINAL_BLD_ONLY` + `is_2d_terminal_node`)** de **la proximité au ballast**.

### 5.2. Cas Limite 2 — Couplage entre Centroïde Pyramidal `NMS_POLE` sans Marche Directe (`nms_n3_urban_core_hub`, ligne 846) et Équipement Macro Diffus à `knn_quota = 0` (`lu_recreation__stadium`, ligne 91)

```csv
nms_n3_urban_core_hub,NMS_POLE,pyramid_nms,urban_core_hub,STRATUM_3_CATCHMENT_R9,nms_n3_urban_core_hub,0D_POINT,SNAP_MAGNET_RES11,NONE,NONE,0,11,0:0,1200:5000,1800:10000,900:10000,1,1,true,true,nms_n3_urban_core_hub,false,elected_nms_poles_res11,core/logic_prep_targets_0d_point.py
lu_recreation__stadium,LAND_USE,recreation,stadium,STRATUM_3_CATCHMENT_R9,nms_n3_urban_core_hub,2D_POLY,PATH_CROSSING_OR_FACADE,1-3:1@11|4-10:2@11|11+:2@10,1-3:1@11|4-10:3@11|11+:ALL@10,10000,10,900:1200,600:2500,1200:4500,600:4500,0,0,true,true,NONE,false,ov_targets_2d_single_street,core/logic_overture_build_routing_targets.py
```

- **Justification architecturale du couple `(nms_n3_urban_core_hub, lu_recreation__stadium)` en `STRATUM_3_CATCHMENT_R9`** :
  1. **Pourquoi `nms_n3_urban_core_hub` porte `walk_s_m = 0:0` mais déclenche quand même le routage Valhalla `pedestrian`** :
     - Un cœur métropolitain `LEVEL_3_RES9_RING3` ($37$ hexagones `Res 9` $\approx 3{,}9\text{ km}^2$) est une polarité régionale dont l'accès ne se mesure pas par un KPI de marche directe dans `res12_tt_matrix.parquet` (`walk_s_m = 0:0`, aucun KPI `tt1_n3_urban_core_walk_s`).
     - Toutefois, `tc_s_m = 1800:10000` est strictement positif ! Dans `core/sql/infra_build_routing_pillars/01_nms_fusion_and_sparse_p3.sql` et `02_macro_hybrid_and_p3.sql` (`INFRA 50`), le prédicat d'éligibilité piétonne s'écrit `elig_walk = (walk_max_s > 0 OR tc_max_s > 0)`. Grâce à cette disjonction, Valhalla calcule les arêtes `pedestrian` nécessaires à `ISO 37` (`02_backprop_res12_edges.sql`) pour synthétiser le temps `transit` vers le cœur d'agglomération (`tt1_n3_urban_core_transit_s` et `modal_tc_vs_auto_n3_urban_core`), tout en éteignant les colonnes d'isochrones piétons en `ISO 52` (`walk_contours_min_m = NONE`).
  2. **Pourquoi `lu_recreation__stadium` est l'unique ligne du CSV ayant simultanément `enabled = true`, `is_macro_regional_target = true` et `knn_quota = 0`** :
     - Dans `OVERTURE 60`, `ISO 31` et `INFRA 50/55`, toutes les requêtes SQL filtrent `CAST(cfg.knn_quota AS INTEGER) > 0`. Avec `knn_quota = 0` (et `canonical_cat_key = NONE`), `lu_recreation__stadium` ne génère donc **aucune ancre routée individuelle ni aucun appel HTTP Valhalla**.
     - En revanche, son drapeau `enabled = true` l'active en `ISO 25` (`01_local_masses_and_ring3_scores.sql`, qui filtre uniquement `LOWER(TRIM(cfg.enabled)) = 'true' AND TRIM(cfg.routing_stratum) != 'STRATUM_0_NON_ROUTED'`) pour injecter la masse gravitaire des grands stades dans l'élection des pôles `nms_n3_urban_core_hub`, puis en `ISO 52` où le stade est rattaché par couture diffuse au pôle `nms_n3_urban_core_hub` élu pour alimenter `macro_cat_park`.
