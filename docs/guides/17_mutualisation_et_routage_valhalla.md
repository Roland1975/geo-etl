# docs/guides/17_mutualisation_et_routage_valhalla.md
# VERSION ID: 03

# Guide 17 — Étapes `35` (`route_valhalla_sparse_res11`) & `36` (`probe_regional_macro_routes`) : Double Déduplication Anti-Shadowing, Mutualisation `(h3_res7, mode)`, Dual-Valhalla `/sources_to_targets` & Sondes Multimodales GTFS `Res 9`

Ce guide détaille l'architecture de routage matriciel haute performance du moteur **GEO-ETL** (`v1.59`, métriques post-Lot 12 issues du run de référence `ISO_20261122T125530_2026-10-21.0_brussels_brussels`) : le routage local épars au grain `H3 Res 11` en étape `35` (**`route_valhalla_sparse_res11`**) et le macro-routage régional au grain `H3 Res 9` couplé aux sondes multimodales GTFS `/route` en étape `36` (**`probe_regional_macro_routes`**) (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[REG-VAL-09]`, `[REG-VAL-10]`, `[GLOBAL-ARC-39]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-50]`).

---

## 1. Unification `1NF` des Cibles `31..34` & Court-Circuit Mathématique $d = 0$ (`core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql`)

### 1.1. Table Unifiée `tmp_unified_entity_targets` (`56` Tuples Actifs sur `26` Groupes Fonctionnels)
La table `tmp_unified_entity_targets` (`01_unify_targets_and_blocks.sql`) consolide par `UNION ALL` les quatre tables de cibles préparées aux étapes `31` à `34` (`targets_0d_point_res11`, `targets_1d_line_res11`, `targets_2d_single_street`, `targets_2d_multi_street`) sur les trois strates routées localement :
- `STRATUM_0_DISCRETE_POLE` (`51` tuples actifs à Bruxelles, regroupés en `21` `quota_group_slug` de niveau `LEVEL_0_DISCRETE`) ;
- `STRATUM_1_PROXIMITY_R11` (`2` tuples `NMS_POLE` de niveau `LEVEL_1_RES11_NMS` : `nms_n1_retail_daily`, `nms_n1_transit_hub_surface`) ;
- `STRATUM_2_QUARTER_R10` (`3` tuples `NMS_POLE` de niveau `LEVEL_2_RES10_NMS` : `nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`).

Chaque cible unifiée porte ses plafonds cinématiques extraits de `routing_tuples_cfg.csv` (`walk_max_s`, `bike_max_s`, `tc_max_s`, `auto_max_s`), son quota `knn_quota` et sa marge de sécurité `knn_safety_margin`.

### 1.2. Court-Circuit Mathématique $d = 0$ (`tmp_shortcircuit_d0_edges_res11`) & Préparation Piétonne pour la Synthèse TC
Lorsqu'une origine `origin_res11` coïncide exactement avec l'hexagone `target_res11` d'une cible (`o.origin_res11 = u.target_res11`), la distance réseau à parcourir entre l'ancre d'origine et l'ancre de cible est mathématiquement nulle ($d = 0$, seul subsistant le décalage interne `Res 12 -> Res 11` ajouté à l'étape `37`).
- La table **`tmp_shortcircuit_d0_edges_res11`** génère directement en SQL les arêtes `travel_time_sec = 0`, `network_dist_m = 0`, `is_short_circuit_d0 = TRUE` pour chaque mode éligible (`pedestrian`, `bicycle`, `auto`), tandis que `_call_valhalla_sparse_batch()` (`core/logic_route_valhalla_sparse_res11.py`) court-circuite `if orig_id == tgt_id` sans émettre d'appel HTTP ;
- **Couplage Piéton $\to$ Transport en Commun (`walk_max_s > 0 OR tc_max_s > 0`)** : une cible routée en mode `transit` (`tc_max_s > 0`, ex. école secondaire ou université) est systématiquement marquée éligible au routage `pedestrian` (`elig_walk = MAX(CASE WHEN walk_max_s > 0 OR tc_max_s > 0 THEN 1 ELSE 0 END)`) afin que l'étape `35` calcule la distance réseau $d_{\text{net}, 11}$ nécessaire à la synthèse vectorisée du mode `transit` en étape `37`.

---

## 2. Algorithme de Double Déduplication (`entity_id` puis `target_res11`), Élagage Euclidien Modal & Mutualisation K-NN (`[REG-VAL-07]`, `[REG-VAL-08]`, `[REG-VAL-09]`)

### 2.1. Les Deux Biais Critiques Éliminés par la Double Déduplication
Un algorithme K-NN naïf qui sélectionnerait les $K$ cellules `target_res11` les plus proches d'un bloc `block_res8` souffrirait de deux pathologies majeures :
1. **Auto-saturation multi-entrées d'un grand polygone (`2D_POLY`)** : un grand parc multi-rues (`lu_park__park` en tier `R3_ALL_AT_RES10`) possède jusqu'à 15 entrées `anchor_res11` autour de son périmètre. Sans déduplication préalable par `entity_id`, les $3 + 1 = 4$ places du quota `major_park` (`knn_quota = 3, knn_safety_margin = 1`) seraient intégralement consommées par 4 portes du **même parc**, aveuglant l'indicateur $tt_2$ (`tt2_park_walk_s`) et l'écart $\Delta(tt_3 - tt_1)$ (`delta_tt3_tt1_park_walk_s`) ;
2. **Effet d'éclipse (*Shadowing*) inter-catégories et inflation des quotas par tuple** : le groupe fonctionnel `edu_higher_university` fédère `6` tuples Overture/Bâtiments. Allouer `1 (+1) = 2` cibles séparément à chacun des 6 tuples interrogerait $12$ cibles universitaires redondantes par bloc au lieu des $2$ campus réellement les plus proches.

### 2.2. Cascade SQL K-NN & Élagage Euclidien Modal (`01_unify_targets_and_blocks.sql`)
Le script `01_unify_targets_and_blocks.sql` résout ces biais sur grille entière `(gx, gy)` (`[GLOBAL-ARC-51]`) puis applique l'élagage euclidien modal (`[REG-VAL-09]`) avant tout appel HTTP Valhalla :
- **Étape 35 (`route_valhalla_sparse_res11.ini`)** : `max_walk_euclid_m = 4500`, `max_bike_euclid_m = 5500`, `max_auto_euclid_m = 12000` ;
- **Étape 36 (`probe_regional_macro_routes.ini`)** : `max_walk_euclid_m = 5000`, `max_bike_euclid_m = 6000` (sans plafond euclidien en `auto` pour garantir la couverture régionale complète).

```sql
WITH best_ent_anchor AS (
    -- 1. Déduplication par entité physique : 1 seule entrée anchor_res11 (la plus proche du bloc) par entity_id
    SELECT
        bc.block_res8, u.quota_group_slug, u.entity_id, u.anchor_res11 AS target_res11,
        u.lat, u.lon, u.walk_max_s, u.bike_max_s, u.tc_max_s, u.auto_max_s, u.knn_quota, u.knn_safety_margin,
        ((bc.bx - u.x_3812)*(bc.bx - u.x_3812) + (bc.by - u.y_3812)*(bc.by - u.y_3812)) AS d2
    FROM block_centers bc
    JOIN tmp_unified_entity_targets u ON ...
    WHERE u.knn_quota > 0
      AND u.routing_stratum IN ('STRATUM_0_DISCRETE_POLE', 'STRATUM_1_PROXIMITY_R11', 'STRATUM_2_QUARTER_R10')
    QUALIFY ROW_NUMBER() OVER (PARTITION BY bc.block_res8, u.quota_group_slug, u.entity_id ORDER BY d2 ASC, u.anchor_res11 ASC) = 1
),
dedup_grp_anchor AS (
    -- 2. Déduplication intra-cellule par groupe : fusionne les entités co-localisées sur le même target_res11
    SELECT * FROM best_ent_anchor
    QUALIFY ROW_NUMBER() OVER (PARTITION BY block_res8, quota_group_slug, target_res11 ORDER BY d2 ASC, entity_id ASC) = 1
),
knn_per_group AS (
    -- 3. Sélection K-NN équitable par quota_group_slug (K + M entités/ancres distinctes garanties)
    SELECT * FROM dedup_grp_anchor
    QUALIFY ROW_NUMBER() OVER (PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC) <= (knn_quota + knn_safety_margin)
)
-- 4. Mutualisation finale inter-groupes avec élagage euclidien modal avant appel HTTP Valhalla
SELECT
    block_res8, target_res11, MIN(lat)::DOUBLE AS lat, MIN(lon)::DOUBLE AS lon,
    MAX(CASE WHEN (walk_max_s > 0 OR tc_max_s > 0) AND d2 <= {max_walk_d2} THEN 1 ELSE 0 END)::INTEGER AS elig_walk,
    MAX(CASE WHEN bike_max_s > 0 AND d2 <= {max_bike_d2} THEN 1 ELSE 0 END)::INTEGER AS elig_bike,
    MAX(CASE WHEN auto_max_s > 0 AND d2 <= {max_auto_d2} THEN 1 ELSE 0 END)::INTEGER AS elig_auto
FROM knn_per_group
GROUP BY block_res8, target_res11;
```

### 2.3. Métriques Réelles Post-Lot 12 sur Bruxelles (`35_route_valhalla_sparse_res11/reports/01_report_valhalla_sparse_and_shortcircuits.txt`)
1. **Gain de mutualisation par groupe fonctionnel (`Table 4`)** :
   - Sur l'ensemble des **`26` groupes de quotas actifs** (`21` `LEVEL_0_DISCRETE` + `2` `LEVEL_1_RES11_NMS` + `3` `LEVEL_2_RES10_NMS`, couvrant **`56` tuples** et **`14,565` entités qualifiées**), les **`19,688` paires pré-mutualisation** sont réduites à **`16,980` ancres `target_res11` post-mutualisation** (**`13.75%` de gain global**, atteignant **`32.26%`** sur `edu_higher_university`, **`28.78%`** sur `hospital`, **`28.71%`** sur `edu_general_school`, **`25.93%`** sur `gas_station` et **`25.30%`** sur `stop_bus_any`) ;
   - La somme des quotas de cibles par bloc `h3_res8` est divisée par **$2.25\times$**, passant de **`91 (+35) = 126` cibles** à **`40 (+16) = 56` ancres maximum par bloc**.
2. **Impact par bloc `h3_res8` et débit HTTP Dual-Valhalla (`Table 5`)** :
   - Sur les **`859` blocs `h3_res8` de Bruxelles**, le nombre moyen de cibles interrogées par bloc s'établit à **`52.55` ancres dédupliquées** (`Min = 41`, `P50 = 53`, `P90 = 55`, `Max = 56`), routées en **`2,422` requêtes HTTP `/sources_to_targets` en `331.16 s`** (durée totale de l'étape `35` : **`338.79 s`**).
3. **Efficacité par mode cinématique (`Table 1`)** :

| Mode Valhalla | `Total_Candidate_Pairs` | `ShortCircuited_d0_Pairs` (`%`) | `Valhalla_HTTP_Pairs` | `Accepted_Within_MaxS_Pairs` | `Post_Valhalla_Rejected_Pct` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`auto`** | `4,080,518` | **`11,002`** (`0.27%`) | `4,069,516` | **`3,988,114`** | **`2.27%`** |
| **`bicycle`** | `3,613,168` | **`7,194`** (`0.20%`) | `3,605,974` | **`3,212,646`** | **`11.11%`** |
| **`pedestrian`** | `3,686,135` | **`9,718`** (`0.26%`) | `3,676,417` | **`3,099,510`** | **`15.96%`** |
| **TOTAL `sparse_edges_res11`** | **`11,379,821`** | **`27,914`** (`0.25%`) | **`11,351,907`** | **`10,300,270` arêtes retenues** | **`9.50%`** |

- Empreinte disque : `sparse_edges_res11.parquet` = **`10,300,270` lignes**, **`103` Row Groups**, **`35.66 MB`** (`ZSTD`).

---

## 3. Mutualisation par Super-Blocs `(h3_res7, mode)`, Dual-Valhalla Round-Robin & Zero-RAM Virtual View (`[REG-VAL-09]`, `[REG-VAL-10]`)

1. **Mutualisation `(h3_res7, mode)`, Pas Dynamique `eff_src_step` & Filtrage `allowed_tgts` (`core/logic_route_valhalla_sparse_res11.py`)** :
   - Les blocs `h3_res8` frères partageant un même parent `h3_res7` sont regroupés par `(h3_res7, mode)` afin de saturer le budget matriciel par requête HTTP et réduire le surcoût réseau ;
   - Le pool HTTP exécute **`valhalla_io_workers = 24`** workers concurrents distribués en Round-Robin sur **`valhalla_api_urls = ["http://valhalla:8002", "http://valhalla-2:8002"]`**, avec des tuiles nominales **`valhalla_matrix_src_chunk = 40`** $\times$ **`valhalla_matrix_tgt_chunk = 60`** (`2 400` paires/requête), un pas dynamique **`eff_src_step`** qui élargit le lot d'origines lorsque le nombre de cibles d'un super-bloc est inférieur à `60`, et un filtrage post-réponse **`allowed_tgts`** qui ne retient que les cibles légitimes de chaque bloc `h3_res8` ;
   - **Invariant Valhalla `3.5.1` (`[REG-VAL-10]`)** : `/sources_to_targets` est strictement restreint à `pedestrian`, `bicycle` et `auto` (`service_limits.multimodal.max_matrix_location_pairs = 0`), et la stabilité du mode `bicycle` près des gares est garantie par le nettoyage post-compilation du bit `kBicycleAccess` (`0x4004`) sur les tuiles Niveau `3` ;
   - Conformément à **`[GLOBAL-ARC-39]`** (*Zero-Nested Threading*), aucun worker HTTP n'exécute DuckDB : les arêtes sont accumulées dans un tampon en mémoire puis écrites par flush Parquet bufférisé (`chunk_flush_min_rows = 250000` en étape `35`, `100000` en étape `36`, `row_group_size = 100000` `[GLOBAL-ARC-43]`), assemblées ensuite en **Zero-RAM** via `self.create_chunks_view(...)` (`[GLOBAL-ARC-44]`).
2. **Règle d'acceptation Post-Valhalla avec garantie K-NN (`02_finalize_sparse_edges.sql`)** :
   - Pour chaque arête retournée par Valhalla, la CTE `ranked` classe les cibles atteintes par `(origin_res11, mode, tuple_slug)` (`ORDER BY travel_time_sec ASC, network_dist_m ASC, target_res11 ASC AS tuple_rk`) ;
   - Une arête est retenue dans `sparse_edges_res11.parquet` (`6` colonnes, triées par `ORDER BY origin_res11 ASC, target_res11 ASC, mode ASC`) si et seulement si :
     $$\text{is\_accepted} \iff \text{is\_short\_circuit\_d0} \;\lor\; \big(\text{travel\_time\_sec} \le \text{tuple\_mode\_max\_s}\big) \;\lor\; \big(\text{tuple\_rk} \le \text{knn\_quota}\big)$$
   - La disjonction **`OR r.tuple_rk <= r.knn_quota`** garantit qu'aucune origine périurbaine ne subit de `NULL` artificiel lorsque l'équipement le plus proche dépasse le budget urbain nominal.

---

## 4. Étape `36` (`probe_regional_macro_routes`) — Ancres Parentes `Res 9`, Macro-Routage Régional & Sondes Multimodales GTFS Réelles

### 4.1. Échantillonnage des Parents `Res 9` (`54.38x` de Compression) & Sélection K-NN Régionale (`01_macro_parents_and_targets.sql`)
Pour les équipements rares à rayonnement régional ou métropolitain (`is_macro_regional_target = true` ou `routing_stratum = 'STRATUM_3_CATCHMENT_R9'`), l'étape `36` (`probe_regional_macro_routes`) opère au grain **`parent_res9`** ($\sim 0{,}105\text{ km}^2$) :
1. **`tmp_macro_sampled_parents`** : élit une ancre représentative `origin_res11` par cellule `parent_res9` (`ORDER BY is_true_intersection DESC, (flow_direction = 'TWOWAY') DESC, origin_res11 ASC`). À Bruxelles, les `266,702` aimants `Res 12` (`92,193` ancres `Res 11`) sont représentés par **`4,904` parents `Res 9`** (compression **`54.38x`**) ;
2. **Sélection K-NN régionale sur les `7` catégories macro** : croise les `4,904` parents `Res 9` avec les **`7` `macro_cat` régionaux** (`hospital`, `motorway_onramp`, `nms_n3_urban_core_hub`, `primary_road`, `secondary_road`, `sncb_rail`, `town_hall`), avec élagage euclidien doux en `walk`/`bike` (`max_walk_euclid_m = 5000`, `max_bike_euclid_m = 6000`), mutualisation `(h3_res7, mode)` et flush `chunk_flush_min_rows = 100000` pour matérialiser **`macro_edges_res9.parquet`** (**`210,685` arêtes régionales**, **`215,589` lignes totales** sur l'étape `36` incluant les `4,904` sondes, durée totale Stage `36` : **`25.22 s`**).

### 4.2. Sondes Multimodales GTFS Réelles `/route` vers le Cœur Urbain `N3` (`[REG-VAL-06]`, `[REG-VAL-10]`)
En parallèle des matrices `/sources_to_targets`, `_probe_single_parent_route()` (`core/logic_probe_regional_macro_routes.py`) exécute pour chaque parent `Res 9` (dédupliqué régionalement par `block_res8`) une sonde point-à-point `POST /route` en mode `auto` et en mode **`multimodal`** (horaires GTFS Niveau `3` à `2026-10-13T08:00`) vers le pôle `nms_n3_urban_core_hub` (ou `sncb_rail`) distant d'au moins $500\text{ m}$ ($d^2 > 250\,000\text{ m}^2$).

En cas de `HTTP 400` ponctuel (arrêt isolé hors couverture horaire), `02_finalize_macro_edges.sql` conserve un repli SQL de secours sur `tt_transit_hub_s` :

$$tt_{\text{tc\_s}}(r_9) = \text{ROUND}\!\left(\min\!\left(tt_{\text{walk\_tram\_s}}(r_9) + 180 + \frac{d_{\text{auto\_m}}(r_9)}{6.5},\; tt_{\text{walk\_bus\_s}}(r_9) + 180 + \frac{d_{\text{auto\_m}}(r_9)}{4.8}\right)\right)$$

- **Métriques réelles post-Lot 12 sur Bruxelles (`36_probe_regional_macro_routes/reports/01_report_macro_routes_and_transit_probes.txt`)** :
  - **`4,904` parents `Res 9` sondés** dans `transit_hub_probes_res9.parquet` (`5` colonnes triées par `ORDER BY parent_res9 ASC`) ;
  - Temps médian TC réel GTFS Niveau `3` : **`med_transit = 1450.0 s`** ($24{,}2\text{ min}$, reflétant les vrais horaires et correspondances `STIB`/`TEC`/`De Lijn`/`SNCB`, et non plus la synthèse optimiste `946.0 s` de repli `HTTP 400` antérieure au Lot 12) ;
  - Temps médian automobile hors-pointe : **`med_auto = 265.0 s`** ($4{,}4\text{ min}$) ;
  - Ratio de compétitivité `tc_vs_car_ratio` : **médiane = `6.21`**, **minimum = `1.40`**, **maximum = `154.31`** (`PROBE_TRANSIT_VS_AUTO_HUB_RATIO` — statut **`OK`**).

---

## 5. Architecture Hybride `OM-C1..C3` : Cache Incrémental, Pré-Filtre Topologique Anti-Barrière Stage 35 & Quotas Découplés (`[REG-VAL-07]`, `[REG-VAL-09]`, `[REG-VAL-11]`, `[REG-VAL-12]`)

L'architecture hybride `OM-C1..C3` (détaillée dans le [Guide 24](docs/guides/24_referentiel_implementation_valhalla_3_5_et_gtfs.md)) combine trois optimisations complémentaires sans altérer la précision des 75 KPIs continus de Stage 38 :
1. **Cache incrémental Parquet `Res 11` (`OM-C1`, `use_valhalla_cache = True`)** : persistance de `edges_res11_cache.parquet` indexé par `(origin_res11, target_res11, mode)` et invalidé par empreinte cryptographique `compute_valhalla_graph_fingerprint()`, avec résolution delta par `ANTI JOIN` et negative caching `-1` (`0` requête HTTP sur cache chaud) ;
2. **Pré-filtre topologique anti-barrière `SEMI/LEFT JOIN` (`OM-C3`, `use_isochrones_prefilter = True`, `isochrone_prefilter_ring_k = 1`)** : via `core/utils/execution/exec_valhalla_isochrone_mask.py` (`apply_sparse_isochrone_prefilter`), les `~4,500` cellules `target_res9` uniques de `tmp_unique_target_anchors_res11` sont dilatées par `grid_disk(target_res9, 1)` (`expand_h3_grid_rings_to_flat_arrow_table`, zéro `UNNEST` `[GLOBAL-ARC-45]`) puis confrontées au masque offline `valhalla_isochrones_res9.parquet` **avant** le `ANTI JOIN` cache et le dispatch HTTP. Deux garde-fous sont appliqués : (a) repli sûr sans filtrage pour toute origine hors couverture `[REG-VAL-10]`, (b) continuité `transit <= 30m` pour `pedestrian` lorsque `tc_max_s > 900` `[REG-VAL-05]` ;
3. **Découplage des marges K-NN (`valhalla_fetch_margin_cap = 1`)** : Stage 52 étant désormais libéré de la censure K-NN via le masque `Res 9` (`K = ∞`), `knn_safety_margin` est ramené de `1 -> 0` sur `6` groupes (`16` tuples) dans `routing_tuples_cfg.csv` (`STRATUM_0_DISCRETE_POLE` : `86 (+15) = 101` sur les tuples, `35 (+6) = 41` sur les groupes, 100 % compatible cache chaud) et plafonné globalement par `LEAST(knn_safety_margin, {valhalla_fetch_margin_cap})` dans `01_unify_targets_and_blocks.sql`.
