# docs/guides/ssot_csv/csv_wide_isochrone_tuples_cfg.md

# Anatomie Exhaustive de `config/csv/wide_isochrone_tuples_cfg.csv` (`813` Tuples, `19` Colonnes)

Ce guide documente l'intégralité du contrat paramétrique **`config/csv/wide_isochrone_tuples_cfg.csv`**, qui pilote en `ISO 52` (`build_wide_feature_table_res12`) la génération vectorisée en Zero-Copy NumPy/PyArrow des deux tables larges analytiques `wide_feature_bool_res12.parquet` et `wide_feature_count_res12.parquet` (`[REG-WIDE-01]`, `[REG-WIDE-02]`, `[REG-VAL-08]`).

---

## 1. Identité & Règles Métier de `wide_isochrone_tuples_cfg.csv`

### 1.1. Fiche d'Identité SSOT
- **Chemin SSOT** : `config/csv/wide_isochrone_tuples_cfg.csv`.
- **Dimensions physiques** : `836` lignes physiques = `1` ligne d'en-tête (`# config/csv/wide_isochrone_tuples_cfg.csv`) + `21` lignes de dictionnaire documentaire `# [BUSINESS RULES & ENUMS DICTIONARY]` + `1` ligne d'en-tête CSV + **`813` lignes de données** $\times$ **`19` colonnes** (`col[0]` à `col[18]`, sans colonne `cardinality` supprimée).
- **Clé primaire (`col[0]`)** : `tuple_slug` (`813` clés uniques en **bijection stricte `1:1`** avec `config/csv/routing_tuples_cfg.csv`).
- **Clé `.ini` associée** : `build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv` dans `config/ini/iso_build_wide_feature_table_res12.ini` (accompagnée de `min_footprint_pct = 2.0`, `z_order_window_size = 25000` et `use_isochrones_res9_mask = True`).
- **Étape DAG consommatrice** : `ISO 52` (`build_wide_feature_table_res12`), orchestrée par `BuildWideFeatureTableRes12Executor` (`executors/exec_build_wide_feature_table_res12.py`), `WideFeatureTableRes12Processor` (`core/logic_build_wide_feature_table_res12.py`), `WideRes12TuplesMixin` (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py`), `WideRes12MatrixMixin` (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py`) et les `5` micro-SQL `01_selected_tuples_and_spine.sql`, `02_reachable_counts.sql`, `03_window_reachability.sql` (mode repli fenêtré sur `res12_tt_edges.parquet`), `04_prepare_res9_targets.sql` et `05_res9_isochrone_reachability.sql` (chemin primaire `K = ∞` & vrai `transit` GTFS sur le masque offline `INFRA 40/45` `valhalla_isochrones_res9.parquet`, `[REG-VAL-12]`).
- **Contrats YAML cibles (`config/contracts/contract_build_wide_feature_table_res12.yaml`)** :
  1. `wide_feature_bool_res12.parquet` : `9` colonnes d'épine dorsale statiques (`h3_res12`, `h3_res9`, `origin_res11`, `street_fr`, `road_class`, `has_bosa_address`, `has_building_3d`, `has_poi`, `has_transit_stop`) + colonnes dynamiques `BOOLEAN` (`has_<tuple_slug>` et `has_<slug_or_macro>_<c>m_<mode>`) ;
  2. `wide_feature_count_res12.parquet` : `12` colonnes d'épine dorsale statiques (`h3_res12`, `h3_res9`, `origin_res11`, `street_fr`, `road_class`, `bosa_address_count`, `residential_units_est`, `building_3d_count`, `poi_total_count`, `commercial_poi_count`, `transit_stop_count`, `green_canopy_count`) + colonnes dynamiques `INTEGER` (`<tuple_slug>_local_count` et `<slug_or_macro>_<c>m_<mode>_count`).
  Les colonnes dynamiques des deux fichiers sont validées avant export par `validate_dynamic_wide_res12_columns()` dans `core/audit/utils_parquet_contracts.py` (`[GLOBAL-ARC-36]`, `[REG-H3-SCH-03]`).

### 1.2. Bijection `1:1` et Verrou Croisé avec `routing_tuples_cfg.csv` (`[REG-VAL-08]`, `[GLOBAL-ARC-30]`)
Les `6` premières colonnes (`tuple_slug`, `entity_role`, `primary_cat`, `secondary_cat`, `routing_stratum`, `quota_group_slug`) sont 100 % identiques entre `routing_tuples_cfg.csv` et `wide_isochrone_tuples_cfg.csv` (vérifié aussi statiquement par `mixin_csv_sovereignty_auditor.py`). Au démarrage de `ISO 52`, `WideRes12TuplesMixin.get_wide_isochrone_tuples_cfg()` (`mixin_wide_res12_tuples.py`) charge simultanément les deux fichiers CSV et applique deux assertions *Fail-Fast* :
1. **Identité des clés et des strates** : si un `tuple_slug` est absent de `routing_tuples_cfg.csv` ou si son `routing_stratum` diffère entre les deux CSV, une `ValueError` taguée `[REG-VAL-08] [GLOBAL-ARC-30] routing_stratum mismatch` interrompt l'exécution ;
2. **Cohérence d'émission d'isochrones individuels** : tout tuple ayant `enabled = true` et `emit_individual_iso_cols = true` dans `wide_isochrone_tuples_cfg.csv` doit obligatoirement posséder `enabled = true` et `knn_quota >= 1` dans `routing_tuples_cfg.csv`, sinon une `ValueError` taguée `[REG-VAL-08] [GLOBAL-ARC-25]` est levée.

### 1.3. Séparation `emit_local_col` (`754` Tuples) vs `emit_individual_iso_cols` (`75` Tuples) & Pondération `entity_weight`
Sous l'architecture `Variante B` (`[REG-VAL-08]`), le CSV dissocie radicalement la présence physique sur façade de l'accessibilité par isochrone :
- **Présence physique sur façade (`emit_local_col = true`, `754` tuples sur `755` actifs)** :
  - Alimentée par la table `tmp_wide12_local_entities` (`02_reachable_counts.sql`), qui compte les entités physiquement snappées sur l'aimant `f.h3_res12 != 0` (`ov_super_magnet_features.parquet` + `gtfs_magnet_features.parquet`, `[REG-WIDE-02]`), en appliquant aux `POI` le même filtre d'hygiène souverain qu'en `ISO 31` (`entity_id IN (SELECT entity_id FROM targets_0d_point_res11)` lorsque le tuple est un pôle discret `0D_POINT` routé).
  - Émet la paire `has_<tuple_slug>` (`BOOLEAN`) et `<tuple_slug>_local_count` (`INTEGER`).
- **Isochrones individuels bi-bornés (`emit_individual_iso_cols = true`, exactement `75` tuples = `69` `STRATUM_0_DISCRETE_POLE` + `6` `NMS_POLE`)** :
  - Les `318` tuples diffus de `STRATUM_1..3` et les `420` tuples de `STRATUM_0_NON_ROUTED` ont tous `emit_individual_iso_cols = false` (`738` tuples), interdisant l'explosion combinatoire de colonnes d'isochrones.
  - Dans `WideRes12MatrixMixin._compute_mode_profile_matrices()` (`mixin_wide_res12_matrix.py`), la projection SQL passée à `03_window_reachability.sql` dépend de la nature du tuple :
    1. Pour les **`6` pôles pyramidaux `nms_n1_*`, `nms_n2_*`, `nms_n3_*`**, `cnt_proj = "CAST(COALESCE(SUM(t.entity_weight), 0) AS INTEGER)"` projette la **somme des masses physiques `entity_count_in_ring3`** des pôles NMS atteints dans le contour `<c>m_<mode>` ;
    2. Pour les **`69` tuples discrets `STRATUM_0_DISCRETE_POLE`** et les **`9` macro-groupes `macro_cat_*`**, `cnt_proj = "CAST(COUNT(DISTINCT t.entity_idx) AS INTEGER)"` projette le **nombre d'entités physiques distinctes** (`dedup_rule_enum = DISTINCT_ENTITY_ID`).

### 1.4. Agrégation dans les `9` `macro_feature_group` (`543` Tuples) & Couture Diffuse (`02_reachable_counts.sql`)
Les **`9` groupes `macro_cat_*`** (`macro_feature_group != 'NONE'`, couvrant `543` tuples sur `813`, vérifiés en FK stricte vers `macro_feature_groups_cfg.csv`) sont injectés comme `9` lignes synthétiques `feature_kind = 'MACRO_GROUP'` par la CTE `macro_groups` dans `01_selected_tuples_and_spine.sql` (plus un repli lexical pour les éventuels tuples dynamiques `road_<class>__<subclass>`).
Dans `02_reachable_counts.sql` :
1. Les entités diffuses `STRATUM_1..3` (`knn_quota = 0`) sont rattachées par la CTE `r11_pole_map` (Hash Join borné sur `h3_res7`) à la cellule `target_res12` (`anchor_res12`) du pôle NMS élu le plus proche partageant le même `quota_group_slug` ;
2. La CTE `macro_links` projette toutes les entités membres vers l'indice `slug_idx` de leur `macro_feature_group`, en **excluant explicitement les pôles NMS abstraits** (`AND NOT de.is_nms_pole`) afin qu'une boulangerie ou un commerce ne soit jamais compté deux fois (une fois comme entité diffuse cousue et une fois dans la masse `entity_weight` du pôle NMS).

### 1.5. Extinction `NONE` (Interdiction de `OFF`) et Triple Barrière Garantissant `DEAD_ZERO_COL = 0` (`[REG-WIDE-02]`, `[GLOBAL-ARC-30]`)
Seule la sentinelle canonique **`NONE`** est autorisée pour désactiver un contour modal ; l'ancienne sentinelle legacy OFF est **strictement interdite et bannie** par `mixin_csv_sovereignty_auditor.py`. Le pipeline garantit qu'aucune colonne dynamique uniformément nulle (`0` ou `FALSE` sur 100 % des lignes du TOI) n'est jamais écrite dans les fichiers GeoParquet de sortie grâce à une **triple barrière** :
1. **Barrière 1 — Extinction Statique CSV (`NONE`) & Synchronisation `rt.<mode>_s_m = '0:0'`** (`01_selected_tuples_and_spine.sql`) :
   - Lorsqu'un tuple individuel a `emit_individual_iso_cols = false` ou que son budget de routage vaut `'0:0'` dans `routing_tuples_cfg.csv`, son contour modal est forcé à `'NONE'` en SQL ;
   - Pour les `9` `macro_groups`, les contours par mode sont gouvernés par `macro_feature_groups_cfg.csv` (`walk = NONE` sur `macro_cat_highway_access` et `macro_cat_urban_core`, `bike = NONE` sur `macro_cat_highway_access`, `tc = NONE` sur `macro_cat_highway_access`, `macro_cat_restaurant_all` et `macro_cat_quarter_commercial`).
2. **Barrière 2 — Qualification SQL par Présence Effective & Seuil d'Empreinte `min_footprint_pct`** (`01_selected_tuples_and_spine.sql`) :
   - `emit_local_col` est ramené à `FALSE` si `s.local_cnt = 0` (aucune entité snappée sur le TOI) ;
   - `emit_individual_iso_cols` est ramené à `FALSE` si le `tuple_slug` ne possède aucune ancre routée dans `routed_slugs` (`targets_0d` / `ov_targets_1d` / `ov_targets_2d`) ;
   - Un tuple individuel n'est retenu dans `qualifying_indiv` que s'il possède au moins une émission active (`emit_local_col OR emit_individual_iso_cols`) **et** que son empreinte spatiale `Res 9` vérifie `footprint_pct >= eff_min_pct` (où `eff_min_pct` vaut `min_footprint_pct = 2.0%` par défaut, ou `0.0%` pour les **`46` tuples prioritaires** ayant `min_footprint_pct_override = 0.0`).
3. **Barrière 3 — Élagage Vectoriel NumPy Zero-Copy avant Assemblage PyArrow** (`WideRes12MatrixMixin._assemble_wide_res12_arrow_tables()` dans `mixin_wide_res12_matrix.py`) :
   - Avant d'ajouter un vecteur `local_mat[:, s_idx]` ou `cnt_mat[:, s_idx]` au dictionnaire de colonnes PyArrow, Python évalue `if int(np.any(cnt_vec > 0)) > 0:`. Tout vecteur identiquement nul sur le TOI est éliminé à la volée, garantissant **`DEAD_ZERO_COL = 0`** dans la sonde d'audit `PROBE_DEAD_OR_SATURATED_COLUMNS`.

---

## 2. Dictionnaire Exhaustif des 19 Colonnes & Énumérations de `wide_isochrone_tuples_cfg.csv`

| `col` | Nom de Colonne | Type Logique | Nb Valeurs Distinctes | Distribution Exhaustive des Valeurs & Occurrences Exactes (sur `813` lignes) | Rôle Métier & Consommation SQL / Python |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `tuple_slug` | `VARCHAR` (PK) | `813` | `813` clés uniques en bijection `1:1` avec `routing_tuples_cfg.csv`. | Identifiant du tuple donnant leur nom aux colonnes `has_<tuple_slug>`, `<tuple_slug>_local_count` et `<tuple_slug>_<c>m_<mode>_count`. |
| `col[1]` | `entity_role` | `VARCHAR` | `7` | `POI` (`561`), `BUILDING` (`175`), `LAND_USE` (`41`), `TRANSIT_STOP` (`24`), `NMS_POLE` (`6`), `HIGHWAY_ACCESS` (`4`), `TRANSIT_ROUTE` (`2`). | Identique à `routing_tuples_cfg.csv` (`col[1]`). |
| `col[2]` | `primary_cat` | `VARCHAR` | `115` | `115` catégories primaires (distribution identique à `routing_tuples_cfg.csv` `col[2]`). | Identique à `routing_tuples_cfg.csv` (`col[2]`). |
| `col[3]` | `secondary_cat` | `VARCHAR` | `655` | `655` sous-catégories secondaires (identique à `routing_tuples_cfg.csv` `col[3]`). | Identique à `routing_tuples_cfg.csv` (`col[3]`). |
| `col[4]` | `routing_stratum` | `VARCHAR` | `5` | `STRATUM_0_NON_ROUTED` (`420`), `STRATUM_2_QUARTER_R10` (`267`), `STRATUM_0_DISCRETE_POLE` (`69`), `STRATUM_1_PROXIMITY_R11` (`35`), `STRATUM_3_CATCHMENT_R9` (`22`). | Vérifié par verrou croisé `1:1` dans `get_wide_isochrone_tuples_cfg()` (`[REG-VAL-08]`). |
| `col[5]` | `quota_group_slug` | `VARCHAR` | `28` | `NONE` (`420`) + `27` groupes actifs (distribution identique à `routing_tuples_cfg.csv` `col[5]`). | Utilisé dans `02_reachable_counts.sql` pour coudre les entités diffuses `STRATUM_1..3` sur le pôle NMS du même `quota_group_slug`. |
| `col[6]` | `enabled` | `BOOLEAN` | `2` | `true` (`755`), `false` (`58`). | Active le tuple en `ISO 52`. Les `58` tuples `false` sont tous dans `STRATUM_0_NON_ROUTED` (`17` `DROP`, `2` `1D_TRACE` et `39` catégories génériques/bruit). |
| `col[7]` | `emit_local_col` | `BOOLEAN` | `2` | `true` (`754`), `false` (`59` = les `58` tuples `enabled = false` + `1` tuple `enabled = true` : `bld_civic__theatre_venue`). | Autorise l'émission de `has_<tuple_slug>` et `<tuple_slug>_local_count` si `local_cnt > 0` et `footprint_pct >= eff_min_pct`. |
| `col[8]` | `emit_individual_iso_cols` | `BOOLEAN` | `2` | `false` (`738`), `true` (`75` = `69` `STRATUM_0_DISCRETE_POLE` + `6` `NMS_POLE`). | Autorise l'émission des colonnes d'isochrones individuelles `<tuple_slug>_<c>m_<mode>_count` (`[REG-VAL-08]`). |
| `col[9]` | `macro_feature_group` | `VARCHAR` | `10` | `NONE` (`270`), `macro_cat_restaurant_all` (`148`), `macro_cat_quarter_commercial` (`117`), `macro_cat_healthcare` (`75`), `macro_cat_park` (`59`), `macro_cat_education` (`54`), `macro_cat_public_transit` (`29`), `macro_cat_grocery` (`29`), `macro_cat_urban_core` (`23`), `macro_cat_highway_access` (`9`). | Rattache `543` tuples aux `9` macro-catégories consolidées `macro_cat_*` (`macro_feature_groups_cfg.csv`). |
| `col[10]` | `gravity_group` | `VARCHAR` | `2` | `NONE` (`779`), `food_walk` (`34` : `bld_commercial__supermarket`, `poi_food_and_beverage_store__grocery_store`, `poi_cafe__cafe`, `poi_casual_eatery__bakery`, `poi_convenience_store__convenience_store`, `chocolatier`, `butcher_shop`, etc.). | Identifie les `34` tuples alimentaires piétons de proximité quotidienne. |
| `col[11]` | `dedup_rule_enum` | `VARCHAR` | `2` | `DISTINCT_ENTITY_ID` (`796`), `NONE` (`17` : exactement les `17` tuples `geom_family = DROP` de `routing_tuples_cfg.csv`). | Règle anti-double-comptage par `entity_idx` sur les polygones multi-entrées et segments routiers (`03_window_reachability.sql` / `05_res9_isochrone_reachability.sql`). |
| `col[12]` | `min_footprint_pct_override` | `DOUBLE` | `2` | `-1.0` (`767` : utilise la clé `.ini` `min_footprint_pct = 2.0`), `0.0` (`46` : force le seuil d'empreinte à `0.0%`). | Exonère les `46` tuples régaliens/structurants du seuil de couverture territoriale `Res 9` de `2.0%`. |
| `col[13]` | `walk_contours_min_m` | `VARCHAR` | `5` | `NONE` (`430`), `5:400\|10:800\|15:1200` (`317`), `4:320\|5:400\|10:800\|15:1200` (`39`), `4:320\|5:400\|10:800\|15:1200\|20:1600` (`16`), `4:320\|5:400\|10:800` (`11` : les `11` `stop_*__stop_bus`). | Paires bi-bornées `<min>:<max_dist_m>` pour le mode `walk` (`pedestrian`), incluant les paliers courts `4:320` et étendus `20:1600`. |
| `col[14]` | `bike_contours_min_m` | `VARCHAR` | `7` | `NONE` (`441`), `5:1250\|10:2500` (`350`), `5:1500\|10:3000\|15:4500\|30:9000` (`11`), `5:1250\|10:2500\|30:9000` (`5`), `5:1500\|10:3500` (`3` : `nms_n2_*`), `5:1500\|10:3000\|15:4500` (`2`), `10:3000\|20:5000\|30:9000` (`1` : `nms_n3_urban_core_hub`). | Paires bi-bornées `<min>:<max_dist_m>` pour le mode `bike` (`bicycle`), incluant le palier long `30:9000`. |
| `col[15]` | `tc_contours_min_m` | `VARCHAR` | `5` | `NONE` (`703`), `15:5000\|30:12000` (`90`), `15:5000\|30:12000\|45:20000` (`16`), `15:5000` (`3` : `nms_n2_*`), `15:5000\|30:10000\|45:20000` (`1` : `nms_n3_urban_core_hub`). | Paires bi-bornées `<min>:<max_dist_m>` pour le mode `tc` (`transit`), incluant le palier régional `45:20000`. |
| `col[16]` | `auto_contours_min_m` | `VARCHAR` | `5` | `NONE` (`442`), `5:3000\|10:6000\|15:10000` (`343`), `5:3000\|10:6000\|15:10000\|30:25000` (`24`), `5:2500\|10:5000` (`3` : `nms_n2_*`), `10:5000\|15:10000\|30:25000` (`1` : `nms_n3_urban_core_hub`). | Paires bi-bornées `<min>:<max_dist_m>` pour le mode `auto`, incluant le palier régional `30:25000`. |
| `col[17]` | `contract_ref` | `VARCHAR` | `1` | `wide_feature_bool_res12` (`813`). | Référence de contrat YAML vérifiée statiquement dans `config/contracts/contract_build_wide_feature_table_res12.yaml`. |
| `col[18]` | `code_entrypoint` | `VARCHAR` | `1` | `core/logic_build_wide_feature_table_res12.py` (`813`). | Module Python souverain de `ISO 52`. |

### Liste Exhaustive des `46` Tuples Prioritaires avec `min_footprint_pct_override = 0.0` (`col[12]`)
Ces `46` tuples sont toujours émis dès qu'au moins une entité est présente ou atteignable sur le TOI (`cnt_vec > 0`), même si leur empreinte territoriale `Res 9` est inférieure à `2.0%` :
- **`24` arrêts de transport public multi-pays (`TRANSIT_STOP`, `13/13` opérateurs)** : les `6` tuples `BE` (`STIB`, `De Lijn`, `TEC`, `SNCB`), `3` `LU` (`Mobiliteit_LU`), `10` `FR` (`SNCF_OpenData`, `Grand_Est`, `Ilevia`, `DKBus`, `Stibus`, `Transvilles`), `3` `NL` (`OVapi_NL`) et `2` `DE` (`DELFI_DE`) ;
- **`4` accès routiers structurants (`HIGHWAY_ACCESS`)** : `highway_motorway_onramp`, `highway_motorway_axis`, `highway_primary_road`, `highway_secondary_road` ;
- **`5` usages du sol régaliens (`LAND_USE`)** : `lu_education__school`, `lu_park__park`, `lu_education__college`, `lu_medical__hospital`, `lu_education__university` ;
- **`2` bâtiments régaliens (`BUILDING`)** : `bld_education__school`, `bld_medical__hospital` ;
- **`5` POIs régaliens (`POI`)** : `poi_food_and_beverage_store__grocery_store`, `poi_pharmacy_and_drug_store__pharmacy`, `poi_hospital__hospital`, `poi_government_office__government_office`, `poi_government_office__town_hall` ;
- **`6` pôles pyramidaux (`NMS_POLE`)** : `nms_n1_retail_daily`, `nms_n1_transit_hub_surface`, `nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`, `nms_n3_urban_core_hub`.

### Liste Exhaustive des `17` Tuples avec `dedup_rule_enum = NONE` (`col[11]`)
Ces `17` tuples correspondent exactement aux `17` artefacts géométriques `geom_family = DROP` de `routing_tuples_cfg.csv` (tous avec `enabled = false`, `emit_local_col = false`, `emit_individual_iso_cols = false`, `NONE` sur les 4 modes) :
`lu_transportation__traffic_island`, `lu_transportation__highway`, `bld_civic__house`, `bld_commercial__house`, `bld_entertainment__house`, `bld_religious__house`, `bld_medical__house`, `bld_education__house`, `bld_civic__apartments`, `bld_religious__apartments`, `bld_education__apartments`, `bld_entertainment__apartments`, `bld_commercial__apartments`, `bld_medical__apartments`, `poi_parking__parking`, `poi_public_plaza__public_plaza`, `poi_train_station__train_station`.

---

## 3. Projection de `wide_isochrone_tuples_cfg.csv` dans l'Hypercube `4 Axes × 6 Modalités`

| Dimension de l'Hypercube | Colonnes de `wide_isochrone_tuples_cfg.csv` | Rôle de Contrôle & Matérialisation en `ISO 52` | Cellules Forcées à Vide (`NONE` / `false`) |
| :--- | :--- | :--- | :--- |
| **Axe $A_1$ (`level_id`)** | `tuple_slug`, `routing_stratum` | Projette toutes les échelles (`L0` local/discret et `L1..L3` pôles NMS `Res 11/10/9`) sur l'épine dorsale unique à grain `h3_res12`. | Les `6` pôles `NMS_POLE` n'ont aucune présence physique locale dans `ov_super_magnet_features.parquet` (`s.local_cnt = 0` $\implies$ aucune colonne `has_nms_n*` locale). |
| **Axe $A_2$ (`routing_stratum`)** | `routing_stratum`, `macro_feature_group` | Maintient les `5` strates `_VALID_ROUTING_STRATA` sur les tuples individuels et crée la $6^{\text{e}}$ strate synthétique `MACRO_GROUP_CONSOLIDATED` pour les `9` `macro_cat_*`. | `58` tuples techniques de `STRATUM_0_NON_ROUTED` ont `enabled = false` (`0` colonne locale, `0` colonne d'isochrone, `0` contribution macro). |
| **Axe $A_3$ (`macro_feature_group`)** | `quota_group_slug`, `macro_feature_group` (`9` groupes) | Fédère `543` tuples dans les `9` compteurs consolidés `macro_cat_*` via couture diffuse sur les pôles NMS de même `quota_group_slug`. | `270` tuples de `STRATUM_0_NON_ROUTED` portent `macro_feature_group = 'NONE'` (aucune agrégation macro). |
| **Axe $A_4$ (`calc_rule_enum`)** | `dedup_rule_enum` (`DISTINCT_ENTITY_ID`) | Applique `COUNT(DISTINCT t.entity_idx)` pour dédupliquer les entrées multiples d'un même parc, campus ou hôpital. | Les `17` tuples `DROP` portent `dedup_rule_enum = 'NONE'` et sont exclus de toute table. |
| **Modalité $M_1$ (`routing_mode`)** | `walk_contours_min_m`, `bike_contours_min_m`, `tc_contours_min_m`, `auto_contours_min_m` | Déploie les 4 profils modaux (`walk`, `bike`, `tc`, `auto`) et le pseudo-mode `local` (`emit_local_col`). | Extinction `NONE` massive : `430` tuples à `walk = NONE`, `441` à `bike = NONE`, **`703` à `tc = NONE`**, `442` à `auto = NONE` + extinction SQL croisée avec `rt.<mode>_s_m = '0:0'`. |
| **Modalité $M_2$ (`Rang K-NN`)** | `emit_individual_iso_cols` | Consomme le masque offline `INFRA 40/45` (`valhalla_isochrones_res9.parquet`, `K = ∞`) ou, en repli, les arêtes rétro-propagées dans `res12_tt_edges.parquet` (`INFRA 50 -> ISO 37`). | Les `738` tuples à `emit_individual_iso_cols = false` ne génèrent aucune matrice d'isochrone individuelle. |
| **Modalité $M_3$ (`Horizon Spatial`)** | `emit_local_col` vs `<duration_min>:<max_dist_m>` | Sépare `tmp_wide12_local_entities` ($d=0$ sur façade) de `tmp_wide12_entity_res12_targets` (double borne conjonctive $t \le 60c \land d_{\text{net}} \le d_{\max}$). | `59` tuples ont `emit_local_col = false` ; `738` tuples ont `emit_individual_iso_cols = false`. |
| **Modalité $M_4$ (`Pondération`)** | `entity_role = 'NMS_POLE'`, `gravity_group` (`34` `food_walk`) | Projette `SUM(t.entity_weight)` sur les `6` pôles `nms_n*` et `COUNT(DISTINCT t.entity_idx)` sur les `69` tuples discrets et `9` `macro_cat_*`. | Dans `macro_links` (`02_reachable_counts.sql`), `AND NOT de.is_nms_pole` force à `0` le poids des pôles NMS abstraits au sein des `macro_cat_*` pour empêcher tout double comptage. |
| **Modalité $M_5$ (`Urbain/Rural`)** | `min_footprint_pct_override` (`-1.0` vs `0.0`) | Protège les `46` équipements structurants (`0.0`) contre l'élagage sur les TOI ruraux ou peu denses, tout en élaguant les tuples rares (`< 2.0%` des cellules `Res 9`). | Tout tuple à `-1.0` couvrant moins de `2.0%` des cellules `Res 9` du TOI est écarté par `qualifying_indiv`. |
| **Modalité $M_6$ (`Typage & Monotonie`)** | `contract_ref` (`wide_feature_bool_res12`) | Matérialise la dualité `BOOLEAN` (`cnt_vec > 0`) / `INTEGER` (`int32`) sous l'invariant de monotonie $C_{c_1} \le C_{c_2} \le C_{c_3}$ (`PROBE_ISOCHRONE_MONOTONICITY`). | Tout vecteur `cnt_vec` identiquement nul (`np.any(cnt_vec > 0) == False`) est purgé avant l'export PyArrow (`DEAD_ZERO_COL = 0`). |

---

## 4. Décodage de 2 Lignes Représentatives (Cas Nominaux)

### 4.1. Cas Nominal 1 — Pôle Discret `STRATUM_0_DISCRETE_POLE` à Émission Complète (`poi_food_and_beverage_store__grocery_store`, ligne 272)

```csv
poi_food_and_beverage_store__grocery_store,POI,food_and_beverage_store,grocery_store,STRATUM_0_DISCRETE_POLE,supermarket_anchor,true,true,true,macro_cat_grocery,food_walk,DISTINCT_ENTITY_ID,0.0,4:320|5:400|10:800|15:1200,5:1250|10:2500,15:5000|30:12000,5:3000|10:6000|15:10000,wide_feature_bool_res12,core/logic_build_wide_feature_table_res12.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..3]` | `tuple_slug` .. `secondary_cat` | `poi_food_and_beverage_store__grocery_store, POI, food_and_beverage_store, grocery_store` | Supermarchés et grandes épiceries alimentaires issus de `places_place`. |
| `col[4..5]` | `routing_stratum`, `quota_group_slug` | `STRATUM_0_DISCRETE_POLE, supermarket_anchor` | Locomotive alimentaire discrète mutualisée avec `bld_commercial__supermarket` dans `supermarket_anchor` (`knn_quota = 2`, `knn_safety_margin = 0`). |
| `col[6]` | `enabled` | `true` | Tuple actif en `ISO 52`. |
| `col[7]` | `emit_local_col` | `true` | Émet la présence locale sur façade `has_poi_food_and_beverage_store__grocery_store` et `poi_food_and_beverage_store__grocery_store_local_count`. |
| `col[8]` | `emit_individual_iso_cols` | `true` | Émet les colonnes d'isochrones individuelles bi-bornées sur les 4 modes. |
| `col[9]` | `macro_feature_group` | `macro_cat_grocery` | Alimente également les compteurs consolidés `has_macro_cat_grocery_*` et `macro_cat_grocery_*_count`. |
| `col[10]` | `gravity_group` | `food_walk` | Contribue à l'offre alimentaire quotidienne à pied (`34` tuples `food_walk`). |
| `col[11]` | `dedup_rule_enum` | `DISTINCT_ENTITY_ID` | Déduplication stricte par `entity_idx`. |
| `col[12]` | `min_footprint_pct_override` | `0.0` | Exonéré du seuil `min_footprint_pct = 2.0%` : ses colonnes sont émises dès qu'au moins un supermarché est présent ou atteignable sur le TOI. |
| `col[13]` | `walk_contours_min_m` | `4:320\|5:400\|10:800\|15:1200` | `4` contours piétons : $4\text{ min} \le 320\text{ m}$, $5\text{ min} \le 400\text{ m}$, $10\text{ min} \le 800\text{ m}$, $15\text{ min} \le 1\,200\text{ m}$. |
| `col[14]` | `bike_contours_min_m` | `5:1250\|10:2500` | `2` contours cyclables : $5\text{ min} \le 1\,250\text{ m}$, $10\text{ min} \le 2\,500\text{ m}$. |
| `col[15]` | `tc_contours_min_m` | `15:5000\|30:12000` | `2` contours transport public : $15\text{ min} \le 5\,000\text{ m}$, $30\text{ min} \le 12\,000\text{ m}$. |
| `col[16]` | `auto_contours_min_m` | `5:3000\|10:6000\|15:10000` | `3` contours automobiles : $5\text{ min} \le 3\,000\text{ m}$, $10\text{ min} \le 6\,000\text{ m}$, $15\text{ min} \le 10\,000\text{ m}$. |
| `col[17..18]` | `contract_ref`, `code_entrypoint` | `wide_feature_bool_res12, core/logic_build_wide_feature_table_res12.py` | Liaison contractuelle et module Python de `ISO 52`. |

- **Filtre d'hygiène souverain & Colonnes exactes matérialisées dans les 2 GeoParquet de sortie** :
  1. **Cohérence locale vs routée (`01_selected_tuples_and_spine.sql` & `02_reachable_counts.sql`)** : comme `poi_food_and_beverage_store__grocery_store` appartient à `routed_0d_poi_slugs`, seules les entités `entity_id` ayant survécu au filtre d'hygiène souverain de `ISO 31` (`valid_0d_poi_entities` dans `targets_0d_point_res11.parquet`) sont admises dans `tmp_wide12_local_entities`. Un POI parasite rejeté en `ISO 31` ne peut donc jamais polluer `<tuple_slug>_local_count`.
  2. **Les `12` colonnes générées dans `wide_feature_bool_res12.parquet` (`BOOLEAN`)** :
     - `1` colonne locale : `has_poi_food_and_beverage_store__grocery_store` ;
     - `4` colonnes `walk` : `has_poi_food_and_beverage_store__grocery_store_4m_walk`, `..._5m_walk`, `..._10m_walk`, `..._15m_walk` ;
     - `2` colonnes `bike` : `has_poi_food_and_beverage_store__grocery_store_5m_bike`, `..._10m_bike` ;
     - `2` colonnes `tc` : `has_poi_food_and_beverage_store__grocery_store_15m_tc`, `..._30m_tc` ;
     - `3` colonnes `auto` : `has_poi_food_and_beverage_store__grocery_store_5m_auto`, `..._10m_auto`, `..._15m_auto`.
  3. **Les `12` colonnes générées dans `wide_feature_count_res12.parquet` (`INTEGER`)** :
     - `1` colonne locale : `poi_food_and_beverage_store__grocery_store_local_count` ;
     - `11` colonnes d'isochrones : `4m/5m/10m/15m_walk_count`, `5m/10m_bike_count`, `15m/30m_tc_count`, `5m/10m/15m_auto_count`.

### 4.2. Cas Nominal 2 — Commerce Diffus `STRATUM_1_PROXIMITY_R11` sous `Variante B` (`poi_casual_eatery__bakery`, ligne 286)

```csv
poi_casual_eatery__bakery,POI,casual_eatery,bakery,STRATUM_1_PROXIMITY_R11,nms_n1_retail_daily,true,true,false,macro_cat_grocery,food_walk,DISTINCT_ENTITY_ID,-1.0,5:400|10:800|15:1200,5:1250|10:2500,15:5000|30:12000,5:3000|10:6000|15:10000,wide_feature_bool_res12,core/logic_build_wide_feature_table_res12.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..5]` | `tuple_slug` .. `quota_group_slug` | `poi_casual_eatery__bakery, POI, casual_eatery, bakery, STRATUM_1_PROXIMITY_R11, nms_n1_retail_daily` | Boulangerie-pâtisserie de proximité quotidienne rattachée à la strate pyramidale `STRATUM_1_PROXIMITY_R11` et au groupe `nms_n1_retail_daily`. |
| `col[6..7]` | `enabled`, `emit_local_col` | `true, true` | Émet la présence physique directe sur la façade (`has_poi_casual_eatery__bakery` et `poi_casual_eatery__bakery_local_count`) si l'empreinte `Res 9` atteint `2.0%`. |
| `col[8]` | `emit_individual_iso_cols` | `false` | **Verrou `Variante B`** : aucune colonne `poi_casual_eatery__bakery_<c>m_<mode>_count` n'est émise (`WHEN emit_individual_iso_cols THEN ... ELSE 'NONE'` force immédiatement ses 4 colonnes de contours individuels à `'NONE'`). |
| `col[9..11]` | `macro_feature_group`, `gravity_group`, `dedup_rule_enum` | `macro_cat_grocery, food_walk, DISTINCT_ENTITY_ID` | Rattache la boulangerie au compteur consolidé `macro_cat_grocery` avec déduplication par `entity_idx`. |
| `col[12]` | `min_footprint_pct_override` | `-1.0` | Délègue au seuil standard `min_footprint_pct = 2.0%` de `iso_build_wide_feature_table_res12.ini`. |
| `col[13..16]` | `walk_contours_min_m` .. `auto_contours_min_m` | `5:400\|10:800\|15:1200`, `5:1250\|10:2500`, `15:5000\|30:12000`, `5:3000\|10:6000\|15:10000` | Spécifications de contours conservées dans le CSV pour référence de profil, mais éteintes au niveau individuel par `emit_individual_iso_cols = false` (les contours consolidés de `macro_cat_grocery` étant pilotés par `macro_feature_groups_cfg.csv`). |
| `col[17..18]` | `contract_ref`, `code_entrypoint` | `wide_feature_bool_res12, core/logic_build_wide_feature_table_res12.py` | Contrat et point d'entrée de `ISO 52`. |

- **Trace SQL de la Couture Diffuse (`02_reachable_counts.sql`)** :
  - Bien qu'aucune boulangerie ne soit routée individuellement dans Valhalla (`knn_quota = 0` dans `routing_tuples_cfg.csv`), la CTE `diffuse_entities` récupère chaque boulangerie de `ov_super_magnet_features.parquet`, identifie son `quota_group_slug = 'nms_n1_retail_daily'`, et la coud via `r11_pole_map` sur la cellule `target_res12` (`anchor_res12`) du pôle `nms_n1_retail_daily` élu le plus proche dans le même bloc `h3_res7`.
  - Ainsi, dès qu'un aimant `origin_res12` atteint ce pôle `nms_n1_retail_daily` en moins de $10\text{ min}$ à pied (via le masque `INFRA 40/45` ou le repli `res12_tt_edges.parquet`), la boulangerie est comptabilisée dans `macro_cat_grocery_10m_walk_count` et `has_macro_cat_grocery_10m_walk` !

---

## 5. Décodage de 2 Lignes Ésotériques (Cas Limites / Exceptions Métier)

### 5.1. Cas Limite 1 — L'Unique Tuple Actif sans Colonne Locale ni Isochrone Individuel (`bld_civic__theatre_venue`, ligne 223)

```csv
bld_civic__theatre_venue,BUILDING,civic,theatre_venue,STRATUM_3_CATCHMENT_R9,nms_n3_urban_core_hub,true,false,false,macro_cat_urban_core,NONE,DISTINCT_ENTITY_ID,-1.0,5:400|10:800|15:1200,5:1250|10:2500,NONE,5:3000|10:6000|15:10000,wide_feature_bool_res12,core/logic_build_wide_feature_table_res12.py
```

- **Singularité statistique** : sur les `755` lignes du CSV ayant `enabled = true`, `bld_civic__theatre_venue` est **la seule et unique ligne (`1` sur `755`)** qui possède simultanément `enabled = true`, `emit_local_col = false` et `emit_individual_iso_cols = false` !
- **Justification architecturale et comportement SQL dans `01_selected_tuples_and_spine.sql` & `02_reachable_counts.sql`** :
  1. Dans Overture Maps, les salles de théâtre et d'opéra existent à la fois comme POI (`poi_theatre_venue__theatre_venue`, ligne 343, qui a `enabled = true` et `emit_local_col = true`) et comme polygone de bâtiment (`bld_civic__theatre_venue`, ligne 223). Émettre deux colonnes locales distinctes `has_bld_civic__theatre_venue` et `has_poi_theatre_venue__theatre_venue` créerait une redondance colinéaire sur les façades culturelles.
  2. En posant `enabled = true` mais `emit_local_col = false` et `emit_individual_iso_cols = false` sur `bld_civic__theatre_venue` :
     - Dans `01_selected_tuples_and_spine.sql`, la CTE `qualifying_indiv` filtre `WHERE (emit_local_col OR emit_individual_iso_cols) AND footprint_pct >= eff_min_pct` : `bld_civic__theatre_venue` est donc **exclu de `qualifying_indiv`** et ne génère aucune colonne individuelle dans `wide_feature_bool_res12.parquet` ni `wide_feature_count_res12.parquet` ;
     - En revanche, comme `is_enabled = true` et `macro_feature_group = 'macro_cat_urban_core'`, `bld_civic__theatre_venue` est retenu en amont dans `enriched_indiv` et dans `diffuse_entities` / `macro_links` (`02_reachable_counts.sql`). Tout bâtiment de théâtre snappé sur la voirie contribue ainsi silencieusement aux compteurs consolidés `macro_cat_urban_core_local_count` et `macro_cat_urban_core_<c>m_<mode>_count` sans créer de colonne individuelle redondante !

### 5.2. Cas Limite 2 — Extinction Totale `DROP` (`lu_transportation__traffic_island`, ligne 82) vs Auto-Extinction Locale d'une Cible `1D_ENTRY` (`highway_motorway_onramp`, ligne 48)

```csv
lu_transportation__traffic_island,LAND_USE,transportation,traffic_island,STRATUM_0_NON_ROUTED,NONE,false,false,false,NONE,NONE,NONE,-1.0,NONE,NONE,NONE,NONE,wide_feature_bool_res12,core/logic_build_wide_feature_table_res12.py
highway_motorway_onramp,HIGHWAY_ACCESS,motorway,onramp,STRATUM_0_DISCRETE_POLE,highway_motorway_onramp,true,true,true,macro_cat_highway_access,NONE,DISTINCT_ENTITY_ID,0.0,NONE,NONE,NONE,5:3000|10:6000|15:10000|30:25000,wide_feature_bool_res12,core/logic_build_wide_feature_table_res12.py
```

- **Justification architecturale comparée** :
  1. **`lu_transportation__traffic_island` (représentant des `17` tuples `DROP` à `dedup_rule_enum = NONE`)** :
     - Dans Overture Maps `base_land_use`, les îlots directionnels et terre-pleins routiers (`traffic_island`, `highway`) sont des micro-polygones purement géométriques dépourvus de toute fonction d'aménité ou d'habitat.
     - Ils portent `routing_stratum = STRATUM_0_NON_ROUTED`, `quota_group_slug = NONE`, `enabled = false`, `emit_local_col = false`, `emit_individual_iso_cols = false`, `macro_feature_group = NONE`, `dedup_rule_enum = NONE` et `NONE` sur les 4 modes, garantissant leur élimination dès le filtre `WHERE is_enabled` de `01_selected_tuples_and_spine.sql`.
  2. **`highway_motorway_onramp` (extinction modale asymétrique `NONE|NONE|NONE|auto` et auto-extinction SQL de `emit_local_col`)** :
     - Une bretelle d'accès autoroutier est interdite aux piétons, cyclistes et lignes régulières TC : ses contours `walk`, `bike` et `tc` sont donc à `NONE`, tandis que seul `auto_contours_min_m = 5:3000|10:6000|15:10000|30:25000` est actif (`min_footprint_pct_override = 0.0`).
     - Plus subtil encore : dans le CSV, `highway_motorway_onramp` déclare `emit_local_col = true`. Or, les cibles `HIGHWAY_ACCESS` (`1D_ENTRY`) ne proviennent pas de `ov_super_magnet_features.parquet` (`OVERTURE 50`), mais de `ov_highway_access_targets.parquet` (`OVERTURE 48`) et `ov_targets_1d_line_res11.parquet` (`OVERTURE 60`) !
     - Dans `01_selected_tuples_and_spine.sql`, la CTE `raw_occ` marque les lignes de `ov_super_magnet_features` / `gtfs_magnet_features` avec `TRUE AS is_local_occ` et les lignes de `ov_targets_1d_line_res11` avec `FALSE AS is_local_occ`. Par conséquent, pour `highway_motorway_onramp`, `s.local_cnt = COUNT(DISTINCT CASE WHEN is_local_occ THEN h3_res9 END)` vaut **`0`**, et l'expression `(c.emit_local_col AND COALESCE(s.local_cnt, 0) > 0) AS emit_local_col` bascule automatiquement `emit_local_col` à **`FALSE`** ! Ce mécanisme évite l'émission d'une colonne locale `has_highway_motorway_onramp` qui serait toujours à `0` sur les aimants habitables (`DEAD_ZERO_COL = 0` `[REG-WIDE-02]`), tout en émettant les `4` colonnes d'isochrones `highway_motorway_onramp_5m/10m/15m/30m_auto_count`.
