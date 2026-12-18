# docs/guides/ssot_csv/csv_road_magnets_et_nuisances.md

# Guide 12 — Anatomie Exhaustive de `config/csv/road_magnets_cfg.csv` (`12` Classes, `16` Cols) & `config/csv/local_nuisances_cfg.csv` (`10` Métriques, `10` Cols)

Ce guide documente le couple de référentiels SSOT **`config/csv/road_magnets_cfg.csv`** et **`config/csv/local_nuisances_cfg.csv`**, qui orchestrent respectivement en `OVERTURE 48/50/58/60` (`overture_build_road_network`, `overture_build_morphology_store`, `overture_build_habitable_origins`, `overture_build_routing_targets`) + `INFRA 50` + `ISO 21` la construction de la topologie routière `1:N`, de l'épine dorsale des aimants habitables `1:1` à résolution H3 `12` et des cibles d'accès routier `1D`, puis en `OVERTURE 50` (`ov_magnet_nuisances_res12`) et `ISO 15` (`enrich_gtfs_layer_res12`, `gtfs_magnet_nuisances_res12` + `GTFS_STANDARD_GAUGE_RAIL_REPLACE`) le calcul vectorisé sur halo `h3_res8` ($k=3$, $37$ hexagones) des `10` distances euclidiennes aux tracés de nuisances (`1D_TRACE`), frontières d'emprises (`2D_POLY_BOUNDARY`) et nuages de vie nocturne (`0D_POINT_CLUSTER`) (`[REG-SUPER-01]`, `[REG-SUPER-02]`, `[REG-VAL-08]`, `[GLOBAL-ARC-10]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Identité & Règles Métier de `road_magnets_cfg.csv` & `local_nuisances_cfg.csv`

### 1.1. Double Fiche d'Identité SSOT

#### A. `config/csv/road_magnets_cfg.csv`
- **Dimensions physiques** : `33` lignes physiques = `1` ligne d'en-tête (`# config/csv/road_magnets_cfg.csv`) + `19` lignes de dictionnaire documentaire `# [BUSINESS RULES & ENUMS DICTIONARY]` + `1` ligne d'en-tête CSV + **`12` lignes de données** $\times$ **`16` colonnes** (`col[0]` à `col[15]`, incluant `country_iso2`, `country_default_speeds_pipe`, `contract_ref`, `code_entrypoint`).
- **Clé primaire (`col[0]`)** : `road_class` (`12` classes routières : `motorway`, `motorway_link`, `trunk`, `trunk_link`, `primary`, `secondary`, `tertiary`, `residential`, `living_street`, `pedestrian`, `unclassified`, `service`).
- **Clés `.ini` associées** : `overture_build_road_network.road_magnets_cfg_csv` (`config/ini/overture_build_road_network.ini`), `overture_build_habitable_origins.road_magnets_cfg_csv` (`config/ini/overture_build_habitable_origins.ini`), `overture_build_routing_targets.road_magnets_cfg_csv` (`config/ini/overture_build_routing_targets.ini`), `infra_build_routing_pillars.road_magnets_cfg_csv` (`config/ini/infra_build_routing_pillars.ini`) et `build_daas_index_res12.road_magnets_cfg_csv` (`config/ini/iso_build_daas_index_res12.ini`).
- **Étapes Multi-DAG V3 consommatrices (`OVERTURE 48/50/58/60`, `INFRA 50`, `ISO 21`)** :
  1. `OVERTURE 48` (`overture_build_road_network` — `OvertureRoadNetworkProcessor` & `core/sql/overture_build_road_network/01_ov_roads_and_magnets.sql`) : génère `ov_road_topology_res12.parquet` (`18` cols), `ov_road_magnets_res12.parquet` (`22` cols), `ov_division_lookup.parquet` (`38` cols) et `ov_highway_access_targets.parquet` (`9` cols) validés par `config/contracts/contract_overture_build_morphology_store.yaml` ;
  2. `OVERTURE 50` (`overture_build_morphology_store`) & `ISO 21` (`build_daas_index_res12` — `core/sql/build_daas_index_res12/01_morpho_and_road_canopy.sql`) : utilisent `default_speed_kmh`, `country_default_speeds_pipe`, `is_calm_class`, `stress_weight_base` et `stress_weight_30kmh` pour calculer `calm_street_ratio` et `traffic_stress_index` au grain `H3_RES9` dans `super_magnet_index.parquet` ;
  3. `OVERTURE 58` (`overture_build_habitable_origins`), `OVERTURE 60` (`overture_build_routing_targets` — `core/sql/overture_build_routing_targets/01_ov_origins_and_targets_0d_1d.sql`) & `INFRA 50` (`infra_build_routing_pillars`) : élisent les ancres `ov_origins_res11` et transforment `ov_highway_access_targets` en cibles routables `ov_targets_1d_line_res11.parquet` (`17` cols).

#### B. `config/csv/local_nuisances_cfg.csv`
- **Dimensions physiques** : `25` lignes physiques = `1` ligne d'en-tête (`# config/csv/local_nuisances_cfg.csv`) + `13` lignes de dictionnaire documentaire `# [BUSINESS RULES & ENUMS DICTIONARY]` + `1` ligne d'en-tête CSV + **`10` lignes de données** $\times$ **`10` colonnes** (`col[0]` à `col[9]` : `dist_col_name, enabled, source_table_or_schema, filter_sql_rule_enum, filter_values_pipe, geom_measurement_rule_enum, h3_res8_halo_ring_k, fallback_max_dist_m, contract_ref, code_entrypoint`, sans colonne `source_stage` purgée).
- **Clé primaire (`col[0]`)** : `dist_col_name` (`10` métriques de distance euclidienne en mètres `dist_*_m` en bijection `1:1` avec les `7` nuisances Overture `ov_magnet_nuisances_res12` + `3` nuisances GTFS `gtfs_magnet_nuisances_res12` et les `10` variables `var_family = 'NUISANCE_PERIM'` de `config/csv/daas_variables_cfg.csv`).
- **Clés `.ini` associées** : `overture_build_morphology_store.local_nuisances_cfg_csv` (`config/ini/overture_build_morphology_store.ini`) et `enrich_gtfs_layer_res12.local_nuisances_cfg_csv` (`config/ini/iso_enrich_gtfs_layer_res12.ini`).
- **Étapes Multi-DAG V3 consommatrices (`OVERTURE 50`, `ISO 15`, `ISO 21`, `ISO 38`)** :
  1. `OVERTURE 50` (`overture_build_morphology_store` — `core/sql/overture_build_morphology_store/02b_ov_nuisances.sql`) : génère `ov_magnet_nuisances_res12.parquet` (`11` cols, contrat `config/contracts/contract_overture_build_morphology_store.yaml`, `7` métriques Overture : `motorway`, `primary`, `industrial`, `nightlife`, `park`, `campus`, `aerodrome`) ;
  2. `ISO 15` (`enrich_gtfs_layer_res12` — `core/sql/enrich_gtfs_layer_res12/01_gtfs_snapping_and_nuisances.sql`) : applique `GTFS_STANDARD_GAUGE_RAIL_REPLACE` et génère `gtfs_magnet_nuisances_res12.parquet` (`11` cols, contrat `config/contracts/contract_enrich_gtfs_layer_res12.yaml`, `3` métriques GTFS : `rail`, `tram`, `bus`) ;
  3. `ISO 21` (`build_daas_index_res12`) & `ISO 38` (`compute_tt_matrix_res12`) : fusionnent les `10` distances dans `super_magnet_index.parquet` (`63` cols) et alimentent les ratios `QUIET_ACCESS_RATIO` et `BARRIER_ENCLAVE_RATIO` dans `res12_tt_matrix.parquet`.

### 1.2. Synthèse de `eff_road_class` (`motorway_link` / `trunk_link`) & Partition des `12` Classes Routières en 3 Régimes (`01_road_topo_and_magnets.sql:6-29`)
1. **Synthèse SQL de `eff_road_class` et purge des trottoirs (`01_road_topo_and_magnets.sql:8-18`)** :
   - Dans le schéma brut Overture Maps `transportation_segment`, les bretelles d'entrée/sortie d'autoroutes et de voies rapides portent `misc.class IN ('motorway', 'trunk')` et `misc.subclass = 'link'`. Dès la CTE `raw_seg`, l'expression :
     ```sql
     CASE WHEN LOWER(COALESCE(CAST(misc.class AS VARCHAR), '')) IN ('motorway', 'trunk')
               AND LOWER(COALESCE(CAST(misc.subclass AS VARCHAR), '')) = 'link'
          THEN LOWER(CAST(misc.class AS VARCHAR)) || '_link'
          ELSE LOWER(COALESCE(CAST(misc.class AS VARCHAR), 'unclassified'))
     END AS eff_road_class
     ```
     les route vers les entrées dédiées `motorway_link` et `trunk_link` de `road_magnets_cfg.csv`, tandis que le prédicat `COALESCE(CAST(misc.subclass AS VARCHAR), '') NOT IN ('sidewalk', 'crosswalk')` écarte les géométries parasites de trottoirs et passages piétons (`[REG-SUPER-01]`).
2. **Partition exacte des `12` lignes de `road_magnets_cfg.csv` en `3` régimes topologiques (`7 + 4 + 1 = 12`)** :
   - **Régime A — Les `7` classes d'aimants habitables (`enabled = true`, `is_habitable_magnet = true`, `cardinality_topo = 1:N_CELL_SEG`, `cardinality_magnet = 1:1_RES12`, `densify_step_m = 2.5`, `class_prio` $\in \{1..7\}$)** : `primary` (`1`), `secondary` (`2`), `tertiary` (`3`), `residential` (`4`), `living_street` (`5`), `pedestrian` (`6`), `unclassified` (`7`).
     - Chaque segment est densifié tous les `2.5` m (`ST_Segmentize_UDF`) et projeté sur les cellules `h3_res12` traversées pour former `road_topology_res12.parquet` (`1:N_CELL_SEG`, avec détection des vrais carrefours `is_true_intersection` par partage de `connector_ids` ou distance $\le 3{,}0\text{ m}$ dans `01_road_topo_and_magnets.sql:71-80`) ;
     - Au sein de chaque cellule `h3_res12`, un unique segment gagnant est élu par `row_number() OVER (PARTITION BY h3_res12 ORDER BY dist_to_cell_center_m ASC, class_prio ASC, segment_id ASC) = 1` (`01_road_topo_and_magnets.sql:98-101`) pour constituer l'aimant habitable `1:1` dans `road_magnets_res12.parquet`, tout en élisant les ancres représentatives `anchor_res11_h3_res12` et `anchor_res9_h3_res12` (lignes 113-114).
   - **Régime B — Les `4` classes d'axes rapides non-habitables (`enabled = true`, `is_habitable_magnet = false`, `cardinality_topo = 1:N_SEG`, `cardinality_magnet = NONE`, `densify_step_m = 0.0`, `class_prio = 99`)** : `motorway`, `motorway_link`, `trunk`, `trunk_link`.
     - Aucune adresse BOSA, aucun bâtiment ni aucun commerce ne doit jamais être aimanté sur une autoroute ou un ring ; ces 4 classes sont donc exclues de `road_topology_res12.parquet` et `road_magnets_res12.parquet`, mais sont lues par `02_divisions_and_hw_targets.sql:68-115` pour peupler `highway_access_targets.parquet` et par l'étape `20` pour calculer `dist_motorway_track_m`.
   - **Régime C — L'unique classe de desserte privée désactivée (`service`, `enabled = false`, `cardinality_topo = NONE`, `cardinality_magnet = NONE`, `is_habitable_magnet = false`, `class_prio = 99`)** :
     - Écarte les allées de parkings privés, cours intérieures d'usines et voies de service afin qu'elles ne créent ni aimants de façade factices ni cibles routières.

### 1.3. Pont de Stratification `routing_stratum` (`6` vs `6`) & Règles d'Extraction des Cibles `1D` (`highway_entry_rule_enum`)
1. **Les `3` règles géométriques d'extraction de `highway_access_targets.parquet` (`02_divisions_and_hw_targets.sql:85-115`) et leur raffinement en étape `32` (`01_targets_1d_onramps_and_intersections.sql`)** :
   - **`AXIS_SAMPLE_RES11`** (`2` classes : `motorway`, `trunk` $\to$ `highway_target_slug = highway_motorway_axis`) : échantillonne le centroïde des segments d'axes rapides à raison d'un point par cellule parente `h3_res11` (`GROUP BY h3_to_parent_macro(target_res12, 11), target_slug`). En étape `32`, ces points ne sont activés en repli que dans les cellules dépourvues de bretelle d'accès (`NOT EXISTS (SELECT 1 FROM onramp_links)` dans `01_targets_1d_onramps_and_intersections.sql:65`) ;
   - **`ONRAMP_LINK_CENTROID`** (`2` classes : `motorway_link`, `trunk_link` $\to$ `highway_target_slug = highway_motorway_onramp`) : extrait le centroïde de chaque bretelle d'échangeur indexé à `Res 12`, puis en étape `32` (`01_targets_1d_onramps_and_intersections.sql:25-60`) le rattache au nœud d'entrée du réseau routier habitable situé à $\le 250{,}0\text{ m}$ (`onramp_junction_max_dist_m = 250.0`), en priorisant les vrais carrefours (`is_true_intersection DESC`) ;
   - **`INTERSECTION_NODE_RES11`** (`2` classes : `primary` $\to$ `highway_primary_road`, `secondary` $\to$ `highway_secondary_road`) : élève au rang de cible d'accès artérielle `1D` un nœud de `tmp_road_topo` par cellule `h3_res11` en priorisant les carrefours réels (`ORDER BY is_true_intersection DESC, crossroad_segments_cnt DESC, target_res12 ASC`) ;
   - **`NONE`** (`6` classes : `tertiary`, `residential`, `living_street`, `pedestrian`, `unclassified`, `service`) : voirie de desserte locale non éligible comme cible d'accès routier macro.
2. **Invariant *Fail-Fast* inter-CSV (`RelationIntrospectionMixin._validate_routing_stratum_csv()` dans `core/mixins/base_processor/mixin_relation_introspection.py:122-128`)** :
   - Vérifie au chargement que `routing_stratum` $\in$ `{"STRATUM_0_DISCRETE_POLE", "STRATUM_0_NON_ROUTED"}` et que :
     ```python
     if (hw_slug == "NONE" and stratum != "STRATUM_0_NON_ROUTED") or (
         hw_slug != "NONE" and stratum != "STRATUM_0_DISCRETE_POLE"
     ):
         raise ValueError(f"[REG-VAL-08] [GLOBAL-ARC-25] road_magnets_cfg.csv[{pk}] highway_target_slug/stratum mismatch.")
     ```

### 1.4. Modèle de Stress Routier & Apaisement (`is_calm_class`, `stress_weight_base`, `stress_weight_30kmh`) en Étape `21`
Dans `core/sql/build_daas_index_res12/01_morpho_and_road_canopy.sql:35-65`, la table `tmp_daas_road_canopy_res9` joint chaque tronçon de voirie découpé (`clip_road_expr`) à `tmp_cfg_road_magnets_21` (`WHERE LOWER(TRIM(cfg.enabled)) = 'true'`, excluant `service`) et résout sa vitesse effective :
$$\text{eff\_spd}(s) = \text{COALESCE}\big(\text{raw\_spd}(s),\; \texttt{cfg.default\_speed\_kmh},\; \texttt{legal\_speed\_defaults\_kmh},\; 30\big)$$
Puis elle agrège par cellule `h3_res9` pondérée par la longueur métrique `len_m = ST_Length(geometry)` :
$$\text{calm\_street\_ratio}(r_9) = \text{ROUND}\!\left(\frac{\sum_{s \in r_9,\; (\texttt{is\_calm\_class} \;\lor\; \text{eff\_spd}(s) \le 30)} \text{len\_m}(s)}{\sum_{s \in r_9} \text{len\_m}(s)},\; 4\right) \in [0.0, 1.0]$$
$$\text{traffic\_stress\_index}(r_9) = \text{ROUND}\!\left(\frac{\sum_{s \in r_9} \text{len\_m}(s) \cdot \begin{cases} \texttt{stress\_weight\_30kmh}(s) & \text{si } \text{eff\_spd}(s) \le 30 \\ \texttt{stress\_weight\_base}(s) & \text{sinon} \end{cases}}{\sum_{s \in r_9} \text{len\_m}(s)},\; 4\right) \in [1.0, 4.0]$$

### 1.5. Moteur Vectorisé de Distances d'Exposition sur Halo `h3_res8` (`ring_k = 3`, $37$ Hexagones) en `OVERTURE 50` & `ISO 15`
1. **Préparation des sources et filtre SQL piloté par `local_nuisances_cfg.csv` (`core/logic_overture_build_morphology_store.py` & `core/logic_enrich_gtfs_layer_res12.py`)** :
   - Les processeurs `OvertureMorphologyStoreProcessor` (`OVERTURE 50`) et `EnrichGtfsLayerRes12Processor` (`ISO 15`) chargent `local_nuisances_cfg.csv`, convertissent chaque `filter_values_pipe` en liste SQL `IN (...)` via `parse_pipe_to_sql_in_list()`, et préparent les sources projetées en `EPSG:3035` (`always_xy = true`) et indexées sur leur bloc `r8 = h3_to_parent_macro(..., 8)` :
     - **`OVERTURE 50` (`02b_ov_nuisances.sql` -> `ov_magnet_nuisances_res12.parquet`)** : `transportation_segment` (`ROAD_CLASS_IN`), `base_land_use|buildings_building` (`SUBTYPE_OR_CLASS_IN`), `ov_super_magnet_features` (`POI_CATEGORY_IN`) ;
     - **`ISO 15` (`01_gtfs_snapping_and_nuisances.sql` -> `gtfs_magnet_nuisances_res12.parquet`)** : `transit_route` (`ROUTE_TYPE_IN`) enrichi par `GTFS_STANDARD_GAUGE_RAIL_REPLACE`.
2. **Union géométrique par halo `h3_res8` de rayon `h3_res8_halo_ring_k = 3`** :
   - Chaque bloc actif `h3_res8` est étendu par `unnest(h3_grid_disk_udf(h3_res8, 3))` à ses **$37$ hexagones `Res 8`** voisins (couvrant un rayon garanti de $\sim 1\,800\text{ à } 2\,500\text{ m}$ sans effet de bord de cellule).
   - La CTE `local_u` pré-agrège par `ST_Union_Agg` les géométries des `10` sources sur le halo `h3_res8`, ramenant le calcul aval à **une seule jointure par clé entière `m.h3_res8 = u.h3_res8`** et `10` évaluations `ST_Distance` vectorisées par aimant `h3_res12` !
3. **Les `3` règles géométriques de mesure (`geom_measurement_rule_enum`, `col[6]`)** :
   - **`LINE_TRACE_DISTANCE_M`** (`5` colonnes : `dist_motorway_track_m`, `dist_primary_track_m`, `dist_rail_track_m`, `dist_tram_track_m`, `dist_bus_route_m`) :
     $$d_{\text{line}}(m) = \text{ROUND}\Big(\text{COALESCE}\big(\min(\texttt{fallback\_max\_dist\_m},\; \text{ST\_Distance}(m.\text{pt\_0d\_3812},\; u.g)),\; \texttt{fallback\_max\_dist\_m}\big),\; 1\Big)$$
   - **`POLY_BOUNDARY_DISTANCE_M`** (`4` colonnes : `dist_industrial_m`, `dist_park_perim_m`, `dist_campus_perim_m`, `dist_aerodrome_perim_m`) : teste d'abord l'inclusion `ST_Within` dans l'emprise polygonale `u.p_*` (auquel cas la distance vaut exactement **`0.0` m**), sinon mesure la distance à l'anneau extérieur `u.b_* = ST_Union_Agg(ST_Boundary(geometry))` :
     $$d_{\text{poly}}(m) = \begin{cases} 0.0 & \text{si } \text{ST\_Within}(m.\text{pt\_0d\_3812},\; u.p) \\ \text{ROUND}\big(\min(\texttt{fallback\_max\_dist\_m},\; \text{ST\_Distance}(m.\text{pt\_0d\_3812},\; u.b)),\; 1\big) & \text{sinon} \end{cases}$$
   - **`POINT_CLUSTER_DISTANCE_M`** (`1` colonne : `dist_nightlife_m`) : distance euclidienne au `MULTIPOINT` `u.g_nl = ST_Union_Agg(pt_3812)` des établissements nocturnes (`bar|pub|nightclub|fast_food_restaurant`), plafonnée à `1500.0` m.

---

## 2. Dictionnaire Exhaustif des Colonnes & Énumérations de `road_magnets_cfg.csv` (`16` Cols) et `local_nuisances_cfg.csv` (`10` Cols)

### 2.1. Dictionnaire des `16` Colonnes (`col[0]..col[15]`) de `road_magnets_cfg.csv`

| `col` | Nom de Colonne | Type Logique | Nb Valeurs Distinctes | Intégralité des Valeurs & Occurrences Exactes (sur les `12` lignes) | Signification Métier & Consommation SQL |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `road_class` | `VARCHAR` *(PK)* | `12` | `motorway`, `motorway_link`, `trunk`, `trunk_link`, `primary`, `secondary`, `tertiary`, `residential`, `living_street`, `pedestrian`, `unclassified`, `service` (`1` chacune). | Classe routière Overture ou classe synthétique `*_link` (`core/sql/overture_build_road_network/01_ov_roads_and_magnets.sql`). |
| `col[1]` | `country_iso2` | `VARCHAR` | `1` | `*` (`12`). | Portée multi-pays universelle (`global.active_countries`). |
| `col[2]` | `enabled` | `BOOLEAN` | `2` | `true` (`11`), `false` (`1` : `service`). | Active ou exclut la classe dès `OVERTURE 48` et `ISO 21`. |
| `col[3]` | `is_habitable_magnet` | `BOOLEAN` | `2` | `true` (`7` : `primary`..`unclassified`), `false` (`5` : `motorway*`, `trunk*`, `service`). | Autorise l'émission d'aimants habitables `1:1` (`ov_road_magnets_res12`) et le snapping de façades en `OVERTURE 50`. |
| `col[4]` | `class_prio` | `SMALLINT` | `8` | `99` (`5`), `1` (`primary`) .. `7` (`unclassified`). | Rang hiérarchique ($1 = \text{plus haute priorité}$) départageant deux segments par cellule `h3_res12` et élisant `anchor_res11` / `anchor_res9`. |
| `col[5]` | `default_speed_kmh` | `SMALLINT` | `7` | `50` (`3`), `30` (`3`), `70` (`2`), `100`, `20`, `6`, `15` (`1`). | Vitesse légale par défaut ($\text{km/h}$) lorsque `max_speed` Overture est absent. |
| `col[6]` | `country_default_speeds_pipe` | `VARCHAR` | `7` | Surcharges `<ISO2>:<kmh>` (`BE/FR/NL/LU/DE`) ou `NONE` (`2` : `pedestrian`, `service`). | Vitesses légales différenciées par pays (ex. `BE:100\|FR:130\|NL:100\|LU:130\|DE:130` sur `motorway`). |
| `col[7]` | `densify_step_m` | `DOUBLE` | `2` | `2.5` (`7` classes habitables), `0.0` (`5` classes non-habitables). | Pas de densification métrique `ST_Segmentize_UDF` en mètres avant projection H3 `Res 12`. |
| `col[8]` | `is_calm_class` | `BOOLEAN` | `2` | `false` (`9`), `true` (`3` : `residential`, `living_street`, `pedestrian`). | Qualifie la rue d'apaisée par nature dans `calm_street_ratio` (`ISO 21`). |
| `col[9]` | `stress_weight_base` | `DOUBLE` | `6` | `4.0` (`3`), `3.5` (`2`), `2.8` (`2`), `2.0` (`2`), `1.0` (`2`), `1.5` (`1`). | Coefficient de stress routier ($[1.0, 4.0]$) pour $\text{eff\_spd} > 30\text{ km/h}$. |
| `col[10]` | `stress_weight_30kmh` | `DOUBLE` | `7` | `4.0` (`3`), `2.0` (`3`), `1.0` (`2`), `3.5`, `3.0`, `2.5`, `1.2` (`1`). | Coefficient de stress routier en Zone 30 ($\text{eff\_spd} \le 30\text{ km/h}$). |
| `col[11]` | `highway_target_slug` | `VARCHAR` | `5` | `NONE` (`6`), `highway_motorway_axis` (`2`), `highway_motorway_onramp` (`2`), `highway_primary_road` (`1`), `highway_secondary_road` (`1`). | `tuple_slug` émis dans `ov_highway_access_targets.parquet` (synchronisé avec `routing_tuples_cfg.csv`). |
| `col[12]` | `routing_stratum` | `VARCHAR` | `2` | `STRATUM_0_DISCRETE_POLE` (`6`), `STRATUM_0_NON_ROUTED` (`6`). | Pont de stratification inter-CSV (`[REG-VAL-08]`) vérifié par `_validate_routing_stratum_csv()`. |
| `col[13]` | `highway_entry_rule_enum` | `VARCHAR` | `4` | `NONE` (`6`), `AXIS_SAMPLE_RES11` (`2`), `ONRAMP_LINK_CENTROID` (`2`), `INTERSECTION_NODE_RES11` (`2`). | Règle géométrique d'extraction des cibles `1D` (`OVERTURE 48/60`). |
| `col[14]` | `contract_ref` | `VARCHAR` | `3` | `ov_road_magnets_res12` (`7`), `ov_highway_access_targets` (`4`), `NONE` (`1` : `service`). | Contrat YAML cible dans `config/contracts/contract_overture_build_morphology_store.yaml`. |
| `col[15]` | `code_entrypoint` | `VARCHAR` | `1` | `core/logic_overture_build_morphology_store.py` (`12`). | Module Python souverain tracé (`audit_workspace`). |

### 2.2. Dictionnaire des `10` Colonnes (`col[0]..col[9]`) de `local_nuisances_cfg.csv`

| `col` | Nom de Colonne | Type Logique | Nb Valeurs Distinctes | Intégralité des Valeurs & Occurrences Exactes (sur les `10` lignes) | Signification Métier & Consommation SQL |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `dist_col_name` | `VARCHAR` *(PK)* | `10` | `dist_motorway_track_m`, `dist_primary_track_m`, `dist_rail_track_m`, `dist_tram_track_m`, `dist_bus_route_m`, `dist_industrial_m`, `dist_nightlife_m`, `dist_park_perim_m`, `dist_campus_perim_m`, `dist_aerodrome_perim_m`. | Clé primaire SSOT alignée `1:1` avec `ov_magnet_nuisances_res12` (`7` cols), `gtfs_magnet_nuisances_res12` (`3` cols) et `daas_variables_cfg.csv`. |
| `col[1]` | `enabled` | `BOOLEAN` | `1` | `true` (`10`). | Active le calcul de la métrique en `OVERTURE 50` / `ISO 15`. |
| `col[2]` | `source_table_or_schema` | `VARCHAR` | `6` | `transit_route` (`3`), `transportation_segment` (`2`), `base_land_use\|buildings_building` (`2`), `buildings_building\|base_land_use` (`1`), `super_magnet_features` (`1`), `base_land_use` (`1`). | Schéma(s) source interrogé(s) par `OVERTURE 50` (`02b_ov_nuisances.sql`) ou `ISO 15` (`01_gtfs_snapping_and_nuisances.sql`). |
| `col[3]` | `filter_sql_rule_enum` | `VARCHAR` | `4` | `SUBTYPE_OR_CLASS_IN` (`4`), `ROUTE_TYPE_IN` (`3`), `ROAD_CLASS_IN` (`2`), `POI_CATEGORY_IN` (`1`). | Prédicat SQL appliqué sur les colonnes sémantiques de la source. |
| `col[4]` | `filter_values_pipe` | `VARCHAR` | `10` | `motorway\|trunk`, `primary`, `2\|route_rail\|rail`, `0\|route_tram\|tram`, `3\|route_bus\|bus`, `industrial`, `bar\|pub\|nightclub\|fast_food_restaurant`, `park\|recreation\|nature_reserve\|protected\|forest`, `university\|college\|college_university\|hospital`, `aerodrome\|airport\|railway`. | Valeurs filtrées converties en liste SQL `IN (...)` via `parse_pipe_to_sql_in_list()`. |
| `col[5]` | `geom_measurement_rule_enum` | `VARCHAR` | `3` | `LINE_TRACE_DISTANCE_M` (`5`), `POLY_BOUNDARY_DISTANCE_M` (`4`), `POINT_CLUSTER_DISTANCE_M` (`1`). | Opérateur géométrique DuckDB Spatial (`ST_Distance` au tracé `1D`, `0.0` si `ST_Within` sinon `ST_Distance` à `ST_Boundary`, ou `ST_Distance` au `MULTIPOINT`). |
| `col[6]` | `h3_res8_halo_ring_k` | `TINYINT` | `1` | `3` (`10`). | Rayon en anneaux `h3_res8` du halo de recherche ($1 + 6 + 12 + 18 = 37$ cellules `Res 8`). |
| `col[7]` | `fallback_max_dist_m` | `DOUBLE` | `5` | `1500.0` (`4`), `2500.0` (`2`), `2000.0` (`2`), `1000.0` (`1`), `5000.0` (`1`). | Plafond de distance et valeur de repli en mètres (`LEAST(fb_*, ST_Distance(...))`) si aucune source n'est présente dans le halo $k=3$. |
| `col[8]` | `contract_ref` | `VARCHAR` | `2` | `ov_magnet_nuisances_res12` (`7` : `OVERTURE 50`), `gtfs_magnet_nuisances_res12` (`3` : `ISO 15`). | Contrat YAML de référence (`config/contracts/contract_overture_build_morphology_store.yaml` ou `config/contracts/contract_enrich_gtfs_layer_res12.yaml`). |
| `col[9]` | `code_entrypoint` | `VARCHAR` | `2` | `core/logic_overture_build_morphology_store.py` (`7`), `core/logic_enrich_gtfs_layer_res12.py` (`3`). | Module Python souverain propriétaire de la métrique (`OVERTURE 50` vs `ISO 15`). |

---

## 3. Projection de `road_magnets_cfg.csv` & `local_nuisances_cfg.csv` dans l'Hypercube `4 Axes × 6 Modalités`

| Dimension de l'Hypercube | Colonnes de `road_magnets_cfg.csv` & `local_nuisances_cfg.csv` | Rôle de Contrôle & Structuration Spatiale | Cellules Forcées à Vide (`NONE` / `false` / `0.0` / Exclusions) |
| :--- | :--- | :--- | :--- |
| **Axe $A_1$ (`level_id`)** | `cardinality_magnet = 1:1_RES12`, `h3_res8_halo_ring_k = 3` | Définit l'atome spatial `LEVEL_0` (`h3_res12`) sur les `7` classes habitables, élit les ancres parentes `anchor_res11` (`Res 11`) et `anchor_res9` (`Res 9`), et évalue l'exposition environnementale sur le halo `H3_RES12_HALO_R8` ($37$ cellules `Res 8`). | Les `5` classes `is_habitable_magnet = false` (`motorway`, `motorway_link`, `trunk`, `trunk_link`, `service`) ont `cardinality_magnet = NONE` et `densify_step_m = 0.0` : elles ne créent aucun aimant `h3_res12`. |
| **Axe $A_2$ (`routing_stratum`)** | `routing_stratum` (`road_magnets_cfg.csv:col[12]`) | Sépare les `6` classes routières émettrices de cibles `1D` (`STRATUM_0_DISCRETE_POLE`) des `6` classes de desserte locale (`STRATUM_0_NON_ROUTED`). | Toutes les `10` métriques de `local_nuisances_cfg.csv` relèvent de l'exposition euclidienne non routée (`STRATUM_0_NON_ROUTED` lorsqu'exposées dans `res12_tt_matrix`), avant leur croisement avec `STRATUM_0_DISCRETE_POLE` dans `QUIET_ACCESS_RATIO` et `BARRIER_ENCLAVE_RATIO`. |
| **Axe $A_3$ (`target_group_or_slug`)** | `highway_target_slug` (`4` slugs actifs), `nuisance_or_amenity_kind` | Génère les `4` cibles d'accès routier `1D` (`highway_motorway_axis`, `highway_motorway_onramp`, `highway_primary_road`, `highway_secondary_road`) et les `10` champs de distance `dist_*_m`. | `highway_target_slug = NONE` et `highway_entry_rule_enum = NONE` sont forcés sur les `6` classes locales (`tertiary` à `service`). |
| **Axe $A_4$ (`calc_rule_enum`)** | `highway_entry_rule_enum` (`3` règles), `geom_measurement_rule_enum` (`3` règles) | Prépare en amont les deux opérandes des ratios de l'étape `38` : les cibles `1D` pour `tt1_*_auto_s` et les distances `dist_*_track_m` / `dist_*_perim_m` pour `QUIET_ACCESS_RATIO` et `BARRIER_ENCLAVE_RATIO`. | `service` (`enabled = false`) est intégralement exclu de `01_road_topo_and_magnets.sql`, `02_divisions_and_hw_targets.sql` et `01_morpho_and_road_canopy.sql`. |
| **Modalité $M_1$ (`routing_mode`)** | `default_speed_kmh`, `flow_direction` (`PEDESTRIAN_ONLY` sur `pedestrian`) | Attribue `flow_direction = 'PEDESTRIAN_ONLY'` à `road_class = 'pedestrian'` (`01_road_topo_and_magnets.sql:47`), qui déclenche en étapes `30`, `37` et `38` le facteur de détour automobile `oneway_detour_factor = 1.35` sur les rues à sens unique (`ONEWAY_FWD` / `ONEWAY_REV`). | Les cibles `highway_access_targets.parquet` issues des `6` classes `STRATUM_0_DISCRETE_POLE` sont routées exclusivement en mode `auto` dans `routing_tuples_cfg.csv` (`walk_s_m = 0:0`, `bike_s_m = 0:0`, `tc_s_m = 0:0`). |
| **Modalité $M_2$ (`Rang K-NN`)** | Déduplication `GROUP BY h3_to_parent_macro(target_res12, 11), target_slug` | Élit au maximum `1` point d'entrée `1D` par cellule `h3_res11` et par `target_slug` dans `highway_access_targets.parquet` (`02_divisions_and_hw_targets.sql:114`). | En étape `20`, `ST_Distance` à l'union `ST_Union_Agg` calcule directement la distance euclidienne minimale ($K=1$) sans énumérer les segments individuels. |
| **Modalité $M_3$ (`Horizon Spatial`)** | `h3_res8_halo_ring_k = 3`, `fallback_max_dist_m` (`1000.0..5000.0` m) | Conjoint le halo de $37$ cellules `Res 8` avec un plafond physique adapté à la portée acoustique ou fonctionnelle de chaque source (`1000` m bus, `1500` m tram/primary/parc/nightlife, `2000` m rail/industrie, `2500` m autoroute/campus, `5000` m aérodrome). | Toute distance supérieure à `fallback_max_dist_m` (ou en l'absence d'infrastructure dans le halo $k=3$) est saturée exactement à `fallback_max_dist_m`. |
| **Modalité $M_4$ (`Pondération`)** | `class_prio` (`1..7, 99`), `stress_weight_base` (`1.0..4.0`), `stress_weight_30kmh` (`1.0..4.0`) | Pondère la longueur de voirie par le stress routier modulé selon le régime de vitesse ($\le 30\text{ km/h}$ vs $> 30\text{ km/h}$). | Pour `motorway`, `motorway_link`, `trunk`, `trunk_link`, `living_street`, `pedestrian` et `unclassified`, `stress_weight_30kmh == stress_weight_base` (aucune modulation Zone 30 sur autoroute ni sur rue déjà piétonne). |
| **Modalité $M_5$ (`Urbain/Rural`)** | Résolution administrative `0D Point-in-Polygon` (`02_divisions_and_hw_targets.sql:5-50`) | Assigne à chaque aimant son `div_hash_id` exact (`L1_country` $\to$ `L5_neighborhood`, incluant les sections de communes wallonnes et deelgemeenten flamandes en `L5` par test `ST_Contains` strict). | Pour les niveaux `L1..L4`, si une cellule `h3_res9` est mono-commune dans `division_h3_res9_bridge.parquet` (`bc.cnt = 1`), le test géométrique `ST_Contains` est court-circuité en $O(1)$ (`02_divisions_and_hw_targets.sql:20, 26`). |
| **Modalité $M_6$ (`Typage Physique`)** | Contrats `contract_overture_build_morphology_store.yaml` & `contract_enrich_gtfs_layer_res12.yaml` | Trie `ov_road_magnets_res12`, `ov_magnet_nuisances_res12` et `gtfs_magnet_nuisances_res12` par `ORDER BY h3_res12 ASC` (`[GLOBAL-ARC-50]`), autorisant des jointures par fusion sans tri en `ISO 21` et `ISO 38`. | En cas d'entrée vide, `_create_all_empty_outputs()` matérialise les GeoParquet vides typés conformes aux contrats (`[GLOBAL-ARC-14]`). |

---

## 4. Décodage de 2 Lignes Représentatives (Cas Nominaux)

### 4.1. Cas Nominal 1 — Artère Urbaine Principale Duale : Aimant Habitable `class_prio = 1` + Cible `1D` `INTERSECTION_NODE_RES11` + Source de Nuisance `LINE_TRACE_DISTANCE_M` (`primary`, ligne 26 de `road_magnets_cfg.csv`, & `dist_primary_track_m`, ligne 17 de `local_nuisances_cfg.csv`)

```csv
primary,*,true,true,1,50,BE:50|FR:50|NL:50|LU:50|DE:50,2.5,false,3.5,3.0,highway_primary_road,STRATUM_0_DISCRETE_POLE,INTERSECTION_NODE_RES11,ov_road_magnets_res12,core/logic_overture_build_morphology_store.py
dist_primary_track_m,true,transportation_segment,ROAD_CLASS_IN,primary,LINE_TRACE_DISTANCE_M,3,1500.0,ov_magnet_nuisances_res12,core/logic_overture_build_morphology_store.py
```

#### A. Décodage Colonne par Colonne de `primary` (`road_magnets_cfg.csv`, `16` colonnes)

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..2]` | `road_class`, `country_iso2`, `enabled` | `primary, *, true` | Artère urbaine principale ou route nationale multi-pays active. |
| `col[3..4]` | `is_habitable_magnet`, `class_prio` | `true, 1` | Chaussée habitable de priorité maximale (`1`) dans `ov_road_magnets_res12.parquet`. |
| `col[5..7]` | `default_speed_kmh`, `country_default_speeds_pipe`, `densify_step_m` | `50, BE:50\|..., 2.5` | Vitesse par défaut de $50\text{ km/h}$ (multi-pays) ; densification des sommets tous les $2{,}5\text{ m}$. |
| `col[8..10]` | `is_calm_class`, `stress_weight_base`, `stress_weight_30kmh` | `false, 3.5, 3.0` | Rue non apaisée par défaut (`stress = 3.5` à $50\text{ km/h}$), abaissée à `3.0` en Zone 30. |
| `col[11..13]` | `highway_target_slug`, `routing_stratum`, `highway_entry_rule_enum` | `highway_primary_road, STRATUM_0_DISCRETE_POLE, INTERSECTION_NODE_RES11` | Émet en parallèle une cible d'accès routier `1D` (`highway_primary_road`) par cellule `h3_res11` (`OVERTURE 48/60`). |
| `col[14..15]` | `contract_ref`, `code_entrypoint` | `ov_road_magnets_res12, core/logic_overture_build_morphology_store.py` | Contrat et point d'entrée souverains. |

#### B. Décodage Colonne par Colonne de `dist_primary_track_m` (`local_nuisances_cfg.csv`, `10` colonnes)

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..1]` | `dist_col_name`, `enabled` | `dist_primary_track_m, true` | Distance euclidienne en mètres au tracé d'artère principale `primary` le plus proche. |
| `col[2]` | `source_table_or_schema` | `transportation_segment` | Lit les segments routiers filtrés en `OVERTURE 50` (`overture_build_morphology_store`). |
| `col[3..4]` | `filter_sql_rule_enum`, `filter_values_pipe` | `ROAD_CLASS_IN, primary` | Filtre `WHERE road_class IN ('primary')` dans `core/sql/overture_build_morphology_store/02b_ov_nuisances.sql`. |
| `col[5..7]` | `geom_measurement_rule_enum`, `h3_res8_halo_ring_k`, `fallback_max_dist_m` | `LINE_TRACE_DISTANCE_M, 3, 1500.0` | `LEAST(1500.0, ST_Distance(m.pt_0d_3812, u.g_pr))` sur le halo de $37$ cellules `Res 8`. |
| `col[8..9]` | `contract_ref`, `code_entrypoint` | `ov_magnet_nuisances_res12, core/logic_overture_build_morphology_store.py` | Produit dans `ov_magnet_nuisances_res12.parquet` (`OVERTURE 50`). |

- **Trace conjointe dans les tables SQL et GeoParquet (`OVERTURE 48/50/60 -> ISO 21 -> ISO 38`)** :
  - Un aimant situé directement sur une chaussée `primary` possède `road_class = 'primary'` dans `ov_road_magnets_res12.parquet` et `dist_primary_track_m = 0.0` m dans `ov_magnet_nuisances_res12.parquet`.
  - Un aimant résidentiel situé à $240\text{ m}$ en retrait dans un clos calme possède `dist_primary_track_m = 240.0` m (`OVERTURE 50`), rejoint le carrefour `highway_primary_road` (`OVERTURE 48/60`, routé `INFRA 50`) en `tt1_primary_road_auto_s = 35` s, et obtient en `ISO 38` un ratio `quiet_primary_access_ratio = ROUND(240.0 / GREATEST(15.0, 35.0), 2) = 6.86` $\text{m/s}$.

### 4.2. Cas Nominal 2 — Rue Résidentielle Calme `is_calm_class = true` & Frontière d'Espace Vert `POLY_BOUNDARY_DISTANCE_M` (`residential`, ligne 29 de `road_magnets_cfg.csv`, & `dist_park_perim_m`, ligne 23 de `local_nuisances_cfg.csv`)

```csv
residential,*,true,true,4,30,BE:30|FR:30|NL:30|LU:30|DE:30,2.5,true,1.5,1.2,NONE,STRATUM_0_NON_ROUTED,NONE,ov_road_magnets_res12,core/logic_overture_build_morphology_store.py
dist_park_perim_m,true,base_land_use,SUBTYPE_OR_CLASS_IN,park|recreation|nature_reserve|protected|forest,POLY_BOUNDARY_DISTANCE_M,3,1500.0,ov_magnet_nuisances_res12,core/logic_overture_build_morphology_store.py
```

- **Décodage et trace de bout en bout** :
  1. Sur **`residential` (`road_magnets_cfg.csv`, ligne 29)** :
     - `is_habitable_magnet = true`, `class_prio = 4`, `default_speed_kmh = 30`, `densify_step_m = 2.5` : socle majoritaire de l'habitat multi-pays ;
     - `is_calm_class = true`, `stress_weight_base = 1.5`, `stress_weight_30kmh = 1.2` : à sa vitesse par défaut de $30\text{ km/h}$, chaque tronçon `residential` contribue à $100\%$ au numérateur de `calm_street_ratio` et abaisse `traffic_stress_index` à `1.2` dans `super_magnet_index.parquet` (`ISO 21`) ;
     - `highway_target_slug = NONE`, `routing_stratum = STRATUM_0_NON_ROUTED`, `highway_entry_rule_enum = NONE` : ne génère aucune cible dans `ov_highway_access_targets.parquet` (une rue résidentielle est une **origine** d'habitat en `OVERTURE 58`, jamais une destination d'infrastructure routière macro en `OVERTURE 60`).
  2. Sur **`dist_park_perim_m` (`local_nuisances_cfg.csv`, ligne 23)** :
     - Lit `base_land_use` filtré en `OVERTURE 50` (`02b_ov_nuisances.sql`) sur `sub_cls IN ('park', 'recreation', 'nature_reserve', 'protected', 'forest') OR cls_val IN (...)` ;
     - Applique `POLY_BOUNDARY_DISTANCE_M` : vaut **`0.0` m** si l'aimant est à l'intérieur de l'emprise du parc (`ST_Within`), sinon mesure la distance euclidienne à la clôture/lisière extérieure `ST_Boundary(geometry)` plafonnée à `fallback_max_dist_m = 1500.0` m ;
     - Est stockée dans `ov_magnet_nuisances_res12.parquet`, jointe dans `super_magnet_index.parquet` (`ISO 21`), puis transmise en `ISO 38` au dénominateur de `barrier_ratio_park_walk` et au filtre `dist_park_perim_m <= 30.0` de la sonde `PROBE_BARRIER_ENCLAVE_TOP5`.

---

## 5. Décodage de 2 Lignes Ésotériques (Cas Limites / Exceptions Métier)

### 5.1. Cas Limite 1 — Bretelle Rapide Non-Habitable Synthétisée depuis `subclass = 'link'` et Promue Cible `ONRAMP_LINK_CENTROID` (`motorway_link`, ligne 23) vs Voirie de Service Privée Totalement Éteinte (`service`, ligne 33)

```csv
motorway_link,*,true,false,99,70,BE:70|FR:70|NL:70|LU:70|DE:80,0.0,false,4.0,4.0,highway_motorway_onramp,STRATUM_0_DISCRETE_POLE,ONRAMP_LINK_CENTROID,ov_highway_access_targets,core/logic_overture_build_morphology_store.py
service,*,false,false,99,15,NONE,0.0,false,2.0,2.0,NONE,STRATUM_0_NON_ROUTED,NONE,NONE,core/logic_overture_build_morphology_store.py
```

- **Justification architecturale de l'opposition `motorway_link` vs `service`** :
  1. **Pourquoi `motorway_link` combine `is_habitable_magnet = false` et `routing_stratum = STRATUM_0_DISCRETE_POLE` (`ONRAMP_LINK_CENTROID`)** :
     - Si `motorway_link` avait `is_habitable_magnet = true`, une maison riveraine d'un échangeur autoroutier située à $25\text{ m}$ de la bretelle et à $30\text{ m}$ de sa rue résidentielle serait aimantée en `OVERTURE 50` **sur la bretelle d'autoroute à $70\text{ km/h}$**, faussant son adresse postale et rendant son origine piétonne invalide dans Valhalla !
     - Inversement, si `motorway_link` était purement supprimé, il serait impossible de mesurer le temps d'accès réel au réseau autoroutier (`tt1_motorway_onramp_auto_s`), car une autoroute (`motorway`) n'est accessible qu'au niveau de ses bretelles d'entrée (`motorway_link`).
     - En `OVERTURE 48` (`01_ov_roads_and_magnets.sql`), `motorway_link` est exclu des aimants habitables (`ov_road_magnets_res12.parquet`) mais projeté dans `ov_highway_access_targets.parquet`, puis en `OVERTURE 60` (`01_ov_origins_and_targets_0d_1d.sql`) chaque bretelle est rattachée au nœud habitable `ov_origins_res11` le plus proche dans un rayon `onramp_junction_max_dist_m = 250.0` m.
  2. **Pourquoi `service` est l'unique classe à `enabled = false`** :
     - Dans Overture Maps, `class = 'service'` regroupe les allées internes de supermarchés, les voies de circulation entre places de parking, les chemins privés et les accès pompiers. Bien que conservés dans `filter_entity_store_cfg.csv`, ils sont éteints en `OVERTURE 48` et `ISO 21` via `enabled = false` dans `road_magnets_cfg.csv` pour empêcher les bâtiments commerciaux ou résidentiels de se snapper sur leur propre parking arrière plutôt que sur la rue publique officielle.

### 5.2. Cas Limite 2 — Union Géométrique Hybride `1D_TRACE` + `2D_POLY_BOUNDARY` Ferroviaire (`dist_rail_track_m`, ligne 18, `ISO 15`) & Plafond Régional `5000.0` m des Emprises Aéroportuaires/Ferroviaires (`dist_aerodrome_perim_m`, ligne 25, `OVERTURE 50`)

```csv
dist_rail_track_m,true,transit_route,ROUTE_TYPE_IN,2|route_rail|rail,LINE_TRACE_DISTANCE_M,3,2000.0,gtfs_magnet_nuisances_res12,core/logic_enrich_gtfs_layer_res12.py
dist_aerodrome_perim_m,true,base_land_use|buildings_building,SUBTYPE_OR_CLASS_IN,aerodrome|airport|railway,POLY_BOUNDARY_DISTANCE_M,3,5000.0,ov_magnet_nuisances_res12,core/logic_overture_build_morphology_store.py
```

- **Justification architecturale de ces deux métriques ferroviaires et aéroportuaires (`[REG-SUPER-02]`, `[REG-DL-01]`)** :
  1. **L'union hybride `1D` + `2D` de `dist_rail_track_m` (`core/sql/enrich_gtfs_layer_res12/01_gtfs_snapping_and_nuisances.sql`)** :
     - En `ISO 15` (`enrich_gtfs_layer_res12`), la règle `GTFS_STANDARD_GAUGE_RAIL_REPLACE` remplace les cordes théoriques gare-à-gare du GTFS par les segments physiques de rails Overture `standard_gauge` pour calculer `dist_rail_track_m` dans `gtfs_magnet_nuisances_res12.parquet`.
     - Le long d'une grande gare de triage ou d'un faisceau ferroviaire large de $150\text{ m}$ (ex. Schaerbeek-Formation, Bruxelles-Midi), l'union des tracés physiques `1D` et de la frontière `ST_Boundary` des emprises `railway` `2D` mesure `dist_rail_track_m` (`fallback_max_dist_m = 2000.0` m) au minimum entre le rail physique le plus proche et la clôture extérieure de l'emprise ferroviaire.
  2. **Le plafond maximal `fallback_max_dist_m = 5000.0` m de `dist_aerodrome_perim_m` (`OVERTURE 50`, `02b_ov_nuisances.sql`)** :
     - Contrairement aux nuisances urbaines locales bornées entre $1\,000\text{ m}$ et $2\,500\text{ m}$, le cône de bruit d'un aéroport (`aerodrome|airport`) ou d'une grande gare/faisceau (`railway` dans `base_land_use|buildings_building`) rayonne à l'échelle sub-régionale.
     - `dist_aerodrome_perim_m` porte donc le plafond maximal du référentiel (`5000.0` m = $5\text{ km}$), tout en retournant **`0.0` m** via `ST_Within` pour tout aimant situé à l'intérieur même de la zone aéroportuaire ou ferroviaire.
