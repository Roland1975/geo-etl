# docs/guides/17_mutualisation_et_routage_valhalla.md
# VERSION ID: 01

# Guide 17 — Étapes `35` (`route_valhalla_sparse_res11`) & `36` (`probe_regional_macro_routes`) : Double Déduplication Anti-Shadowing, Mutualisation par `(block_res8, quota_group_slug)`, Parallélisation HTTP `/sources_to_targets` & Sondes Macro `Res 9`

Ce guide détaille l'architecture de routage matriciel haute performance du moteur **GEO-ETL** (`v1.57`) : le routage local épars au grain `H3 Res 11` en étape `35` (**`route_valhalla_sparse_res11`**) et le macro-routage régional au grain `H3 Res 9` couplé aux sondes multimodales `/route` en étape `36` (**`probe_regional_macro_routes`**) (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[GLOBAL-ARC-39]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-50]`).

---

## 1. Unification `1NF` des Cibles `31..34` & Court-Circuit Mathématique $d = 0$ (`core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql:12-77`)

### 1.1. Table Unifiée `tmp_unified_entity_targets` (`56` Tuples Actifs sur `26` Groupes Fonctionnels)
La table `tmp_unified_entity_targets` (`01_unify_targets_and_blocks.sql:12-50`) consolide par `UNION ALL` les quatre tables de cibles préparées aux étapes `31` à `34` (`targets_0d_point_res11`, `targets_1d_line_res11`, `targets_2d_single_street`, `targets_2d_multi_street`) sur les trois strates routées localement :
- `STRATUM_0_DISCRETE_POLE` (`51` tuples actifs à Bruxelles, regroupés en `21` `quota_group_slug` de niveau `LEVEL_0_DISCRETE`) ;
- `STRATUM_1_PROXIMITY_R11` (`2` tuples `NMS_POLE` de niveau `LEVEL_1_RES11_NMS` : `nms_n1_retail_daily`, `nms_n1_transit_hub_surface`) ;
- `STRATUM_2_QUARTER_R10` (`3` tuples `NMS_POLE` de niveau `LEVEL_2_RES10_NMS` : `nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`).

Chaque cible unifiée porte ses plafonds cinématiques extraits de `routing_tuples_cfg.csv` (`walk_max_s`, `bike_max_s`, `tc_max_s`, `auto_max_s`), son quota `knn_quota` et sa marge de sécurité `knn_safety_margin`.

### 1.2. Court-Circuit Mathématique $d = 0$ (`tmp_shortcircuit_d0_edges_res11`, lignes 62-77) & Préparation Piétonne pour la Synthèse TC
Lorsqu'une origine `origin_res11` coïncide exactement avec l'hexagone `target_res11` d'une cible (`o.origin_res11 = u.target_res11`), la distance réseau à parcourir entre l'ancre d'origine et l'ancre de cible est mathématiquement nulle ($d = 0$, seul subsistant le décalage interne `Res 12 -> Res 11` qui sera ajouté à l'étape `37`).
- La table **`tmp_shortcircuit_d0_edges_res11`** génère directement en SQL les arêtes `travel_time_sec = 0`, `network_dist_m = 0`, `is_short_circuit_d0 = TRUE` pour chaque mode éligible (`pedestrian`, `bicycle`, `auto`), tandis que `_call_valhalla_sparse_batch()` (`core/logic_route_valhalla_sparse_res11.py:85`) court-circuite `if orig_id == tgt_id` sans émettre d'appel HTTP ;
- **Couplage Piéton $\to$ Transport en Commun (`walk_max_s > 0 OR tc_max_s > 0`, lignes 66 et 108)** : une cible routée en mode `transit` (`tc_max_s > 0`, ex. école secondaire ou université) est systématiquement marquée éligible au routage `pedestrian` (`elig_walk = MAX(CASE WHEN walk_max_s > 0 OR tc_max_s > 0 THEN 1 ELSE 0 END)`) afin que l'étape `35` calcule la distance réseau $d_{\text{net}, 11}$ nécessaire à la synthèse vectorisée du mode `transit` en étape `37`.

---

## 2. Algorithme de Double Déduplication (`entity_id` puis `target_res11`) & Mutualisation K-NN par `(block_res8, quota_group_slug)` (`[REG-VAL-07]`, `[REG-VAL-08]`)

### 2.1. Les Deux Biais Critiques Éliminés par la Double Déduplication
Un algorithme K-NN naïf qui sélectionnerait les $K$ cellules `target_res11` les plus proches d'un bloc `block_res8` souffrirait de deux pathologies majeures :
1. **Auto-saturation multi-entrées d'un grand polygone (`2D_POLY`)** : un grand parc multi-rues (`lu_park__park` en tier `R3_ALL_AT_RES10`) possède jusqu'à 15 entrées `anchor_res11` autour de son périmètre. Sans déduplication préalable par `entity_id`, les $3 + 1 = 4$ places du quota `major_park` (`knn_quota = 3, knn_safety_margin = 1`) seraient intégralement consommées par 4 portes du **même parc**, aveuglant l'indicateur $tt_2$ (`tt2_park_walk_s`) et l'écart $\Delta(tt_3 - tt_1)$ (`delta_tt3_tt1_park_walk_s`) !
2. **Effet d'éclipse (*Shadowing*) inter-catégories et inflation des quotas par tuple** : le groupe fonctionnel `edu_higher_university` fédère `6` tuples Overture/Bâtiments (`poi_college_university__college_university`, `bld_education__university`, `lu_education__university`, `bld_education__college`, `lu_education__college`, `bld_education__college_university`). Allouer `1 (+1) = 2` cibles séparément à chacun des 6 tuples interrogerait $12$ cibles universitaires redondantes par bloc au lieu des $2$ campus réellement les plus proches.

### 2.2. Les 3 CTEs SQL de `tmp_sparse_block_tgts_flat` (`01_unify_targets_and_blocks.sql:81-112`)
Le script `01_unify_targets_and_blocks.sql` résout ces deux biais par une cascade exacte en 3 étapes au sein de chaque bloc d'origines `bc.block_res8` (`859` blocs `h3_res8` à Bruxelles) :

```sql
WITH best_ent_anchor AS (
    -- 1. Déduplication par entité physique : 1 seule entrée anchor_res11 (la plus proche du bloc) par entity_id
    SELECT
        bc.block_res8, u.quota_group_slug, u.entity_id, u.anchor_res11 AS target_res11,
        u.lat, u.lon, u.walk_max_s, u.bike_max_s, u.tc_max_s, u.auto_max_s, u.knn_quota, u.knn_safety_margin,
        ((bc.bx - u.x_3812)*(bc.bx - u.x_3812) + (bc.by - u.y_3812)*(bc.by - u.y_3812)) AS d2
    FROM block_centers bc
    CROSS JOIN tmp_unified_entity_targets u
    WHERE u.knn_quota > 0
      AND u.routing_stratum IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10')
    QUALIFY ROW_NUMBER() OVER (PARTITION BY bc.block_res8, u.quota_group_slug, u.entity_id ORDER BY d2 ASC, u.anchor_res11 ASC) = 1
),
dedup_grp_anchor AS (
    -- 2. Déduplication intra-cellule par groupe : fusionne les entités d'un même quota_group_slug co-localisées sur le même target_res11
    SELECT * FROM best_ent_anchor
    QUALIFY ROW_NUMBER() OVER (PARTITION BY block_res8, quota_group_slug, target_res11 ORDER BY d2 ASC, entity_id ASC) = 1
),
knn_per_group AS (
    -- 3. Sélection K-NN équitable par quota_group_slug (K + M entités/ancres distinctes garanties par groupe fonctionnel)
    SELECT * FROM dedup_grp_anchor
    QUALIFY ROW_NUMBER() OVER (PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC) <= (knn_quota + knn_safety_margin)
)
-- 4. Mutualisation finale inter-groupes sur (block_res8, target_res11) avant appel HTTP Valhalla
SELECT
    block_res8, target_res11, MIN(lat)::DOUBLE AS lat, MIN(lon)::DOUBLE AS lon,
    MAX(CASE WHEN walk_max_s > 0 OR tc_max_s > 0 THEN 1 ELSE 0 END)::INTEGER AS elig_walk,
    MAX(CASE WHEN bike_max_s > 0 THEN 1 ELSE 0 END)::INTEGER AS elig_bike,
    MAX(CASE WHEN auto_max_s > 0 THEN 1 ELSE 0 END)::INTEGER AS elig_auto
FROM knn_per_group
GROUP BY block_res8, target_res11;
```

### 2.3. Métriques Réelles de Mutualisation et de Routage sur Bruxelles (`35_route_valhalla_sparse_res11/reports/01_report_valhalla_sparse_and_shortcircuits.txt`)
1. **Gain de mutualisation par groupe fonctionnel (`Table 4`)** :
   - Sur l'ensemble des **`26` groupes de quotas actifs** (`21` `LEVEL_0_DISCRETE` + `2` `LEVEL_1_RES11_NMS` + `3` `LEVEL_2_RES10_NMS`, couvrant `56` tuples et `14,571` entités qualifiées), les `19,690` paires pré-mutualisation sont réduites à **`16,985` ancres `target_res11` post-mutualisation** (**`13.74%` de gain intra-cellule global**, atteignant **`32.15%`** sur `edu_higher_university`, **`28.71%`** sur `edu_general_school`, **`28.03%`** sur `hospital`, **`26.25%`** sur `gas_station` et **`25.30%`** sur `stop_bus_any`) ;
   - La somme des quotas de cibles par bloc `h3_res8` est divisée par **$2.25\times$**, passant de **`91 (+35) = 126` cibles** (somme par tuple avant mutualisation) à **`40 (+16) = 56` ancres maximum par bloc** après mutualisation par `quota_group_slug`.
2. **Impact par bloc `h3_res8` et débit HTTP Valhalla (`Table 5`)** :
   - Sur les **`859` blocs `h3_res8` de Bruxelles**, le nombre moyen de cibles interrogées par bloc passe de `125.00` candidats bruts à **`53.05` ancres dédupliquées** (`Min = 46`, `P50 = 53`, `P90 = 55`, `Max = 56`), routées en seulement **`2,577` requêtes HTTP `/sources_to_targets` en `464.38 s`** ($\sim 7{,}7\text{ min}$).
3. **Efficacité par mode cinématique (`Table 1`)** :

| Mode Valhalla | `Total_Candidate_Pairs` | `ShortCircuited_d0_Pairs` (`%`) | `Valhalla_HTTP_Pairs` | `Accepted_Within_MaxS_Pairs` | `Post_Valhalla_Rejected_Pct` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`auto`** | `4,096,847` | **`11,010`** (`0.27%`) | `4,085,837` | **`3,995,887`** | **`2.47%`** |
| **`bicycle`** | `3,993,762` | **`7,198`** (`0.18%`) | `3,986,564` | **`3,423,253`** | **`14.31%`** |
| **`pedestrian`** | `4,234,663` | **`9,724`** (`0.23%`) | `4,224,939` | **`3,401,423`** | **`19.72%`** |
| **TOTAL `sparse_edges_res11`** | **`12,325,272`** | **`27,932`** (`0.23%`) | **`12,297,340`** | **`10,820,563` arêtes retenues** | **`12.01%`** |

---

## 3. Parallélisation HTTP `/sources_to_targets`, Ordonnancement LPT, Élagage Post-Valhalla & Zero-RAM Virtual View

1. **Ordonnancement LPT (*Longest Processing Time First*) et Chunking HTTP (`core/logic_route_valhalla_sparse_res11.py:182-254`)** :
   - Les `859` blocs `h3_res8` sont triés par charge matricielle décroissante `-len(srcs) * sum(len(tgts) for tgts in mode_tgts.values())` (`[GLOBAL-ARC-48]`) afin que les blocs urbains les plus denses soient soumis en premier au pool de `valhalla_io_workers = 128` threads HTTP ;
   - Chaque matrice `(sources, targets)` est découpée en sous-tuiles `valhalla_matrix_src_chunk = 50` $\times$ `valhalla_matrix_tgt_chunk = 100` et distribuée en Round-Robin sur la liste `valhalla_api_urls = ["http://valhalla:8002", "http://valhalla_2:8002"]` ;
   - Conformément à **`[GLOBAL-ARC-39]`** (*Zero-Nested Threading*), aucun worker HTTP n'exécute de requête SQL DuckDB : chaque lot terminé est immédiatement sérialisé en fichier Parquet individuel `chunk_<idx:05d>.parquet` avec `row_group_size = 100000` (`[GLOBAL-ARC-43]`), puis lu en **Zero-RAM** via `self.create_chunks_view("v_sparse_valhalla_raw", chunks_dir)` (`[GLOBAL-ARC-44]`).
2. **Règle d'acceptation Post-Valhalla avec garantie K-NN (`02_finalize_sparse_edges.sql:33-79`)** :
   - Pour chaque arête retournée par Valhalla, la CTE `ranked` classe les cibles atteintes par `(origin_res11, mode, tuple_slug)` (`ORDER BY travel_time_sec ASC, network_dist_m ASC, target_res11 ASC AS tuple_rk`) ;
   - Une arête est retenue dans `sparse_edges_res11.parquet` (`6` colonnes, triées par `ORDER BY origin_res11 ASC, target_res11 ASC, mode ASC`) si et seulement si :
     $$\text{is\_accepted} \iff \text{is\_short\_circuit\_d0} \;\lor\; \big(\text{travel\_time\_sec} \le \text{tuple\_mode\_max\_s}\big) \;\lor\; \big(\text{tuple\_rk} \le \text{knn\_quota}\big)$$
   - La disjonction **`OR r.tuple_rk <= r.knn_quota`** est essentielle : même si une origine périurbaine se trouve à $22\text{ min}$ à pied de l'école ou du supermarché le plus proche (au-delà du budget urbain nominal de $15\text{ min}$), ses `knn_quota` équipements les plus proches sont préservés sans jamais créer de `NULL` artificiel !

---

## 4. Étape `36` (`probe_regional_macro_routes`) — Ancres Parentes `Res 9`, Macro-Routage Régional K-NN & Sondes Multimodales `/route`

### 4.1. Échantillonnage des Parents `Res 9` (`54.38x` de Compression) & Sélection K-NN Régionale sans Plafond BBOX (`01_macro_parents_and_targets.sql`)
Pour les équipements rares à rayonnement régional ou métropolitain (`is_macro_regional_target = true` ou `routing_stratum = 'STRATUM_3_CATCHMENT_R9'`), un routage local borné se heurterait à des horizons $> 30\text{ min}$ en périphérie. L'étape `36` (`probe_regional_macro_routes`) opère donc au grain **`parent_res9`** ($\sim 0{,}105\text{ km}^2$) :
1. **`tmp_macro_sampled_parents` (lignes 5-16)** : élit une ancre représentative `origin_res11` par cellule `parent_res9` (`ORDER BY is_true_intersection DESC, (flow_direction = 'TWOWAY') DESC, origin_res11 ASC`). À Bruxelles, les `266,702` aimants `Res 12` (`92,193` ancres `Res 11`) sont représentés par **`4,904` parents `Res 9`** (facteur de réduction de **`54.38x`** !) ;
2. **Sélection K-NN régionale sur les `7` catégories macro (`tmp_macro_tgts_flat`, lignes 18-91)** : croise sans aucun filtre de rayon BBOX les `4,904` parents `Res 9` avec l'ensemble des **`7` `macro_cat` régionaux** (`hospital` [`211` entités], `motorway_onramp` [`728`], `nms_n3_urban_core_hub` [`29`], `primary_road` [`1,132`], `secondary_road` [`1,197`], `sncb_rail` [`107`], `town_hall` [`47`]), applique la même double déduplication (`entity_id` puis `target_res11`) et retient `knn_quota + knn_safety_margin` cibles par `(parent_res9, macro_cat)` pour matérialiser **`macro_edges_res9.parquet`** (`9` colonnes, **`302,785` arêtes régionales** à Bruxelles).

### 4.2. Sondes Multimodales `/route` vers le Cœur Urbain `N3` & Formule de Repli `HTTP 400` (`02_finalize_macro_edges.sql:56-101` `[REG-VAL-06]`)
En parallèle des matrices `/sources_to_targets`, `_probe_single_parent_route()` (`core/logic_probe_regional_macro_routes.py:114-184`) exécute pour chaque parent `Res 9` une sonde point-à-point `/route` en mode `auto` et en mode `multimodal` (GTFS) vers le pôle `nms_n3_urban_core_hub` (ou `sncb_rail`) distant d'au moins $500\text{ m}$ ($d^2 > 250\,000\text{ m}^2$, lignes 252-260) afin d'empêcher les ratios triviaux $0\text{ s}/0\text{ s} = 1.0$.

Lorsque l'endpoint `/route` `multimodal` de Valhalla renvoie `HTTP 400` (absence d'arrêt GTFS dans le rayon de marche initial ou horaire hors couverture locale), `02_finalize_macro_edges.sql` (lignes 81-94) synthétise un temps de transport en commun réaliste à partir des arêtes piétonnes vers les arrêts de tram/train/métro (`walk_tram_s`) et de bus (`walk_bus_s`) du parent `Res 9` et de la distance routière `auto_dist_m` :

$$tt_{\text{tc\_s}}(r_9) = \text{ROUND}\!\left(\min\!\left(tt_{\text{walk\_tram\_s}}(r_9) + 180 + \frac{d_{\text{auto\_m}}(r_9)}{6.5},\; tt_{\text{walk\_bus\_s}}(r_9) + 180 + \frac{d_{\text{auto\_m}}(r_9)}{4.8}\right)\right)$$

- **Métriques réelles de Bruxelles (`36_probe_regional_macro_routes/reports/01_report_macro_routes_and_transit_probes.txt`, Table 2)** :
  - **`4,904` parents `Res 9` sondés** dans `transit_hub_probes_res9.parquet` (`5` colonnes triées par `ORDER BY parent_res9 ASC`) ;
  - Temps médian TC `med_transit = 946.0 s` ($15{,}8\text{ min}$) vs temps médian automobile hors-pointe `med_auto = 263.0 s` ($4{,}4\text{ min}$) ;
  - Ratio de compétitivité `tc_vs_car_ratio` : **médiane = `3.83`**, **minimum = `1.64`**, **maximum = `12.97`** (`PROBE_TRANSIT_VS_AUTO_HUB_RATIO` — statut **`OK`**).
