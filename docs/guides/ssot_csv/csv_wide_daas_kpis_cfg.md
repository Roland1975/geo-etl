# docs/guides/ssot_csv/csv_wide_daas_kpis_cfg.md

# Anatomie Exhaustive de `config/csv/wide_daas_kpis_cfg.csv` (`75` KPIs DaaS, `16` Colonnes)

Ce guide documente l'intégralité du référentiel paramétrique **`config/csv/wide_daas_kpis_cfg.csv`**, qui gouverne en `ISO 38` (`compute_tt_matrix_res12`) le pivot relationnel SQL *Zero-HTTP* des **`75` indicateurs de centralité DaaS** (`Data-as-a-Service`), la fusion multimodale locale/macro (`res12_tt_edges.parquet` + `macro_edges_res9_cache` + synthèse `transit_fallback`), les **`13` règles de calcul (`calc_rule_enum`)**, les **`4` familles de ratios analytiques** (avec leurs replis paramétriques `fallback_num_s` / `fallback_den_s`) et les sondes diagnostiques d'intégrité topologique (`[REG-VAL-05]`, `[REG-VAL-08]`, `[GLOBAL-ARC-36]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Identité & Règles Métier de `wide_daas_kpis_cfg.csv`

### 1.1. Fiche d'Identité SSOT
- **Chemin SSOT** : `config/csv/wide_daas_kpis_cfg.csv`.
- **Dimensions physiques** : `122` lignes physiques = `1` ligne d'en-tête (`# config/csv/wide_daas_kpis_cfg.csv`) + `45` lignes de dictionnaire documentaire `# [BUSINESS RULES & CALCULATION FORMULAS (calc_rule_enum)]` + `1` ligne d'en-tête CSV + **`75` lignes de données** $\times$ **`16` colonnes** (`col[0]` à `col[15]`, sans `cardinality` supprimée, avec ajout de `col[12] = fallback_num_s` et `col[13] = fallback_den_s`).
- **Clé primaire (`col[0]`)** : `kpi_col_name` (`75` identifiants uniques en bijection stricte `1:1` et dans le même ordre physique que les `75` colonnes du contrat `config/contracts/contract_compute_tt_matrix_res12.yaml` pour `res12_tt_matrix.parquet`).
- **Clé `.ini` associée** : `compute_tt_matrix_res12.wide_daas_kpis_cfg_csv` dans `config/ini/iso_compute_tt_matrix_res12.ini`, accompagnée des `11` paramètres cinématiques et de sondes de `ISO 38` (tandis que `circuity_walk.{param_1=25.0, param_2=600.0, floor_or_cap_val=4.0}`, `gravity_food_walk.param_1=0.0025`, `barrier_ratio_*.floor_or_cap_val=15.0` et les replis `fallback_num_s`/`fallback_den_s` sont souverains dans `wide_daas_kpis_cfg.csv`) :
  - Vitesses d'offset local : `offset_walk_speed_mps = 1.33`, `offset_bike_speed_mps = 4.50`, `offset_auto_speed_mps = 9.70` ;
  - Seuil réseau et repli de sinuosité piétonne : `circuity_min_net_dist_m = 15`, `default_circuity_walk = 1.25` ;
  - Horizon d'arêtes : `max_edge_tt_sec = 1800` ;
  - Synthèse de repli TC : `transit_wait_penalty_sec = 180`, `transit_tram_rail_speed_mps = 6.5`, `transit_bus_speed_mps = 4.8` ;
  - Sondes d'enclavement topologique : `barrier_enclave_perim_max_m = 30.0`, `barrier_enclave_tt_min_s = 300`.
- **Étape DAG consommatrice** : `ISO 38` (`compute_tt_matrix_res12`), orchestrée par `ComputeTtMatrixRes12Executor` (`executors/exec_compute_tt_matrix_res12.py`), `ComputeTtMatrixRes12Processor` (`core/logic_compute_tt_matrix_res12.py`), les mixins `TtMatrixTargetsPrepMixin` (`core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py`) et `TtMatrixValhallaClientMixin` (`core/mixins/compute_tt_matrix_res12/mixin_tt_valhalla_client.py`), et les `4` micro-SQL :
  1. `core/sql/compute_tt_matrix_res12/01_targets_and_parents.sql` : préparation des ancres `tmp_tt_origins_r11`, de l'épine dorsale `tmp_tt_road_magnets` et de la table unifiée `tmp_tt_entity_targets` (jointe sur `OVERTURE 60` + `ISO 31`) ;
  2. `core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql` : fusion locale/macro `tmp_tt_all_edges` (`ISO 37` + `INFRA 50`), déduplication par entité physique et synthèse TC `tmp_tt_entity_ranked`, sinuosité et gravité de Hansen `tmp_tt_gravity_circuity` ;
  3. `core/sql/compute_tt_matrix_res12/03_tt_matrix_pivot.sql` : pivot auxiliaire `tmp_tt_pivot_aux` et matérialisation des `75` colonnes de `res12_tt_matrix` triées par `ORDER BY m.h3_res12 ASC` (`[GLOBAL-ARC-50]`) ;
  4. `core/sql/compute_tt_matrix_res12/04_block_batches.sql` : sondes SQL `tmp_tt_order_violations` (`PROBE_TT_ORDER_VIOLATION`) et `tmp_tt_barrier_enclave_top5` (`PROBE_BARRIER_ENCLAVE_TOP5`).
- **Contrats YAML & Livrables cibles** :
  - GeoParquet principal : `res12_tt_matrix.parquet` (`config/contracts/contract_compute_tt_matrix_res12.yaml`, `75` colonnes au grain `1:1` des aimants routiers `h3_res12`) ;
  - Artefacts d'audit Parquet-First : `reports/audit_tt_matrix_kpis.parquet` (`71` lignes numériques auditées $\times$ `13` colonnes de quantiles `min_val`, `p10_val`, `median_val`, `p90_val`, `max_val`, `mean_val`, `null_pct`, `uncapped_pct`) et `reports/01_report_centrality_kpis_and_barrier_anomalies.txt`.

### 1.2. Partition Exacte des `75` KPIs sur les 5 Strates `_VALID_ROUTING_STRATA` (`50 + 4 + 7 + 5 + 9 = 75` `[REG-VAL-08]`)
Le dictionnaire `_STRATUM_TO_LEVEL_ID` (`core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py`) projette chaque `routing_stratum` (`col[5]`) sur l'Axe $A_1$ (`level_id`) selon une partition exacte des `75` colonnes :

| `routing_stratum` (`col[5]`) | `level_id` (`_STRATUM_TO_LEVEL_ID`) | Nb KPIs | Décomposition Exacte par `calc_rule_enum` (`col[3]`) |
| :--- | :--- | :---: | :--- |
| `STRATUM_0_DISCRETE_POLE` | `LEVEL_0_DISCRETE` | **`50`** | `34` `KTH_NEAREST_TT_S` + `2` `DELTA_TT_K_MINUS_1_S` + `3` `QUIET_ACCESS_RATIO` + `4` `DISPERSION_RATIO_TT2_TT1` + `2` `MODAL_RATIO_A_OVER_B` + `1` `MODAL_COMPETITIVENESS` + `2` `BARRIER_ENCLAVE_RATIO` + `1` `MEDIAN_CIRCUITY_RATIO` + `1` `HANSEN_EXP_GRAVITY` |
| `STRATUM_1_PROXIMITY_R11` | `LEVEL_1_RES11_NMS` | **`4`** | `2` `KTH_NEAREST_TT_S` (`tt1_n1_retail_daily_walk_s`, `tt1_n1_transit_hub_walk_s`) + `1` `POLE_BARRIER_RATIO` (`barrier_ratio_n1_retail_walk`) + `1` `PYRAMID_GRAVITY_SCALE_RATIO` (`gravity_scale_ratio_n1_n2`) |
| `STRATUM_2_QUARTER_R10` | `LEVEL_2_RES10_NMS` | **`7`** | `5` `KTH_NEAREST_TT_S` (`tt1_n2_quarter_comm_walk/bike/auto_s`, `tt1_n2_health_local_walk_s`, `tt1_n2_leisure_green_walk_s`) + `1` `POLE_BARRIER_RATIO` (`barrier_ratio_n2_quarter_walk`) + `1` `PYRAMID_GRAVITY_SCALE_RATIO` (`gravity_scale_ratio_n2_n3`) |
| `STRATUM_3_CATCHMENT_R9` | `LEVEL_3_RES9_NMS` | **`5`** | `3` `KTH_NEAREST_TT_S` (`tt1_n3_urban_core_auto/bike/transit_s`) + `2` `MODAL_RATIO_A_OVER_B` (`modal_tc_vs_auto_n3_urban_core`, `modal_bike_vs_auto_n3_urban_core`) |
| `STRATUM_0_NON_ROUTED` | `LEVEL_0_NON_ROUTED` | **`9`** | `5` `SPINE_IDENTITY` (`h3_res12`, `h3_res9`, `street_fr`, `road_class`, `dist_to_parent_anchor_m`) + `4` `STAGE20_NUISANCE_DIST` (`dist_motorway_track_m`, `dist_primary_track_m`, `dist_rail_track_m`, `dist_tram_track_m`) |
| **TOTAL SSOT** | **`5` Niveaux** | **`75`** | **`13` Règles de Calcul (`46` `SMALLINT` + `25` `DOUBLE` + `2` `BIGINT` + `2` `VARCHAR`)** |

### 1.3. Anatomie Mathématique et SQL des `13` Valeurs de `calc_rule_enum` et des `4` Familles de Ratios
1. **`SPINE_IDENTITY` (`5` colonnes)** :
   - Épine dorsale spatiale et routière de chaque aimant habitable `h3_res12` (`BIGINT`), son parent `h3_res9` (`BIGINT`), l'odonyme `street_fr` (`VARCHAR`), la classe `road_class` (`VARCHAR`), et le décalage euclidien en mètres `dist_to_parent_anchor_m = ROUND(COALESCE(om.d_orig_offset_m, 0.0), 1)` vers l'ancre routière `origin_res11` (`01_targets_and_parents.sql`).
2. **`KTH_NEAREST_TT_S` (`44` colonnes, `SMALLINT`)** :
   - Temps de parcours $tt_K$ en secondes (`param_1` $= K \in \{1, 2\}$) vers la $K^{\text{e}}$ entité physique distincte (`entity_idx = DENSE_RANK() OVER (ORDER BY entity_id ASC)` dans `01_targets_and_parents.sql`) du groupe `target_group_or_slug` selon le mode `routing_mode` (`pedestrian`, `bicycle`, `transit`, `auto`).
   - **Fusion locale/macro sans appel HTTP (`02_tt_matrix_and_edges.sql`)** : combine les arêtes rétro-propagées `res12_tt_edges.parquet` (`ISO 37`, $\le 1800\text{ s}$) et les arêtes régionales `macro_edges_res9_cache` (`INFRA 50`) pénalisées par le temps d'approche local $\text{ROUND}(d_{\text{parent\_anchor\_m}} / v_{\text{mode}})$ où $v_{\text{walk}} = 1.33\text{ m/s}$, $v_{\text{bike}} = 4.50\text{ m/s}$, $v_{\text{auto}} = 9.70\text{ m/s}$.
   - **Synthèse multimodale `transit_fallback` (`02_tt_matrix_and_edges.sql`)** : pour toutes les cibles routées en `transit` (hors `NONE` et `central_hub`), garantit l'absence de trou de couverture GTFS en synthétisant un temps TC borné par la marche directe :
     $$tt_{\text{transit\_fb}}(o, e) = \min\!\Big(tt_{\text{walk}}(o, e),\; tt_{\text{walk\_tram\_metro}}(o) + 180 + \text{ROUND}(d_{\text{net}}(o, e) / 6.5),\; tt_{\text{walk\_bus}}(o) + 180 + \text{ROUND}(d_{\text{net}}(o, e) / 4.8)\Big)$$
3. **`DELTA_TT_K_MINUS_1_S` (`2` colonnes, `SMALLINT` : `delta_tt3_tt1_park_walk_s`, `delta_tt3_tt1_pharmacy_walk_s`)** :
   - Écart de redondance $\max(0, tt_3 - tt_1)$ (`param_1 = 3, param_2 = 1`, avec repli sur $tt_2 - tt_1$ si $tt_3$ est hors horizon dans `03_tt_matrix_pivot.sql`) mesurant la perte de temps en secondes en cas de fermeture ou d'indisponibilité de l'équipement le plus proche.
4. **`STAGE20_NUISANCE_DIST` (`4` colonnes, `DOUBLE` : `dist_motorway_track_m`, `dist_primary_track_m`, `dist_rail_track_m`, `dist_tram_track_m`)** :
   - Distance euclidienne en mètres au tracé linéaire (`1D_TRACE`) de nuisance le plus proche dans le halo `h3_res8` ($k=3$), jointe `1:1` depuis `ov_magnet_nuisances_res12.parquet` (`OVERTURE 50`) et `gtfs_magnet_nuisances_res12.parquet` (`ISO 15`) avec plafonds de repli `floor_or_cap_val` alignés sur `local_nuisances_cfg.csv` : **`2500.0` m** (`motorway`), **`1500.0` m** (`primary`), **`2000.0` m** (`rail`), **`1500.0` m** (`tram`).
5. **`QUIET_ACCESS_RATIO` (`3` colonnes, `DOUBLE` : `quiet_motorway_access_ratio`, `quiet_primary_access_ratio`, `quiet_tram_access_ratio`)** :
   - Ratio $[\text{m/s}]$ croisant l'éloignement physique à la nuisance sonore (`nuisance_or_perim_col`) au numérateur et la rapidité d'accès routier ou piéton au point d'entrée (`highway_motorway_onramp`, `highway_primary_road`, `stop_tram_any`) au dénominateur (`03_tt_matrix_pivot.sql`), avec repli dénominateur paramétrique `fallback_den_s` (`300.0` s pour `motorway` et `tram`, `120.0` s pour `primary`) :
     $$\text{quiet\_access\_ratio} = \text{ROUND}\!\left(\frac{d_{\text{nuisance\_track\_m}}}{\max(\texttt{floor\_or\_cap\_val},\; \text{COALESCE}(tt_1,\; \texttt{fallback\_den\_s}))},\; 2\right)$$
6. **Famille de Ratios 1 — `DISPERSION_RATIO_TT2_TT1` (`4` colonnes, `DOUBLE` : `disp_ratio_hospital_auto`, `disp_ratio_sncb_auto`, `disp_ratio_supermarket_walk`, `disp_ratio_edu_primary_walk`)** :
   - Avec `param_1 = 2`, `param_2 = 1`, `floor_or_cap_val = 30.0` s et replis `fallback_num_s = 300.0` s / `fallback_den_s = 300.0` s (`03_tt_matrix_pivot.sql`) :
     $$\text{disp\_ratio} = \text{ROUND}\!\left(\max\!\left(1.0,\; \frac{\text{COALESCE}(tt_2,\; tt_1,\; \texttt{fallback\_num\_s})}{\max(30.0,\; \text{COALESCE}(tt_1,\; \texttt{fallback\_den\_s}))}\right),\; 2\right) \ge 1.0$$
   - Quantifie le monopole spatial local : une valeur proche de $1.00$ indique deux alternatives équivalentes, tandis qu'une valeur $\gg 2.00$ signale une dépendance critique à un équipement unique.
7. **Famille de Ratios 2 — Compétitivité Intermodale `MODAL_RATIO_A_OVER_B` (`4` colonnes) & `MODAL_COMPETITIVENESS` (`1` colonne)** :
   - **`MODAL_RATIO_A_OVER_B`** (`modal_tc_vs_auto_n3_urban_core`, `modal_bike_vs_auto_n3_urban_core`, `modal_tc_vs_auto_sncb_rail`, `modal_tc_vs_auto_hospital`, avec `param_1 = 1, param_2 = 1, floor_or_cap_val = 60.0` s, `fallback_num_s = 1800.0` s, `fallback_den_s = 600.0` s dans `03_tt_matrix_pivot.sql`) :
     $$\text{modal\_ratio} = \text{ROUND}\!\left(\max\!\left(0.1,\; \frac{\text{COALESCE}(tt_{\text{mode\_A}},\; \texttt{fallback\_num\_s})}{\max(60.0,\; \text{COALESCE}(tt_{\text{auto}},\; \texttt{fallback\_den\_s}))}\right),\; 2\right)$$
     où un ratio $< 1.00$ prouve que le transport en commun ou le vélo bat la voiture vers le cœur d'agglomération, la gare ferroviaire ou l'hôpital.
   - **`MODAL_COMPETITIVENESS`** (`tc_vs_car_ratio`, `target_group_or_slug = central_hub`, `floor_or_cap_val = 1.0`, `max_tt_filter_s = 3600`) : ratio multimodal régional `ROUND(COALESCE(pr.tc_vs_car_ratio, 1.0), 2)` issu des sondes `/route` de `INFRA 55` (`transit_probes_res9_cache`) jointes sur `m.h3_res9 = pr.parent_res9`.
8. **Famille de Ratios 3 — Détour d'Enclavement Topologique `BARRIER_ENCLAVE_RATIO` (`2` colonnes) & `POLE_BARRIER_RATIO` (`2` colonnes)** (`floor_or_cap_val = 15.0` m `= barrier_floor_m`) :
   - **`BARRIER_ENCLAVE_RATIO`** (`barrier_ratio_park_walk` sur `dist_park_perim_m`, `barrier_ratio_campus_walk` sur `dist_campus_perim_m`) : compare la distance réseau piétonne `d1_*_walk_m` vers l'entrée routable du polygone (`OVERTURE 60` + `INFRA 50` + `ISO 37`) à la distance euclidienne à sa clôture extérieure (`dist_*_perim_m` issue de `OVERTURE 50`) :
     $$\text{barrier\_ratio\_park\_walk} = \text{ROUND}\!\left(\max\!\left(1.0,\; \frac{\text{COALESCE}(d_{1,\text{park\_walk\_m}},\; d_{\text{park\_perim\_m}})}{\max(15.0,\; d_{\text{park\_perim\_m}},\; d_{\text{euclid\_park\_m}})}\right),\; 2\right)$$
   - **`POLE_BARRIER_RATIO`** (`barrier_ratio_n1_retail_walk`, `barrier_ratio_n2_quarter_walk` sur `nuisance_or_perim_col = euclid_dist_m`) : compare la distance réseau piétonne vers le pôle NMS élu à sa distance à vol d'oiseau avec plancher `15.0` m, détectant les coupures urbaines (voies ferrées, canaux, autoroutes urbaines).
9. **Famille de Ratios 4 — Hiérarchie Gravitaire Multi-Échelle `PYRAMID_GRAVITY_SCALE_RATIO` (`2` colonnes, `DOUBLE` : `gravity_scale_ratio_n1_n2` et `gravity_scale_ratio_n2_n3`)** :
   - Compare les scores de masse locomotive `Ring-3` entre niveaux adjacents de la pyramide NMS (`param_1 = 1, param_2 = 2` pour `n1/n2` et `param_1 = 2, param_2 = 3` pour `n2/n3`, avec `floor_or_cap_val = 1.0`), joints `1:1` depuis `magnet_pyramid_scores_res12.parquet` (`ISO 25`).
10. **Indicateurs Topologiques et Gravitaires Locaux `MEDIAN_CIRCUITY_RATIO` (`1` colonne) & `HANSEN_EXP_GRAVITY` (`1` colonne)** :
    - **`circuity_walk`** (`MEDIAN_CIRCUITY_RATIO`, `target_group_or_slug = ALL_LOCAL`, `param_1 = 25.0`, `param_2 = 600.0`, `floor_or_cap_val = 4.0`, `max_tt_filter_s = 900`) :
      $$\text{circuity\_walk}(o) = \text{ROUND}\!\left(\operatorname*{MEDIAN}_{t \in \text{walk\_pairs}(o),\; d_{\text{net}} > 15,\; d_{\text{euclid}} \in [25, 600]}\!\left(\min\!\left(4.0,\; \max\!\left(1.0,\; \frac{d_{\text{net}}(o, t)}{d_{\text{euclid}}(o, t)}\right)\right)\right),\; 3\right)$$
      avec repli sur `default_circuity_walk = 1.25` en l'absence de paire locale.
    - **`gravity_food_walk`** (`HANSEN_EXP_GRAVITY`, `target_group_or_slug = food_walk`, `param_1 = 0.0025`, `max_tt_filter_s = 900`) :
      $$\text{gravity\_food\_walk}(o) = \text{ROUND}\!\left(\sum_{e \in \text{food\_entities}(o),\; tt_e \le 900} \text{entity\_weight}(e) \cdot \exp(-0.0025 \cdot tt_e),\; 3\right)$$
      où `is_food_slug` (`01_targets_and_parents.sql`) sélectionne toutes les entités distinctes de `quota_group_slug IN ('supermarket_anchor', 'nms_n1_retail_daily')`.

### 1.4. Sémantique Duale de `floor_or_cap_val` (`col[10]`) & Replis Paramétriques `fallback_num_s`/`fallback_den_s` (`col[12..13]`)
La colonne `floor_or_cap_val` (`col[10]`, `9` valeurs distinctes) porte une sémantique duale gouvernée par `calc_rule_enum` (`col[3]`) :
1. **Rôle de Plafond (`cap`)** sur les `5` colonnes `STAGE20_NUISANCE_DIST` (**`2500.0` m**, **`2000.0` m**, **`1500.0` m** $\times 2$) et `MEDIAN_CIRCUITY_RATIO` (**`4.0`**) : borne supérieurement la valeur physique et pilote le taux de couverture non saturé `uncapped_pct` dans `TtMatrixTargetsPrepMixin.generate_tt_matrix_kpis_audit_report()` (`core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py`) :
   - Si `rule_enum in ("KTH_NEAREST_TT_S", "DELTA_TT_K_MINUS_1_S")` et `max_tt > 0` : `uncap_cond = "{col_name} IS NOT NULL AND CAST({col_name} AS DOUBLE) < {max_tt}"` ;
   - Si `rule_enum in ("STAGE20_NUISANCE_DIST", "MEDIAN_CIRCUITY_RATIO")` et `f_cap > 0` : `uncap_cond = "{col_name} IS NOT NULL AND CAST({col_name} AS DOUBLE) < {f_cap}"` ;
   - Sinon : `uncap_cond = "{col_name} IS NOT NULL"`.
2. **Rôle de Plancher de Dénominateur (`floor`)** sur les `18` ratios (`0.0` sur les `52` KPIs de temps ou d'épine dorsale où aucun plancher n'est requis) :
   - `15.0` (`6` colonnes) : distance minimale `barrier_floor_m = 15.0` m pour les `4` ratios d'enclavement (`barrier_ratio_*`) et temps minimal `15.0` s pour `quiet_primary_access_ratio` et `quiet_tram_access_ratio` ;
   - `30.0` (`5` colonnes) : temps minimal de $30\text{ s}$ au dénominateur de `quiet_motorway_access_ratio` et des `4` ratios de dispersion `disp_ratio_*` ;
   - `60.0` (`4` colonnes) : temps automobile minimal de $60\text{ s}$ au dénominateur des `4` ratios intermodaux `modal_*_vs_auto_*` ;
   - `1.0` (`3` colonnes) : score gravitaire plancher $1.0$ au dénominateur de `gravity_scale_ratio_n1_n2` et `gravity_scale_ratio_n2_n3`, et valeur neutre de repli $1.0$ pour `tc_vs_car_ratio`.
3. **Replis déclaratifs `fallback_num_s` (`col[12]`) et `fallback_den_s` (`col[13]`)** : éliminent toute constante magique codée en dur dans `03_tt_matrix_pivot.sql` pour les `11` ratios sujets à absence de cible hors horizon (`3` `QUIET_ACCESS_RATIO` avec `fallback_den_s` $\in \{120.0, 300.0\}$, `4` `DISPERSION_RATIO_TT2_TT1` avec `300.0 / 300.0`, et `4` `MODAL_RATIO_A_OVER_B` avec `1800.0 / 600.0`).

### 1.5. Sondes d'Audit SQL (`04_block_batches.sql`) & Garde-Fous *Fail-Fast*
1. **Sonde `PROBE_TT_ORDER_VIOLATION` (`tmp_tt_order_violations` dans `04_block_batches.sql`)** :
   - Vérifie sur 100 % des aimants de `res12_tt_matrix` les `16` invariants mathématiques d'ordre et de bornage :
     - Monotonie stricte des rangs K-NN ($tt_1 \le tt_2$) sur les `6` paires (`park_walk`, `supermarket_walk`, `pharmacy_walk`, `edu_primary_walk`, `sncb_rail_auto`, `hospital_auto`) ;
     - Positivité des écarts ($\Delta(tt_3 - tt_1) \ge 0$) sur `delta_tt3_tt1_park_walk_s` et `delta_tt3_tt1_pharmacy_walk_s` ;
     - Bornage inférieur ($\ge 1.0$) des `4` `disp_ratio_*` et des `4` `barrier_ratio_*`.
   - En cas de `order_violation_cnt > 0`, le rapport ASCII `01_report_centrality_kpis_and_barrier_anomalies.txt` émet un statut `[WARN]`.
2. **Sonde `PROBE_BARRIER_ENCLAVE_TOP5` (`tmp_tt_barrier_enclave_top5` dans `04_block_batches.sql`)** :
   - Extrait le Top-5 des aimants subissant un effet « mur de clôture », en priorisant les cellules situées à $\le 30{,}0\text{ m}$ (`barrier_enclave_perim_max_m`) de la bordure physique d'un parc (`dist_park_perim_m <= 30.0`) mais nécessitant $\ge 300\text{ s}$ (`barrier_enclave_tt_min_s = 5` min à pied) pour atteindre son entrée routable (`tt1_park_walk_s >= 300`), triées par `barrier_ratio_park_walk DESC, tt1_park_walk_s DESC, h3_res12 ASC`.
3. **Invariant *Fail-Fast* inter-CSV (`RelationIntrospectionMixin._validate_routing_stratum_csv()` dans `core/mixins/base_processor/mixin_relation_introspection.py`)** :
   - Lors du chargement dans DuckDB (`load_cfg_csv_to_temp_table`), chaque ligne de `wide_daas_kpis_cfg.csv` est validée contre `_VALID_ROUTING_STRATA` et vérifie la bijection stricte :
     ```python
     if (tgt == "NONE" and stratum != "STRATUM_0_NON_ROUTED") or (
         tgt != "NONE" and stratum == "STRATUM_0_NON_ROUTED"
     ):
         raise ValueError(f"[REG-VAL-08] [GLOBAL-ARC-25] wide_daas_kpis_cfg.csv[{pk}] target/stratum mismatch.")
     ```

---

## 2. Dictionnaire Exhaustif des 16 Colonnes & Énumérations de `wide_daas_kpis_cfg.csv`

### 2.1. Table Complète des 16 Colonnes (`col[0]` à `col[15]`) et Occurrences Exactes sur les `75` Lignes

| `col` | Nom de Colonne | Type Logique | Nb Valeurs Distinctes | Intégralité des Valeurs Distinctes & Occurrences Exactes (sur les `75` lignes) | Signification Métier & Consommation SQL / Python |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `kpi_col_name` | `VARCHAR` *(PK)* | `75` | `75` noms de colonnes uniques (de `h3_res12` à `gravity_scale_ratio_n2_n3`, listés intégralement en Section 2.2). | Clé primaire SSOT alignée `1:1` avec `config/contracts/contract_compute_tt_matrix_res12.yaml`. |
| `col[1]` | `output_dtype` | `VARCHAR` | `4` | `SMALLINT` (`46`), `DOUBLE` (`25`), `BIGINT` (`2` : `h3_res12`, `h3_res9`), `VARCHAR` (`2` : `street_fr`, `road_class`). | Type DuckDB/GeoParquet vérifié avant export par `ParquetContractValidator` (`[GLOBAL-ARC-36]`, `[GLOBAL-ARC-37]`). |
| `col[2]` | `enabled` | `BOOLEAN` | `1` | `true` (`75`). | Active le calcul du KPI et son inclusion dans le rapport d'audit Parquet-First (`mixin_tt_targets_prep.py`). |
| `col[3]` | `calc_rule_enum` | `VARCHAR` | `13` | `KTH_NEAREST_TT_S` (`44`), `SPINE_IDENTITY` (`5`), `STAGE20_NUISANCE_DIST` (`4`), `DISPERSION_RATIO_TT2_TT1` (`4`), `MODAL_RATIO_A_OVER_B` (`4`), `QUIET_ACCESS_RATIO` (`3`), `DELTA_TT_K_MINUS_1_S` (`2`), `BARRIER_ENCLAVE_RATIO` (`2`), `POLE_BARRIER_RATIO` (`2`), `PYRAMID_GRAVITY_SCALE_RATIO` (`2`), `MODAL_COMPETITIVENESS` (`1`), `MEDIAN_CIRCUITY_RATIO` (`1`), `HANSEN_EXP_GRAVITY` (`1`). | Règle mathématique de projection et de routage d'audit (`uncapped_pct` dans `mixin_tt_targets_prep.py`). |
| `col[4]` | `target_group_or_slug` | `VARCHAR` | `31` | `NONE` (`9`), `sncb_rail` (`7`), `major_park` (`5`), `hospital` (`5`), `nms_n2_quarter_commercial` (`5`), `nms_n3_urban_core_hub` (`5`), `supermarket_anchor` (`4`), `pharmacy` (`3`), `edu_kindergarten_primary` (`3`), `nms_n1_retail_daily` (`3`), `stop_tram_any` (`2`), `ev_charging` (`2`), `town_hall` (`2`), `highway_motorway_onramp` (`2`), `highway_primary_road` (`2`), `edu_creche_preschool` (`1`), `edu_secondary_school` (`1`), `edu_general_school` (`1`), `edu_higher_university` (`1`), `stop_bus_any` (`1`), `stop_metro` (`1`), `park_and_ride` (`1`), `gas_station` (`1`), `highway_secondary_road` (`1`), `nms_n1_transit_hub_surface` (`1`), `nms_n2_health_care_local` (`1`), `nms_n2_leisure_green_culture` (`1`), `central_hub` (`1`), `campus` (`1`), `ALL_LOCAL` (`1`), `food_walk` (`1`). | Groupe cible (`cat_key` dans `01_targets_and_parents.sql`), pôle pyramidal NMS (`pole_stratum_slug`) ou méta-cible (`central_hub`, `campus`, `ALL_LOCAL`, `food_walk`). Vaut `NONE` si et seulement si `routing_stratum == STRATUM_0_NON_ROUTED`. |
| `col[5]` | `routing_stratum` | `VARCHAR` | `5` | `STRATUM_0_DISCRETE_POLE` (`50`), `STRATUM_0_NON_ROUTED` (`9`), `STRATUM_2_QUARTER_R10` (`7`), `STRATUM_3_CATCHMENT_R9` (`5`), `STRATUM_1_PROXIMITY_R11` (`4`). | Pont de stratification inter-CSV (`[REG-VAL-08]`) mappé sur `level_id` par `_STRATUM_TO_LEVEL_ID`. |
| `col[6]` | `routing_mode` | `VARCHAR` | `5` | `pedestrian` (`31`), `auto` (`18`), `NONE` (`11`), `transit` (`11`), `bicycle` (`4`). | Profil cinématique Valhalla ou `NONE` pour les `9` colonnes `STRATUM_0_NON_ROUTED` et les `2` ratios inter-échelles `PYRAMID_GRAVITY_SCALE_RATIO`. |
| `col[7]` | `nuisance_or_perim_col` | `VARCHAR` | `8` | `NONE` (`64`), `dist_motorway_track_m` (`2`), `dist_primary_track_m` (`2`), `dist_tram_track_m` (`2`), `euclid_dist_m` (`2`), `dist_rail_track_m` (`1`), `dist_park_perim_m` (`1`), `dist_campus_perim_m` (`1`). | Colonne de distance euclidienne issue de `OVERTURE 50` / `ISO 15` (`dist_*_m`) ou distance à vol d'oiseau au pôle (`euclid_dist_m`) croisée par `STAGE20_NUISANCE_DIST`, `QUIET_ACCESS_RATIO`, `BARRIER_ENCLAVE_RATIO` et `POLE_BARRIER_RATIO`. |
| `col[8]` | `param_1` | `DOUBLE` / `INT` | `6` | `1` (`51`), `2` (`11`), `0` (`9`), `3` (`2`), `25.0` (`1` : `circuity_walk`), `0.0025` (`1` : `gravity_food_walk`). | Rang K-NN $K \in \{1, 2, 3\}$ (ou numérateur de ratio / niveau pyramidal `1` ou `2`), rayon euclidien minimal $25{,}0\text{ m}$ de sinuosité, ou coefficient de décroissance $\beta = 0.0025\text{ s}^{-1}$ de Hansen. |
| `col[9]` | `param_2` | `DOUBLE` / `INT` | `5` | `0` (`62`), `1` (`10`), `600.0` (`1` : `circuity_walk`), `2` (`1` : `gravity_scale_ratio_n1_n2`), `3` (`1` : `gravity_scale_ratio_n2_n3`). | Rang K-NN de référence $K_{\text{ref}} = 1$ (pour `DELTA_TT_K_MINUS_1_S`, `DISPERSION_RATIO_TT2_TT1`, `MODAL_RATIO_A_OVER_B`), rayon euclidien maximal $600{,}0\text{ m}$ de sinuosité, ou niveau pyramidal dénominateur (`2` ou `3`). |
| `col[10]` | `floor_or_cap_val` | `DOUBLE` | `9` | `0.0` (`52`), `15.0` (`6`), `30.0` (`5`), `60.0` (`4`), `1.0` (`3`), `1500.0` (`2` : `dist_primary_track_m`, `dist_tram_track_m`), `2500.0` (`1` : `dist_motorway_track_m`), `2000.0` (`1` : `dist_rail_track_m`), `4.0` (`1` : `circuity_walk`). | Plancher de dénominateur (`15.0`, `30.0`, `60.0`, `1.0`) pour les ratios, ou plafond de valeur (`2500.0`, `2000.0`, `1500.0`, `4.0`) pour les distances de nuisances et la sinuosité. |
| `col[11]` | `max_tt_filter_s` | `INTEGER` | `4` | `1800` (`54`), `0` (`18`), `900` (`2` : `circuity_walk`, `gravity_food_walk`), `3600` (`1` : `tc_vs_car_ratio`). | Horizon temporel maximal en secondes ($1800\text{ s} = 30\text{ min}$ standard, $900\text{ s} = 15\text{ min}$ local piéton, $3600\text{ s} = 60\text{ min}$ sonde régionale `/route`, `0` = sans filtre temporel). |
| `col[12]` | `fallback_num_s` | `DOUBLE` | `3` | `0.0` (`67`), `300.0` (`4` : les `4` `disp_ratio_*`), `1800.0` (`4` : les `4` `modal_*_vs_auto_*`). | Valeur de repli en secondes du numérateur pour les ratios de dispersion et de compétitivité intermodale lorsque aucune arête n'est atteignable. |
| `col[13]` | `fallback_den_s` | `DOUBLE` | `4` | `0.0` (`64`), `300.0` (`6` : `quiet_motorway_access_ratio`, `quiet_tram_access_ratio` + `4` `disp_ratio_*`), `600.0` (`4` : les `4` `modal_*_vs_auto_*`), `120.0` (`1` : `quiet_primary_access_ratio`). | Valeur de repli en secondes du dénominateur pour les ratios `QUIET_ACCESS_RATIO`, `DISPERSION_RATIO_TT2_TT1` et `MODAL_RATIO_A_OVER_B`. |
| `col[14]` | `contract_ref` | `VARCHAR` | `1` | `res12_tt_matrix` (`75`). | Contrat YAML de référence dans `config/contracts/contract_compute_tt_matrix_res12.yaml`. |
| `col[15]` | `code_entrypoint` | `VARCHAR` | `1` | `core/logic_compute_tt_matrix_res12.py` (`75`). | Module Python souverain de `ISO 38`. |

### 2.2. Inventaire Complet des `75` KPIs Groupés par Strate et `calc_rule_enum`

| Strate (`routing_stratum`) | Règle (`calc_rule_enum`) | Nb | Liste Exhaustive des Colonnes (`kpi_col_name`) et Paramètres Clés `(mode, p1, p2, floor/cap, fb_num/fb_den, max_tt)` |
| :--- | :--- | :---: | :--- |
| **`STRATUM_0_NON_ROUTED`** (`9` cols) | `SPINE_IDENTITY` | `5` | `h3_res12` (`BIGINT`), `h3_res9` (`BIGINT`), `street_fr` (`VARCHAR`), `road_class` (`VARCHAR`), `dist_to_parent_anchor_m` (`DOUBLE`). |
| **`STRATUM_0_NON_ROUTED`** | `STAGE20_NUISANCE_DIST` | `4` | `dist_motorway_track_m` (`cap=2500.0`), `dist_primary_track_m` (`cap=1500.0`), `dist_rail_track_m` (`cap=2000.0`), `dist_tram_track_m` (`cap=1500.0`). |
| **`STRATUM_0_DISCRETE_POLE`** (`50` cols) | `KTH_NEAREST_TT_S` | `34` | **Parcs (`3`)** : `tt1_park_walk_s`, `tt2_park_walk_s`, `tt1_park_transit_s` (`major_park`). **Supermarchés (`3`)** : `tt1_supermarket_walk_s`, `tt2_supermarket_walk_s`, `tt1_supermarket_auto_s` (`supermarket_anchor`). **Pharmacies (`2`)** : `tt1_pharmacy_walk_s`, `tt2_pharmacy_walk_s` (`pharmacy`). **Éducation (`6`)** : `tt1_edu_creche_walk_s` (`edu_creche_preschool`), `tt1_edu_primary_walk_s`, `tt2_edu_primary_walk_s` (`edu_kindergarten_primary`), `tt1_edu_secondary_transit_s` (`edu_secondary_school`), `tt1_edu_general_walk_s` (`edu_general_school`), `tt1_edu_higher_transit_s` (`edu_higher_university`). **Transports (`8`)** : `tt1_tram_stop_walk_s` (`stop_tram_any`), `tt1_bus_stop_walk_s` (`stop_bus_any`), `tt1_metro_stop_walk_s` (`stop_metro`), `tt1_sncb_rail_walk_s`, `tt1_sncb_rail_bike_s`, `tt1_sncb_rail_transit_s`, `tt1_sncb_rail_auto_s`, `tt2_sncb_rail_auto_s` (`sncb_rail`). **Mobilité & Services (`6`)** : `tt1_park_and_ride_auto_s` (`park_and_ride`), `tt1_ev_charging_walk_s`, `tt1_ev_charging_auto_s` (`ev_charging`), `tt1_gas_station_auto_s` (`gas_station`), `tt1_town_hall_transit_s`, `tt1_town_hall_auto_s` (`town_hall`). **Santé lourde (`3`)** : `tt1_hospital_transit_s`, `tt1_hospital_auto_s`, `tt2_hospital_auto_s` (`hospital`). **Accès routier 1D (`3`)** : `tt1_motorway_onramp_auto_s` (`highway_motorway_onramp`), `tt1_primary_road_auto_s` (`highway_primary_road`), `tt1_secondary_road_auto_s` (`highway_secondary_road`). |
| **`STRATUM_0_DISCRETE_POLE`** | `DELTA_TT_K_MINUS_1_S` | `2` | `delta_tt3_tt1_park_walk_s` (`major_park, pedestrian, p1=3, p2=1`), `delta_tt3_tt1_pharmacy_walk_s` (`pharmacy, pedestrian, p1=3, p2=1`). |
| **`STRATUM_0_DISCRETE_POLE`** | `QUIET_ACCESS_RATIO` | `3` | `quiet_motorway_access_ratio` (`highway_motorway_onramp, auto, dist_motorway_track_m, floor=30.0, fb_den=300.0`), `quiet_primary_access_ratio` (`highway_primary_road, auto, dist_primary_track_m, floor=15.0, fb_den=120.0`), `quiet_tram_access_ratio` (`stop_tram_any, pedestrian, dist_tram_track_m, floor=15.0, fb_den=300.0`). |
| **`STRATUM_0_DISCRETE_POLE`** | `DISPERSION_RATIO_TT2_TT1` | `4` | `disp_ratio_hospital_auto` (`hospital, auto`), `disp_ratio_sncb_auto` (`sncb_rail, auto`), `disp_ratio_supermarket_walk` (`supermarket_anchor, pedestrian`), `disp_ratio_edu_primary_walk` (`edu_kindergarten_primary, pedestrian`) — tous avec `p1=2, p2=1, floor=30.0, fb=300.0/300.0, max_tt=1800`. |
| **`STRATUM_0_DISCRETE_POLE`** | `MODAL_RATIO_A_OVER_B` | `2` | `modal_tc_vs_auto_sncb_rail` (`sncb_rail, transit, floor=60.0, fb=1800.0/600.0`), `modal_tc_vs_auto_hospital` (`hospital, transit, floor=60.0, fb=1800.0/600.0`). |
| **`STRATUM_0_DISCRETE_POLE`** | `MODAL_COMPETITIVENESS` | `1` | `tc_vs_car_ratio` (`central_hub, transit, p1=1, floor=1.0, max_tt=3600`). |
| **`STRATUM_0_DISCRETE_POLE`** | `BARRIER_ENCLAVE_RATIO` | `2` | `barrier_ratio_park_walk` (`major_park, pedestrian, dist_park_perim_m, floor=15.0`), `barrier_ratio_campus_walk` (`campus, pedestrian, dist_campus_perim_m, floor=15.0`). |
| **`STRATUM_0_DISCRETE_POLE`** | `MEDIAN_CIRCUITY_RATIO` | `1` | `circuity_walk` (`ALL_LOCAL, pedestrian, p1=25.0, p2=600.0, cap=4.0, max_tt=900`). |
| **`STRATUM_0_DISCRETE_POLE`** | `HANSEN_EXP_GRAVITY` | `1` | `gravity_food_walk` (`food_walk, pedestrian, p1=0.0025, max_tt=900`). |
| **`STRATUM_1_PROXIMITY_R11`** (`4` cols) | `KTH_NEAREST_TT_S` | `2` | `tt1_n1_retail_daily_walk_s` (`nms_n1_retail_daily, pedestrian`), `tt1_n1_transit_hub_walk_s` (`nms_n1_transit_hub_surface, pedestrian`). |
| **`STRATUM_1_PROXIMITY_R11`** | `POLE_BARRIER_RATIO` | `1` | `barrier_ratio_n1_retail_walk` (`nms_n1_retail_daily, pedestrian, euclid_dist_m, floor=15.0`). |
| **`STRATUM_1_PROXIMITY_R11`** | `PYRAMID_GRAVITY_SCALE_RATIO` | `1` | `gravity_scale_ratio_n1_n2` (`nms_n1_retail_daily, NONE, p1=1, p2=2, floor=1.0`). |
| **`STRATUM_2_QUARTER_R10`** (`7` cols) | `KTH_NEAREST_TT_S` | `5` | `tt1_n2_quarter_comm_walk_s` (`pedestrian`), `tt1_n2_quarter_comm_bike_s` (`bicycle`), `tt1_n2_quarter_comm_auto_s` (`auto`), `tt1_n2_health_local_walk_s` (`nms_n2_health_care_local, pedestrian`), `tt1_n2_leisure_green_walk_s` (`nms_n2_leisure_green_culture, pedestrian`). |
| **`STRATUM_2_QUARTER_R10`** | `POLE_BARRIER_RATIO` | `1` | `barrier_ratio_n2_quarter_walk` (`nms_n2_quarter_commercial, pedestrian, euclid_dist_m, floor=15.0`). |
| **`STRATUM_2_QUARTER_R10`** | `PYRAMID_GRAVITY_SCALE_RATIO` | `1` | `gravity_scale_ratio_n2_n3` (`nms_n2_quarter_commercial, NONE, p1=2, p2=3, floor=1.0`). |
| **`STRATUM_3_CATCHMENT_R9`** (`5` cols) | `KTH_NEAREST_TT_S` | `3` | `tt1_n3_urban_core_auto_s` (`auto`), `tt1_n3_urban_core_bike_s` (`bicycle`), `tt1_n3_urban_core_transit_s` (`transit`) — tous sur `nms_n3_urban_core_hub`. |
| **`STRATUM_3_CATCHMENT_R9`** | `MODAL_RATIO_A_OVER_B` | `2` | `modal_tc_vs_auto_n3_urban_core` (`transit, floor=60.0, fb=1800.0/600.0`), `modal_bike_vs_auto_n3_urban_core` (`bicycle, floor=60.0, fb=1800.0/600.0`) — tous deux sur `nms_n3_urban_core_hub`. |

---

## 3. Projection de `wide_daas_kpis_cfg.csv` dans l'Hypercube `4 Axes × 6 Modalités`

| Dimension de l'Hypercube | Colonnes de `wide_daas_kpis_cfg.csv` | Rôle de Contrôle & Projection Analytique | Cellules Forcées à Vide (`NONE` / `0` / `0.0` / Parcimonie) |
| :--- | :--- | :--- | :--- |
| **Axe $A_1$ (`level_id`)** | `routing_stratum` $\to$ `_STRATUM_TO_LEVEL_ID` | Projette simultanément les `5` niveaux spatiaux (`LEVEL_0_NON_ROUTED`, `LEVEL_0_DISCRETE`, `LEVEL_1_RES11_NMS`, `LEVEL_2_RES10_NMS`, `LEVEL_3_RES9_NMS`) sur une ligne unique `1:1` par aimant `h3_res12`. | Aucun KPI n'est calculé à un grain plus grossier que `h3_res12` : même `tc_vs_car_ratio` (sonde `Res 9` `INFRA 55`) et les arêtes macro (`INFRA 50`) sont ramenés au grain `h3_res12` avec pénalité d'offset local. |
| **Axe $A_2$ (`routing_stratum`)** | `routing_stratum` (`5` valeurs) | Partitionne les `75` colonnes en `50` pôles discrets, `16` KPIs pyramidaux NMS (`4 + 7 + 5`) et `9` colonnes non routées. | Toute ligne avec `routing_stratum = STRATUM_0_NON_ROUTED` force obligatoirement `target_group_or_slug = NONE` et `routing_mode = NONE` (`[REG-VAL-08]`). |
| **Axe $A_3$ (`target_group_or_slug`)** | `target_group_or_slug` (`30` cibles actives + `NONE`) | Cible les `20` `quota_group_slug` discrets de `routing_tuples_cfg.csv`, les `6` strates `pole_stratum_slug` de `pyramid_strata_nms_cfg.csv`, et les `4` méta-cibles (`central_hub`, `campus`, `ALL_LOCAL`, `food_walk`). | `target_group_or_slug = NONE` sur les `9` colonnes `STRATUM_0_NON_ROUTED`. Les `420` tuples `STRATUM_0_NON_ROUTED` de `routing_tuples_cfg.csv` n'émettent aucun temps de parcours. |
| **Axe $A_4$ (`calc_rule_enum`)** | `calc_rule_enum` (`13` règles), `nuisance_or_perim_col` | Croise les temps d'accès `KTH_NEAREST_TT_S` avec les distances de nuisances/périmètres de `OVERTURE 50` / `ISO 15` et les scores gravitaires de `ISO 25` pour synthétiser les `4` familles de ratios. | `nuisance_or_perim_col = NONE` est forcé sur `64` des `75` colonnes (activé uniquement sur les `4` `STAGE20_NUISANCE_DIST`, les `3` `QUIET_ACCESS_RATIO`, les `2` `BARRIER_ENCLAVE_RATIO` et les `2` `POLE_BARRIER_RATIO`). |
| **Modalité $M_1$ (`routing_mode`)** | `routing_mode` (`pedestrian` `31`, `auto` `18`, `transit` `11`, `bicycle` `4`, `NONE` `11`) | Aligne le mode de chaque KPI sur l'échelle spatiale de la cible. | **Extinction modale par échelle** : `routing_mode = NONE` sur `11` colonnes (`9` non routées + `2` `PYRAMID_GRAVITY_SCALE_RATIO`) ; zéro KPI `auto`/`transit` sur `STRATUM_1_PROXIMITY_R11` ; zéro KPI `pedestrian` sur `STRATUM_3_CATCHMENT_R9` (`nms_n3_urban_core_hub`). |
| **Modalité $M_2$ (`Rang K-NN`)** | `param_1`, `param_2` | Sélectionne $K=1$ (`38` KPIs `tt1_*`), $K=2$ (`6` KPIs `tt2_*`), $(K_1=3, K_2=1)$ (`2` KPIs `delta_tt3_tt1_*`) et $(K_1=2, K_2=1)$ (`4` KPIs `disp_ratio_*`). | `param_2 = 0` sur `62` colonnes ; aucun $tt_2$, $\Delta(tt_3-tt_1)$ ni `disp_ratio` n'est généré sur les pôles NMS (`STRATUM_1..3`) dont `knn_quota = 1`. |
| **Modalité $M_3$ (`Horizon & Plancher/Plafond`)** | `floor_or_cap_val`, `max_tt_filter_s`, `fallback_num_s`, `fallback_den_s` | Borne les arêtes à `1800` s (`54` cols), `900` s (`2` cols) ou `3600` s (`1` col), et applique les planchers (`15.0`, `30.0`, `60.0`, `1.0`), plafonds (`2500.0`, `2000.0`, `1500.0`, `4.0`) et replis `fallback_num_s` / `fallback_den_s`. | `floor_or_cap_val = 0.0` sur `52` colonnes ; `max_tt_filter_s = 0` sur `18` colonnes ; `fallback_num_s = 0.0` sur `67` colonnes ; `fallback_den_s = 0.0` sur `64` colonnes. |
| **Modalité $M_4$ (`Pondération`)** | `param_1 = 0.0025` (`gravity_food_walk`), `param_1/2` (`gravity_scale_ratio_*`) | Pondère chaque cible alimentaire par `entity_weight` ($1$ pour `supermarket_anchor`, `entity_count_in_ring3` pour `nms_n1_retail_daily`) avec décroissance $\exp(-0.0025 \cdot tt)$, et exploite les scores `loco` en ratios inter-échelles. | Les `44` colonnes `KTH_NEAREST_TT_S` mesurent un temps d'accès pur sans pondération de masse (seule la sélection du pôle NMS amont en `ISO 25` dépend de `r3_score_loco`). |
| **Modalité $M_5$ (`Urbain/Rural`)** | Chaînage amont `ISO 25` & `INFRA 50/55` | Hérite en zone rurale des pôles élus sous régime `RURAL_REL_RES8` et des arêtes `macro_edges_res9_cache` (`INFRA 50`) pour éviter les `NULL` hors portée locale. | Si aucune cible n'est atteignable même après fusion macro, les ratios appliquent leurs replis déclaratifs `fallback_num_s` / `fallback_den_s` (`120.0`, `300.0`, `600.0`, `1800.0` s) ou `default_circuity_walk = 1.25`. |
| **Modalité $M_6$ (`Typage Physique`)** | `output_dtype`, `contract_ref` | Compacte les `46` temps de parcours en `SMALLINT` ($2\text{ octets}$) et les `25` distances/ratios en `DOUBLE` ($8\text{ octets}$), triés par `ORDER BY h3_res12 ASC` (puis projetés en `INTEGER`/`FLOAT` dans `EXPORTS 10`). | En cas d'entrée vide (`0` aimant), `_create_empty_outputs()` génère une table `res12_tt_matrix` à `0` ligne respectant strictement les `75` types du contrat (`[GLOBAL-ARC-14]`). |

---

## 4. Décodage de 2 Lignes Représentatives (Cas Nominaux)

### 4.1. Cas Nominal 1 — `KTH_NEAREST_TT_S` Multimodal avec Synthèse `transit_fallback` (`tt1_sncb_rail_transit_s`, ligne 74)

```csv
tt1_sncb_rail_transit_s,SMALLINT,true,KTH_NEAREST_TT_S,sncb_rail,STRATUM_0_DISCRETE_POLE,transit,NONE,1,0,0.0,1800,0.0,0.0,res12_tt_matrix,core/logic_compute_tt_matrix_res12.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0]` | `kpi_col_name` | `tt1_sncb_rail_transit_s` | Temps d'accès en secondes vers la 1re gare ferroviaire la plus rapide en transport en commun. |
| `col[1]` | `output_dtype` | `SMALLINT` | Entier signé 16 bits (`-32768..32767`), optimal pour un temps en secondes borné à `1800` s (`32000` s max sur arête macro). |
| `col[2]` | `enabled` | `true` | KPI actif et audité dans `audit_tt_matrix_kpis.parquet`. |
| `col[3]` | `calc_rule_enum` | `KTH_NEAREST_TT_S` | Sélection du $K^{\text{e}}$ temps de parcours minimal après déduplication par entité physique (`entity_idx`). |
| `col[4]` | `target_group_or_slug` | `sncb_rail` | Cible le groupe `sncb_rail` unifiant les `5` arrêts ferroviaires `stop_*__stop_rail` (`0D_POINT`) et les emprises ferroviaires `lu_transportation__railway` (`2D_POLY`). |
| `col[5]` | `routing_stratum` | `STRATUM_0_DISCRETE_POLE` | Pôle discret structurant de Niveau 0 (`LEVEL_0_DISCRETE`), routé également en macro-routage régional (`is_macro_regional_target = true`). |
| `col[6]` | `routing_mode` | `transit` | Mode transport en commun (combinant arêtes TC rétro-propagées de `ISO 37` et synthèse `transit_fallback`). |
| `col[7]` | `nuisance_or_perim_col` | `NONE` | Aucune colonne de nuisance requise (KPI de temps d'accès pur). |
| `col[8]` | `param_1` | `1` | Rang K-NN $K = 1$ (`rk = 1`, 1re gare la plus rapide). |
| `col[9]` | `param_2` | `0` | Non utilisé pour `KTH_NEAREST_TT_S`. |
| `col[10]` | `floor_or_cap_val` | `0.0` | Aucun plancher de dénominateur requis. |
| `col[11]` | `max_tt_filter_s` | `1800` | Seuil d'audit `uncapped_pct` fixé à $1800\text{ s}$ ($30\text{ min}$). |
| `col[12..13]` | `fallback_num_s`, `fallback_den_s` | `0.0, 0.0` | Non utilisé pour un temps scalaire direct `KTH_NEAREST_TT_S`. |
| `col[14]` | `contract_ref` | `res12_tt_matrix` | Validé contre `config/contracts/contract_compute_tt_matrix_res12.yaml`. |
| `col[15]` | `code_entrypoint` | `core/logic_compute_tt_matrix_res12.py` | Exécuté par `ComputeTtMatrixRes12Processor` (`ISO 38`). |

- **Trace SQL et GeoParquet de bout en bout** :
  1. **`01_targets_and_parents.sql` (`tmp_tt_entity_targets`)** : les cibles `stop_*__stop_rail` (issues de `targets_0d_point_res11.parquet` en `ISO 31`) et `lu_transportation__railway` (issues de `ov_targets_2d_single_street.parquet` / `ov_targets_2d_multi_street.parquet` en `OVERTURE 60`) reçoivent `cat_key = 'sncb_rail'` via leur jointure sur `tmp_cfg_routing_tuples_38` (`canonical_cat_key`) et un identifiant d'entité `entity_idx = DENSE_RANK() OVER (ORDER BY entity_id ASC)`.
  2. **`02_tt_matrix_and_edges.sql` (`tmp_tt_entity_ranked`)** :
     - La CTE `entity_best_base` extrait le meilleur temps par `(origin_res12, mode, cat_key='sncb_rail', entity_idx)` depuis `tmp_tt_all_edges` ;
     - Comme `'sncb_rail'` figure dans `SELECT DISTINCT TRIM(target_group_or_slug) FROM tmp_cfg_wide_daas_kpis_38 WHERE routing_mode = 'transit'`, la CTE `transit_fallback` calcule pour chaque paire piétonne vers une gare le temps synthétique $\min(tt_{\text{walk}},\; tt_{\text{walk\_tram/metro}} + 180 + d_{\text{net}}/6.5,\; tt_{\text{walk\_bus}} + 180 + d_{\text{net}}/4.8)$ ;
     - La CTE `entity_best_all` prend le `MIN(travel_time_sec)` entre l'arête `transit` issue de `ISO 37` et `transit_fallback`, puis classe les gares distinctes par `row_number() OVER (PARTITION BY origin_res12, mode, cat_key ORDER BY travel_time_sec ASC, network_dist_m ASC, entity_idx ASC) AS rk`.
  3. **`03_tt_matrix_pivot.sql` (`tmp_tt_pivot_aux` $\to$ `res12_tt_matrix.parquet`)** :
     - `tmp_tt_pivot_aux` pivote `MAX(travel_time_sec) FILTER (WHERE mode = 'transit' AND cat_key = 'sncb_rail' AND rk = 1) AS sn_tc1` ;
     - La projection finale écrit `COALESCE(p.sn_tc1, p.sn_wk1)::SMALLINT AS tt1_sncb_rail_transit_s` et réutilise `sn_tc1` au numérateur du ratio intermodal `modal_tc_vs_auto_sncb_rail`.

### 4.2. Cas Nominal 2 — `DISPERSION_RATIO_TT2_TT1` avec Déduplication Multi-Entrées & Replis `300.0/300.0` (`disp_ratio_hospital_auto`, ligne 106)

```csv
disp_ratio_hospital_auto,DOUBLE,true,DISPERSION_RATIO_TT2_TT1,hospital,STRATUM_0_DISCRETE_POLE,auto,NONE,2,1,30.0,1800,300.0,300.0,res12_tt_matrix,core/logic_compute_tt_matrix_res12.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0]` | `kpi_col_name` | `disp_ratio_hospital_auto` | Ratio de dispersion / monopole spatial entre le 2e et le 1er hôpital le plus rapide en voiture. |
| `col[1]` | `output_dtype` | `DOUBLE` | Flottant IEEE 754 64 bits arrondi à `2` décimales ($\ge 1.00$). |
| `col[2]` | `enabled` | `true` | KPI actif au grain `1:1` de chaque aimant `h3_res12`. |
| `col[3]` | `calc_rule_enum` | `DISPERSION_RATIO_TT2_TT1` | Famille de Ratios 1 : $\text{ROUND}(\max(1.0, tt_2 / \max(\text{floor}, tt_1)), 2)$. |
| `col[4]` | `target_group_or_slug` | `hospital` | Groupe `hospital` couvrant `bld_medical__hospital`, `lu_medical__hospital` (`2D_POLY`) et `poi_hospital__hospital` (`0D_POINT`). |
| `col[5]` | `routing_stratum` | `STRATUM_0_DISCRETE_POLE` | Pôle discret de Niveau 0 (`knn_quota = 2` dans `routing_tuples_cfg.csv`). |
| `col[6]` | `routing_mode` | `auto` | Temps de conduite automobile (urgences / accès hospitalier). |
| `col[7]` | `nuisance_or_perim_col` | `NONE` | Ratio purement cinématique ($tt_2 / tt_1$). |
| `col[8]` | `param_1` | `2` | Rang K-NN du numérateur : $K_1 = 2$ (`ho_au2 = tt2_hospital_auto_s`). |
| `col[9]` | `param_2` | `1` | Rang K-NN du dénominateur : $K_2 = 1$ (`ho_au1 = tt1_hospital_auto_s`). |
| `col[10]` | `floor_or_cap_val` | `30.0` | Plancher de dénominateur de $30{,}0\text{ s}$ empêchant l'explosion du ratio lorsqu'un aimant est situé juste devant l'entrée du 1er hôpital ($tt_1 \to 0$). |
| `col[11]` | `max_tt_filter_s` | `1800` | Horizon temporel des arêtes locales ($30\text{ min}$, complété par `macro_edges_res9_cache` en zone rurale). |
| `col[12..13]` | `fallback_num_s`, `fallback_den_s` | `300.0, 300.0` | Repli symétrique de $300\text{ s}$ si aucun hôpital n'est atteignable (produisant un ratio neutre `1.00`). |
| `col[14..15]` | `contract_ref`, `code_entrypoint` | `res12_tt_matrix, core/logic_compute_tt_matrix_res12.py` | Contrat et processeur de `ISO 38`. |

- **Trace SQL de la déduplication multi-entrées et du calcul du ratio** :
  1. **Prévention du faux $tt_2$ multi-façades (`01_targets_and_parents.sql` & `02_tt_matrix_and_edges.sql`)** : un grand complexe hospitalier (`lu_medical__hospital` ou `bld_medical__hospital`) est un polygone multi-rues (`ov_targets_2d_multi_street.parquet` en `OVERTURE 60`) possédant plusieurs nœuds d'entrée `anchor_res11` autour de son périmètre, mais partageant le **même `entity_id`** (donc le même `entity_idx`). En outre, `01_targets_and_parents.sql` exclut les POIs `poi_hospital__hospital` bruts non passés par le filtre d'hygiène souveraine de `ISO 31`. Dans `entity_best_base`, le `GROUP BY origin_res12, mode, cat_key, entity_idx` retient uniquement l'entrée la plus rapide de chaque hôpital, garantissant que `rk = 1` (`ho_au1`) et `rk = 2` (`ho_au2`) désignent **deux établissements hospitaliers physiquement distincts** !
  2. **Contrôle QA (`04_block_batches.sql`)** : `tmp_tt_order_violations` vérifie simultanément `COALESCE(tt1_hospital_auto_s, 0) <= COALESCE(tt2_hospital_auto_s, 0)` et `COALESCE(disp_ratio_hospital_auto, 1.0) >= 1.0`.

---

## 5. Décodage de 2 Lignes Ésotériques (Cas Limites / Exceptions Métier)

### 5.1. Cas Limite 1 — Croisement Multi-DAG `OVERTURE 50 × ISO 38` entre Distance Euclidienne de Nuisance `1D_TRACE` et Temps d'Accès Routier `1D_ENTRY` (`quiet_motorway_access_ratio`, ligne 103)

```csv
quiet_motorway_access_ratio,DOUBLE,true,QUIET_ACCESS_RATIO,highway_motorway_onramp,STRATUM_0_DISCRETE_POLE,auto,dist_motorway_track_m,1,0,30.0,0,0.0,300.0,res12_tt_matrix,core/logic_compute_tt_matrix_res12.py
```

- **Justification architecturale et décodage de cette ligne hybride** :
  1. **Résolution du paradoxe immobilier de l'accès autoroutier** :
     - En évaluation immobilière et géomarketing résidentiel, la proximité d'une autoroute est une **arme à double tranchant** : être à $50\text{ m}$ à vol d'oiseau du ruban autoroutier (`dist_motorway_track_m = 50.0` m, produit en `OVERTURE 50` avec plafond `2500.0` m) détruit la valeur locative par le bruit et les particules fines (surtout si aucun échangeur n'est proche), tandis qu'être situé à $1\,200\text{ m}$ du tracé autoroutier derrière un vallon mais à seulement $120\text{ s}$ ($2\text{ min}$) en voiture d'une bretelle d'accès (`tt1_motorway_onramp_auto_s = 120` s) constitue un optimum résidentiel (« calme mais connecté »).
  2. **Unification SQL `highway_motorway_axis` $\to$ `highway_motorway_onramp` (`canonical_cat_key`)** :
     - `routing_tuples_cfg.csv` (`col[20] = canonical_cat_key`) fusionne les jonctions de bretelles (`highway_motorway_onramp`) et les échantillons d'axes rapides (`highway_motorway_axis`) sous la clé canonique unique `highway_motorway_onramp` (`mw_au1`).
  3. **Formule physique $[\text{m/s}]$, plancher `floor_or_cap_val = 30.0` s et repli `fallback_den_s = 300.0` s (`03_tt_matrix_pivot.sql`)** :
     $$\text{quiet\_motorway\_access\_ratio} = \text{ROUND}\!\left(\frac{m.\text{dist\_motorway\_track\_m}}{\max\big(30.0,\; \text{COALESCE}(p.\text{mw\_au1},\; 300.0)\big)},\; 2\right)$$
     - Une maison collée sous un viaduc d'autoroute sans bretelle ($d = 40\text{ m}$, $tt_1 = 300\text{ s}$) obtient un score très faible ($40 / 300 = \mathbf{0.13\text{ m/s}}$ : fort bruit, mauvais accès).
     - Une villa située à $1\,500\text{ m}$ du Ring R0 et à $150\text{ s}$ de la bretelle obtient un score élevé ($1500 / 150 = \mathbf{10.00\text{ m/s}}$ : silence préservé et accès rapide).

### 5.2. Cas Limite 2 — Détection d'Enclavement Topologique `BARRIER_ENCLAVE_RATIO` (`barrier_ratio_park_walk`, ligne 115) vs Potentiel Gravitaire Continu Multi-Strates `HANSEN_EXP_GRAVITY` (`gravity_food_walk`, ligne 120)

```csv
barrier_ratio_park_walk,DOUBLE,true,BARRIER_ENCLAVE_RATIO,major_park,STRATUM_0_DISCRETE_POLE,pedestrian,dist_park_perim_m,1,0,15.0,0,0.0,0.0,res12_tt_matrix,core/logic_compute_tt_matrix_res12.py
gravity_food_walk,DOUBLE,true,HANSEN_EXP_GRAVITY,food_walk,STRATUM_0_DISCRETE_POLE,pedestrian,NONE,0.0025,0,0.0,900,0.0,0.0,res12_tt_matrix,core/logic_compute_tt_matrix_res12.py
```

- **Justification architecturale de `barrier_ratio_park_walk` (ligne 115)** :
  1. **Croisement entre géométrie de clôture `2D_POLY_BOUNDARY` (`OVERTURE 50`) et distance réseau `1D` vers les portails d'entrée (`OVERTURE 60` + `INFRA 50` + `ISO 37`)** :
     - En `OVERTURE 50` (`02b_ov_nuisances.sql`), `dist_park_perim_m` mesure la distance euclidienne à la **frontière extérieure complète** (`ST_Boundary`) de tout parc ou forêt (`0.0` m si à l'intérieur).
     - En `OVERTURE 60` (`02_ov_targets_2d_and_nms_masses.sql`), seuls les segments du périmètre du parc qui **intersectent un chemin piétonnier ou une porte d'accès** (`PATH_CROSSING_OR_FACADE`) deviennent des nœuds cibles routables dans Valhalla (`INFRA 50`, rétro-propagés en `ISO 37`).
     - Dans `03_tt_matrix_pivot.sql`, `d1_park_walk_m` récupère la distance réseau piétonne vers le 1er parc atteignable (`cat_key IN ('major_park', 'nms_n2_leisure_green_culture') AND rk = 1`) et la divise par $\max(15.0,\; \text{dist\_park\_perim\_m},\; \text{eu\_park\_m})$.
     - Lorsqu'une rue longe le mur arrière aveugle ou la voie ferrée bordant un grand parc ($d_{\text{park\_perim\_m}} = 18\text{ m}$), mais que le piéton doit marcher $720\text{ m}$ ($9\text{ min}$) pour contourner la clôture jusqu'au portail d'entrée, `barrier_ratio_park_walk` bondit à $720 / 18 = \mathbf{40.00}$ et remonte automatiquement dans la sonde `PROBE_BARRIER_ENCLAVE_TOP5` (`04_block_batches.sql`).
- **Justification architecturale de `gravity_food_walk` (ligne 120)** :
  1. **Méta-slug trans-strates `target_group_or_slug = food_walk` (`01_targets_and_parents.sql`)** :
     - Contrairement aux KPIs `KTH_NEAREST_TT_S` qui pointent vers un unique `quota_group_slug` ou `pole_stratum_slug`, `food_walk` est un **méta-identifiant** résolu par le booléen :
       ```sql
       TRIM(cfg.quota_group_slug) IN ('supermarket_anchor', 'nms_n1_retail_daily')::BOOLEAN AS is_food_slug
       ```
     - Il unit en une seule intégrale spatiale deux strates de nature différente :
       - les **supermarchés discrets** (`supermarket_anchor`, `STRATUM_0_DISCRETE_POLE`), où chaque établissement porte un poids unitaire `entity_weight = 1` ;
       - les **pôles commerciaux quotidiens élus par NMS** (`nms_n1_retail_daily`, `STRATUM_1_PROXIMITY_R11`), où chaque pôle porte comme poids de masse le nombre réel de commerces alimentaires/quotidiens agrégés dans son disque `Ring-3` : `GREATEST(1, COALESCE(p.entity_count_in_ring3, 1))::INTEGER AS entity_weight`.
  2. **Somme gravitaire de Hansen à décroissance exponentielle (`02_tt_matrix_and_edges.sql`)** :
     - Avec `param_1` $= \beta = 0.0025\text{ s}^{-1}$ (demi-vie d'attractivité $\ln(2) / 0.0025 \approx 277\text{ s} \approx 4{,}6\text{ min}$ à pied) et un horizon strict `max_tt_filter_s = 900` s ($15\text{ min}$), `gravity_food_walk` somme continûment l'ensemble de l'offre alimentaire accessible à pied sans effet de falaise arbitraire à $5$ ou $10$ minutes.
