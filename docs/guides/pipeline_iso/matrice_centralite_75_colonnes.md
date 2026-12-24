# docs/guides/pipeline_iso/matrice_centralite_75_colonnes.md

# Étape `38` (`compute_tt_matrix_res12`, `0` Appel HTTP) : Fusion Locale/Macro, Déduplication `entity_idx`, Pivot Vectorisé & Catalogue Complet des `75` Colonnes (`Niveau 0` + `Niveaux 1..3 NMS`)

Ce guide documente l'architecture *Zero-HTTP* de l'étape `38` (**`compute_tt_matrix_res12`**) au sein de la topologie **`4` DAGs / `29` étapes** (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS`, projections **`EPSG:3035`** / **`OGC:CRS84`** `always_xy = true` `[GLOBAL-ARC-10]`), qui synthétise pour chaque aimant `h3_res12` un vecteur dense de **`75` indicateurs de centralité multimodale DaaS** dans `res12_tt_matrix.parquet` (`config/contracts/contract_compute_tt_matrix_res12.yaml`, `config/csv/wide_daas_kpis_cfg.csv`, `core/logic_compute_tt_matrix_res12.py` et `core/sql/compute_tt_matrix_res12/01..04_*.sql`) (`[REG-VAL-05]`, `[REG-VAL-08]`, `[GLOBAL-ARC-36]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`). La baseline commerciale certifiée est **`benelux_fr_de`** (`14.97M` / `14 968 592` cellules `H3 Res 12`, `2 682` tuiles `H3 Res 6`), validée en développement sur la double sentinelle canonique **`TEST_ONLY`** (**`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t`) ; les quantiles Bruxelles (`266,702` aimants) ci-dessous constituent une référence historique d'étalonnage **`TEST_ONLY`**.

---

## 1. Architecture *Zero-HTTP* en 4 Micro-SQL (`core/sql/compute_tt_matrix_res12/01..04_*.sql`)

L'étape `38` n'émet **aucun appel réseau vers Valhalla** (`0` requête HTTP) : elle opère intégralement en C++/DuckDB in-memory et out-of-core à travers quatre micro-fichiers SQL ($\le 120$ lignes chacun, conformes au plafond fractal `[GLOBAL-ARC-31]`) :

1. **`01_targets_and_parents.sql` (`91` lignes) — Épine dorsale `tmp_tt_road_magnets` & Cibles unifiées `tmp_tt_entity_targets`** :
   - Construit `tmp_tt_road_magnets` en joignant `1:1` sur `h3_res12` : `super_magnet_index` (`ISO 21`), `ov_magnet_nuisances_res12` / `gtfs_magnet_nuisances_res12` (**`OVERTURE 50`** + **`ISO 15`**, fournissant `dist_motorway_track_m`, `dist_primary_track_m`, `dist_rail_track_m`, `dist_tram_track_m`, `dist_park_perim_m`, `dist_campus_perim_m`), `derived/routing/ov_origin_res12_to_res11_map.parquet` (**`OVERTURE 58`**, fournissant `origin_res11` et `dist_to_parent_anchor_m`) et `magnet_pyramid_scores_res12` (`ISO 25`, fournissant `gravity_scale_ratio_n1_n2` et `gravity_scale_ratio_n2_n3`) ;
   - Construit `tmp_tt_entity_targets` en unifiant toutes les cibles d'**`ISO 31`** + **`OVERTURE 60`** (et `elected_nms_poles_res11`), en résolvant leur groupe `cat_key = COALESCE(NULLIF(TRIM(rt.quota_group_slug), 'NONE'), u.tuple_slug)`, leur poids gravitaire `entity_weight` (`1` pour les cibles discrètes, `GREATEST(1, entity_count_in_ring3)` pour les pôles `NMS_POLE`), leur drapeau alimentaire `is_food_slug` (`supermarket_anchor` ou `nms_n1_retail_daily`), et leur identifiant entier d'entité physique **`entity_idx = DENSE_RANK() OVER (ORDER BY entity_id ASC)`**.
2. **`02_tt_matrix_and_edges.sql` (`98` lignes) — Fusion Locale/Macro, Déduplication `entity_idx`, Classement `rk <= 3` & Gravité/Sinuosité** :
   - **`tmp_tt_all_edges`** : unit les arêtes locales de `res12_tt_edges.parquet` ($\le 1800\text{ s}$) avec les arêtes régionales de **`macro_edges_res9_cache`** (**`INFRA 50`**, partitions `h3_res6_v3` lues à `0` HTTP) projetées sur chaque aimant `h3_res12` via `m.h3_res9 = me.parent_res9` et pénalisées par le temps d'approche local $\text{ROUND}(d_{\text{parent\_anchor\_m}} / v_{\text{mode}})$. L'apport des arêtes macro `Res 9` permet de renseigner sans aucun `NULL` (`0.00%` `Null_Pct`) les temps d'accès aux gares SNCB, hôpitaux et mairies même lorsqu'ils dépassent $1800\text{ s}$ en périphérie ;
   - **`tmp_tt_entity_ranked`** : déduplique les portes multiples par `(origin_res12, mode, cat_key, entity_idx)`, injecte `transit_fallback` pour toutes les catégories actives en `routing_mode = 'transit'` dans `wide_daas_kpis_cfg.csv`, et extrait le Top-3 des entités physiques distinctes (`QUALIFY rk <= 3`) ;
   - **`tmp_tt_gravity_circuity`** : calcule en une passe par `origin_res12` la sinuosité piétonne médiane `circuity_walk` et le potentiel gravitaire alimentaire `gravity_food_walk`.
3. **`03_tt_matrix_pivot.sql` (`96` lignes) — Pivot Vectorisé `tmp_tt_pivot_aux` & Projection des `75` Colonnes Z-Ordered** :
   - Exécute un unique `GROUP BY origin_res12` avec `50` agrégats conditionnels `MAX(travel_time_sec) FILTER (WHERE mode = ... AND cat_key = ... AND rk = ...)` et `MAX(network_dist_m) FILTER (...)` ;
   - Applique les chaînes de cohérence intermodale (`COALESCE(p.sn_bk1, p.sn_wk1)`, `COALESCE(p.sn_tc1, p.sn_wk1)`, `COALESCE(p.sn_au1, p.sn_tc1)`) et d'ordre K-NN (`COALESCE(p.pk_tt2, p.pk_tt1)`), calcule les `4` familles de ratios et matérialise `res12_tt_matrix` triée par **`ORDER BY m.h3_res12 ASC`** (`[GLOBAL-ARC-50]`).
4. **`04_block_batches.sql` (`59` lignes) — Sondes Diagnostiques `tmp_tt_order_violations` & `tmp_tt_barrier_enclave_top5`**.

---

## 2. Pourquoi la Déduplication par `entity_idx` Avant le Classement `rk <= 3` Est Critique (`02_tt_matrix_and_edges.sql`)

En **`OVERTURE 60`** (`overture_build_routing_targets`, artefact `derived/routing/ov_targets_2d_multi_street.parquet`), un grand équipement polygonal (`2D_POLY`) génère plusieurs nœuds d'entrée `target_res12` distincts autour de son périmètre :
- Un parc régional ou communal (`lu_park__park`, `cat_key = 'major_park'`) en tier `R2_3_AT_RES11` ou `R3_ALL_AT_RES10` possède de **3 à 20 entrées `target_res12`** ;
- Un complexe hospitalier (`lu_medical__hospital` / `bld_medical__hospital`, `cat_key = 'hospital'`) ou une grande école primaire (`lu_education__school`, `cat_key = 'edu_kindergarten_primary'`) possède **2 à 6 entrées sur des rues adjacentes**, toutes rattachées au **même `entity_id`** (donc au même `entity_idx`).

Si le classement `ROW_NUMBER() OVER (PARTITION BY origin_res12, mode, cat_key ORDER BY travel_time_sec ASC)` était exécuté directement sur les nœuds `target_res12`, alors pour un riverain d'un parc ou d'un hôpital :
- `rk = 1` ($tt_1$) serait la porte Nord du parc à $120\text{ s}$ ;
- `rk = 2` ($tt_2$) serait la porte Est du **même parc** à $145\text{ s}$ (au lieu du 2e parc distinct du quartier !) ;
- `rk = 3` ($tt_3$) serait la porte Sud du **même parc** à $170\text{ s}$, écrasant artificiellement `tt2_park_walk_s`, `delta_tt3_tt1_park_walk_s` et `disp_ratio_hospital_auto` !

La CTE **`entity_best_base`** (`02_tt_matrix_and_edges.sql:25-33`) verrouille mathématiquement l'indépendance physique des rangs $K \in \{1, 2, 3\}$ en groupant d'abord par **`entity_idx`** :

```sql
WITH entity_best_base AS (
    SELECT
        e.origin_res12, e.mode, t.cat_key, t.entity_idx,
        MIN(e.travel_time_sec)::INTEGER AS travel_time_sec,
        MIN(e.network_dist_m)::INTEGER AS network_dist_m,
        MIN(t.lat)::DOUBLE AS tgt_lat,
        MIN(t.lon)::DOUBLE AS tgt_lon
    FROM tmp_tt_all_edges e
    JOIN tmp_tt_entity_targets t ON e.target_res12 = t.target_res12
    GROUP BY e.origin_res12, e.mode, t.cat_key, t.entity_idx
)
```

Ainsi, chaque entité physique `entity_idx` n'est représentée pour une origine $o_{12}$ et un mode $m$ que par **son entrée la plus rapide (`MIN(e.travel_time_sec)`)**, et les rangs `rk = 1`, `rk = 2` et `rk = 3` désignent toujours **trois équipements physiquement distincts**.

---

## 3. Catalogue Exhaustif des `75` Colonnes de `res12_tt_matrix.parquet` avec leurs Quantiles Réels sur Bruxelles (`266,702` Aimants)

Les tables ci-dessous dressent le catalogue complet des **`75` colonnes** (`50 + 4 + 7 + 5 + 9 = 75`) dans leur ordre exact du contrat `config/contracts/contract_compute_tt_matrix_res12.yaml`, enrichi des quantiles réels issus du run de référence Bruxelles (`38_compute_tt_matrix_res12/reports/01_report_centrality_kpis_and_barrier_anomalies.txt`, Table 2) :

### 3.1. Bloc 1 — Épine Dorsale `SPINE_IDENTITY` (`5` Colonnes, `LEVEL_0_NON_ROUTED` / `STRATUM_0_NON_ROUTED`)

| `#` | Colonne (`kpi_col_name`) | Type | `Null_Pct` | `Uncapped_Pct` | `Min` | `P10` | `Median` | `P90` | `Max` | `Mean` | Description & Source |
| :-: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `1` | `h3_res12` | `BIGINT` | `0.00%` | `100.00%` | — | — | — | — | — | — | Clé primaire H3 Res 12 (`266,702` aimants, tri `ORDER BY h3_res12 ASC`). |
| `2` | `h3_res9` | `BIGINT` | `0.00%` | `100.00%` | — | — | — | — | — | — | Parent H3 Res 9 (`4,904` cellules parentes à Bruxelles). |
| `3` | `street_fr` | `VARCHAR` | `0.00%` | `100.00%` | — | — | — | — | — | — | Odonyme principal canonique de l'aimant routier. |
| `4` | `road_class` | `VARCHAR` | `0.00%` | `100.00%` | — | — | — | — | — | — | Classe fonctionnelle routière Overture (`residential`, `tertiary`, `secondary`, `primary`...). |
| `5` | `dist_to_parent_anchor_m` | `DOUBLE` | `0.00%` | `100.00%` | `0.00` | `0.00` | **`15.10`** | `24.10` | `67.70` | `12.51` | Offset euclidien pur `1.0x` `d_orig_offset_m` (m) vers l'ancre `origin_res11` (`OVERTURE 58` ; pénalité `ONEWAY` en `ISO 37` `auto` uniquement). |

### 3.2. Bloc 2 — Centralité Discrète `LEVEL_0_DISCRETE` (`34` Colonnes `KTH_NEAREST_TT_S` + `2` Colonnes `DELTA_TT_K_MINUS_1_S`, `SMALLINT`)

| `#` | Colonne (`kpi_col_name`) | Mode | `target_group_or_slug` | `Null_Pct` | `Uncapped_Pct` | `Min` | `P10` | `Median` | `P90` | `Max` | `Mean` |
| :-: | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `6` | `tt1_park_walk_s` | `pedestrian` | `major_park` | `2.93%` | `93.01%` | `0.00` | `110.00` | **`372.00`** | `1360.60` | `11871.00` | `659.51` |
| `7` | `tt2_park_walk_s` | `pedestrian` | `major_park` | `2.93%` | `90.20%` | `0.00` | `244.00` | **`580.00`** | `1649.00` | `11871.00` | `925.07` |
| `8` | `delta_tt3_tt1_park_walk_s` | `pedestrian` | `major_park` ($\Delta_{3-1}$) | `0.00%` | `94.59%` | `0.00` | `21.00` | **`282.00`** | `1014.00` | `8048.00` | `520.86` |
| `9` | `tt1_park_transit_s` | `transit` | `major_park` | `0.27%` | `99.14%` | `0.00` | `112.00` | **`370.00`** | `1019.00` | `4469.00` | `486.82` |
| `10` | `tt1_supermarket_walk_s` | `pedestrian` | `supermarket_anchor` | `5.99%` | `93.70%` | `0.00` | `184.00` | **`517.00`** | `1241.00` | `4635.00` | `626.96` |
| `11` | `tt2_supermarket_walk_s` | `pedestrian` | `supermarket_anchor` | `5.99%` | `93.64%` | `0.00` | `328.00` | **`732.00`** | `1485.00` | `4635.00` | `827.73` |
| `12` | `tt1_supermarket_auto_s` | `auto` | `supermarket_anchor` | `0.05%` | `99.94%` | `0.00` | `39.00` | **`108.00`** | `235.00` | `3665.00` | `128.14` |
| `13` | `tt1_pharmacy_walk_s` | `pedestrian` | `pharmacy` | `2.56%` | `96.87%` | `0.00` | `163.00` | **`464.00`** | `1163.00` | `6650.00` | `581.09` |
| `14` | `tt2_pharmacy_walk_s` | `pedestrian` | `pharmacy` | `2.56%` | `94.84%` | `0.00` | `280.00` | **`677.00`** | `1499.00` | `6650.00` | `813.87` |
| `15` | `delta_tt3_tt1_pharmacy_walk_s` | `pedestrian` | `pharmacy` ($\Delta_{3-1}$) | `0.00%` | `94.49%` | `0.00` | `0.00` | **`245.00`** | `1157.00` | `5093.00` | `483.15` |
| `16` | `tt1_edu_creche_walk_s` | `pedestrian` | `edu_creche_preschool` | `5.36%` | `94.64%` | `0.00` | `189.00` | **`534.00`** | `1254.00` | `1800.00` | `634.18` |
| `17` | `tt1_edu_primary_walk_s` | `pedestrian` | `edu_kindergarten_primary` | `3.71%` | `96.28%` | `0.00` | `181.00` | **`501.00`** | `1233.00` | `1800.00` | `610.36` |
| `18` | `tt2_edu_primary_walk_s` | `pedestrian` | `edu_kindergarten_primary` | `3.71%` | `96.26%` | `0.00` | `277.00` | **`664.00`** | `1450.00` | `1800.00` | `761.90` |
| `19` | `tt1_edu_secondary_transit_s` | `transit` | `edu_secondary_school` | `6.10%` | `93.89%` | `0.00` | `340.00` | **`715.00`** | `1387.00` | `1800.00` | `793.18` |
| `20` | `tt1_edu_general_walk_s` | `pedestrian` | `edu_general_school` | `1.05%` | `98.95%` | `0.00` | `124.00` | **`377.00`** | `999.00` | `1800.00` | `477.60` |
| `21` | `tt1_edu_higher_transit_s` | `transit` | `edu_higher_university` | `15.44%` | `84.48%` | `0.00` | `281.00` | **`732.00`** | `1474.00` | `2906.00` | `810.07` |
| `22` | `tt1_tram_stop_walk_s` | `pedestrian` | `stop_tram_any` | `37.77%` | `56.93%` | `0.00` | `165.00` | **`545.00`** | `1728.00` | `6398.00` | `859.92` |
| `23` | `tt1_bus_stop_walk_s` | `pedestrian` | `stop_bus_any` | `0.07%` | `99.83%` | `0.00` | `83.00` | **`280.00`** | `627.00` | `5473.00` | `332.57` |
| `24` | `tt1_metro_stop_walk_s` | `pedestrian` | `stop_metro` | `57.71%` | `39.17%` | `0.00` | `249.00` | **`826.00`** | `1727.00` | `6451.00` | `1043.79` |
| `25` | `tt1_sncb_rail_walk_s` | `pedestrian` | `sncb_rail` | **`0.00%`** | `72.11%` | `0.00` | `309.00` | **`1094.00`** | `2806.00` | `5823.00` | `1361.98` |
| `26` | `tt1_sncb_rail_bike_s` | `bicycle` | `sncb_rail` | **`0.00%`** | `99.94%` | `0.00` | `116.00` | **`374.00`** | `908.00` | `1921.00` | `456.12` |
| `27` | `tt1_sncb_rail_transit_s` | `transit` | `sncb_rail` | **`0.00%`** | `95.95%` | `0.00` | `304.00` | **`739.00`** | `1461.00` | `4721.00` | `824.81` |
| `28` | `tt1_sncb_rail_auto_s` | `auto` | `sncb_rail` | **`0.00%`** | `99.97%` | `0.00` | `65.00` | **`186.00`** | `380.00` | `2798.00` | `207.11` |
| `29` | `tt2_sncb_rail_auto_s` | `auto` | `sncb_rail` | **`0.00%`** | `99.97%` | `0.00` | `114.00` | **`268.00`** | `494.00` | `2798.00` | `287.23` |
| `30` | `tt1_park_and_ride_auto_s` | `auto` | `park_and_ride` | `0.42%` | `99.58%` | `0.00` | `243.00` | **`561.00`** | `961.00` | `1535.00` | `586.24` |
| `31` | `tt1_ev_charging_walk_s` | `pedestrian` | `ev_charging` | `15.43%` | `83.98%` | `0.00` | `348.00` | **`870.00`** | `1521.00` | `3357.00` | `907.49` |
| `32` | `tt1_ev_charging_auto_s` | `auto` | `ev_charging` | `0.13%` | `99.87%` | `0.00` | `75.00` | **`188.00`** | `345.00` | `1793.00` | `203.33` |
| `33` | `tt1_gas_station_auto_s` | `auto` | `gas_station` | `0.35%` | `99.65%` | `0.00` | `42.00` | **`118.00`** | `236.00` | `712.00` | `131.75` |
| `34` | `tt1_town_hall_transit_s` | `transit` | `town_hall` | **`0.00%`** | `89.77%` | `0.00` | `368.00` | **`824.00`** | `1818.00` | `4469.00` | `974.46` |
| `35` | `tt1_town_hall_auto_s` | `auto` | `town_hall` | **`0.00%`** | `100.00%` | `0.00` | `87.00` | **`225.00`** | `529.00` | `2903.00` | `269.35` |
| `36` | `tt1_hospital_transit_s` | `transit` | `hospital` | **`0.00%`** | `93.24%` | `0.00` | `261.00` | **`744.00`** | `1648.00` | `5502.00` | `870.41` |
| `37` | `tt1_hospital_auto_s` | `auto` | `hospital` | **`0.00%`** | `99.97%` | `0.00` | `57.00` | **`195.00`** | `471.00` | `2696.00` | `234.92` |
| `38` | `tt2_hospital_auto_s` | `auto` | `hospital` | **`0.00%`** | `99.97%` | `0.00` | `95.00` | **`251.00`** | `569.00` | `2696.00` | `295.43` |
| `39` | `tt1_motorway_onramp_auto_s` | `auto` | `highway_motorway_onramp` | `0.12%` | `99.88%` | `0.00` | `38.00` | **`164.00`** | `394.00` | `937.00` | `194.34` |
| `40` | `tt1_primary_road_auto_s` | `auto` | `highway_primary_road` | `0.15%` | `99.85%` | `0.00` | `6.00` | **`110.00`** | `341.00` | `843.00` | `149.61` |
| `41` | `tt1_secondary_road_auto_s` | `auto` | `highway_secondary_road` | `0.16%` | `99.84%` | `0.00` | `2.00` | **`78.00`** | `218.00` | `583.00` | `98.34` |

### 3.3. Bloc 3 — Centralité Pyramidale `LEVEL_1..3_NMS` (`10` Colonnes `KTH_NEAREST_TT_S`, `SMALLINT`)

| `#` | Colonne (`kpi_col_name`) | Strate NMS (`level_id`) | Mode | `Null_Pct` | `Uncapped_Pct` | `Min` | `P10` | `Median` | `P90` | `Max` | `Mean` |
| :-: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `42` | `tt1_n1_retail_daily_walk_s` | `LEVEL_1_RES11_NMS` | `pedestrian` | `58.49%` | `38.74%` | `0.00` | `370.00` | **`1028.00`** | `1731.00` | `6650.00` | `1168.38` |
| `43` | `tt1_n1_transit_hub_walk_s` | `LEVEL_1_RES11_NMS` | `pedestrian` | `50.02%` | `49.94%` | `0.00` | `385.00` | **`985.00`** | `1629.00` | `1800.00` | `995.76` |
| `44` | `tt1_n2_quarter_comm_walk_s` | `LEVEL_2_RES10_NMS` | `pedestrian` | `11.57%` | `86.52%` | `0.00` | `290.00` | **`714.00`** | `1522.00` | `8298.00` | `879.47` |
| `45` | `tt1_n2_quarter_comm_bike_s` | `LEVEL_2_RES10_NMS` | `bicycle` | `0.00%` | `100.00%` | `0.00` | `114.00` | **`280.00`** | `661.00` | `1686.00` | `342.48` |
| `46` | `tt1_n2_quarter_comm_auto_s` | `LEVEL_2_RES10_NMS` | `auto` | `0.00%` | `100.00%` | `0.00` | `68.00` | **`158.00`** | `298.00` | `1328.00` | `174.40` |
| `47` | `tt1_n2_health_local_walk_s` | `LEVEL_2_RES10_NMS` | `pedestrian` | `19.26%` | `74.52%` | `0.00` | `276.00` | **`705.00`** | `1713.00` | `6146.00` | `961.62` |
| `48` | `tt1_n2_leisure_green_walk_s` | `LEVEL_2_RES10_NMS` | `pedestrian` | `42.40%` | `53.95%` | `0.00` | `336.00` | **`893.00`** | `1705.00` | `5811.00` | `1024.23` |
| `49` | `tt1_n3_urban_core_auto_s` | `LEVEL_3_RES9_NMS` | `auto` | `0.35%` | `99.65%` | `0.00` | `101.00` | **`240.00`** | `392.00` | `651.00` | `244.65` |
| `50` | `tt1_n3_urban_core_bike_s` | `LEVEL_3_RES9_NMS` | `bicycle` | `0.00%` | `99.96%` | `0.00` | `182.00` | **`472.00`** | `855.00` | `2010.00` | `498.14` |
| `51` | `tt1_n3_urban_core_transit_s` | `LEVEL_3_RES9_NMS` | `transit` | `0.00%` | `97.35%` | `0.00` | `457.00` | **`815.00`** | `1370.00` | `4046.00` | `873.81` |

### 3.4. Bloc 4 — Distances de Nuisances `STAGE20_NUISANCE_DIST` (`4` Colonnes) & `20` Colonnes de Ratios, Sinuosité et Gravité (`DOUBLE`)
*(Voir [Quatre familles de ratios](docs/guides/pipeline_iso/quatre_familles_de_ratios.md) pour l'analyse mathématique et urbanistique détaillée des 4 familles de ratios).*

| `#` | Colonne (`kpi_col_name`) | `Calc_Rule_Enum` | Mode | `Null_Pct` | `Uncapped_Pct` | `Min` | `P10` | `Median` | `P90` | `Max` | `Mean` |
| :-: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `52` | `dist_motorway_track_m` | `STAGE20_NUISANCE_DIST` | `NONE` | `0.00%` | `100.00%` | `0.00` | `179.51` | **`1027.35`** | `2500.00` | `2500.00` | `1181.00` |
| `53` | `dist_primary_track_m` | `STAGE20_NUISANCE_DIST` | `NONE` | `0.00%` | `100.00%` | `0.00` | `67.30` | **`682.50`** | `1500.00` | `1500.00` | `776.97` |
| `54` | `dist_rail_track_m` | `STAGE20_NUISANCE_DIST` | `NONE` | `0.00%` | `80.19%` | `0.00` | `138.50` | **`881.50`** | `2000.00` | `2000.00` | `1011.06` |
| `55` | `dist_tram_track_m` | `STAGE20_NUISANCE_DIST` | `NONE` | `0.00%` | `52.52%` | `0.00` | `99.90` | **`1284.20`** | `1500.00` | `1500.00` | `959.21` |
| `56` | `quiet_motorway_access_ratio` | `QUIET_ACCESS_RATIO` | `auto` | `0.00%` | `100.00%` | `0.00` | `2.68` | **`6.12`** | `9.83` | `24.87` | `6.24` |
| `57` | `quiet_primary_access_ratio` | `QUIET_ACCESS_RATIO` | `auto` | `0.00%` | `100.00%` | `0.00` | `2.02` | **`5.58`** | `9.80` | `34.04` | `5.82` |
| `58` | `quiet_tram_access_ratio` | `QUIET_ACCESS_RATIO` | `pedestrian` | `0.00%` | `100.00%` | `0.00` | `0.37` | **`1.07`** | `5.00` | `16.25` | `2.36` |
| `59` | `disp_ratio_hospital_auto` | `DISPERSION_RATIO_TT2_TT1` | `auto` | `0.00%` | `100.00%` | `1.00` | `1.00` | **`1.13`** | `2.19` | `17.13` | `1.48` |
| `60` | `disp_ratio_sncb_auto` | `DISPERSION_RATIO_TT2_TT1` | `auto` | `0.00%` | `100.00%` | `1.00` | `1.00` | **`1.26`** | `2.68` | `20.97` | `1.66` |
| `61` | `disp_ratio_supermarket_walk` | `DISPERSION_RATIO_TT2_TT1` | `pedestrian` | `0.00%` | `100.00%` | `1.00` | `1.00` | **`1.20`** | `2.52` | `53.33` | `1.65` |
| `62` | `disp_ratio_edu_primary_walk` | `DISPERSION_RATIO_TT2_TT1` | `pedestrian` | `0.00%` | `100.00%` | `1.00` | `1.00` | **`1.11`** | `2.23` | `55.10` | `1.51` |
| `63` | `modal_tc_vs_auto_n3_urban_core` | `MODAL_RATIO_A_OVER_B` | `transit` | `0.00%` | `100.00%` | `0.10` | `2.10` | **`3.64`** | `6.09` | `13.20` | `3.90` |
| `64` | `modal_bike_vs_auto_n3_urban_core` | `MODAL_RATIO_A_OVER_B` | `bicycle` | `0.00%` | `100.00%` | `0.10` | `1.29` | **`2.02`** | `2.79` | `6.92` | `2.02` |
| `65` | `modal_tc_vs_auto_sncb_rail` | `MODAL_RATIO_A_OVER_B` | `transit` | `0.00%` | `100.00%` | `0.10` | `2.55` | **`3.97`** | `6.02` | `30.20` | `4.16` |
| `66` | `modal_tc_vs_auto_hospital` | `MODAL_RATIO_A_OVER_B` | `transit` | `0.00%` | `100.00%` | `0.10` | `2.38` | **`3.73`** | `5.68` | `18.39` | `3.92` |
| `67` | `tc_vs_car_ratio` | `MODAL_COMPETITIVENESS` | `transit` | `0.00%` | `100.00%` | `1.64` | `2.22` | **`3.43`** | `5.31` | `12.97` | `3.65` |
| `68` | `barrier_ratio_park_walk` | `BARRIER_ENCLAVE_RATIO` | `pedestrian` | `0.00%` | `100.00%` | `1.00` | `1.06` | **`1.31`** | `1.78` | `31.16` | `1.40` |
| `69` | `barrier_ratio_campus_walk` | `BARRIER_ENCLAVE_RATIO` | `pedestrian` | `0.00%` | `100.00%` | `1.00` | `1.08` | **`1.37`** | `2.36` | `36.27` | `1.60` |
| `70` | `barrier_ratio_n1_retail_walk` | `POLE_BARRIER_RATIO` | `pedestrian` | `0.00%` | `100.00%` | `1.00` | `1.00` | **`1.00`** | `1.35` | `20.35` | `1.13` |
| `71` | `barrier_ratio_n2_quarter_walk` | `POLE_BARRIER_RATIO` | `pedestrian` | `0.00%` | `100.00%` | `1.00` | `1.00` | **`1.25`** | `1.56` | `35.60` | `1.30` |
| `72` | `circuity_walk` | `MEDIAN_CIRCUITY_RATIO` | `pedestrian` | `0.00%` | `99.57%` | `1.00` | `1.22` | **`1.38`** | `1.71` | `4.00` | `1.45` |
| `73` | `gravity_food_walk` | `HANSEN_EXP_GRAVITY` | `pedestrian` | `0.00%` | `100.00%` | `0.00` | `0.00` | **`0.65`** | `7.42` | `68.09` | `2.31` |
| `74` | `gravity_scale_ratio_n1_n2` | `PYRAMID_GRAVITY_SCALE_RATIO` | `NONE` | `0.00%` | `100.00%` | `0.00` | `0.00` | **`0.01`** | `0.19` | `4.80` | `0.08` |
| `75` | `gravity_scale_ratio_n2_n3` | `PYRAMID_GRAVITY_SCALE_RATIO` | `NONE` | `0.00%` | `100.00%` | `0.00` | `0.03` | **`0.09`** | `0.19` | `0.83` | `0.10` |
