# docs/guides/17_mutualisation_et_routage_valhalla.md

# Guide 17 — Étapes `35` (`route_valhalla_sparse_res11`) & `36` (`probe_regional_macro_routes`) : Double Déduplication Anti-Shadowing, Mutualisation `(h3_res7, mode)`, Dual-Valhalla `/sources_to_targets` & Sondes Multimodales GTFS `Res 9`

Ce guide détaille l'architecture de routage matriciel haute performance du moteur **GEO-ETL** (`v1.62`, baseline validée `ISO_20261123T082456_2026-10-21.0_brussels_brussels` comparée au run froid Lot 12 `ISO_20261122T125530`) : le routage local épars au grain `H3 Res 11` en étape `35` (**`route_valhalla_sparse_res11`**) et le macro-routage régional au grain `H3 Res 9` couplé aux sondes multimodales GTFS `/route` en étape `36` (**`probe_regional_macro_routes`**) (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[REG-VAL-09]`, `[REG-VAL-10]`, `[REG-VAL-11]`, `[REG-VAL-12]`, `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-39]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-50]`).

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
- **Étape 35 (`iso_route_valhalla_sparse_res11.ini`)** : `max_walk_euclid_m = 4500`, `max_bike_euclid_m = 5500`, `max_auto_euclid_m = 12000` ;
- **Étape 36 (`iso_probe_regional_macro_routes.ini`)** : `max_walk_euclid_m = 5000`, `max_bike_euclid_m = 6000` (sans plafond euclidien en `auto` pour garantir la couverture régionale complète).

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
    -- 3. Sélection K-NN équitable plafonnée par quota_group_slug (K + LEAST(M, cap) entités/ancres distinctes garanties)
    SELECT * FROM dedup_grp_anchor
    QUALIFY ROW_NUMBER() OVER (PARTITION BY block_res8, quota_group_slug ORDER BY d2 ASC, target_res11 ASC) <= (knn_quota + LEAST(knn_safety_margin, {valhalla_fetch_margin_cap}))
)
-- 4. Mutualisation finale inter-groupes déterministe (FIRST ... ORDER BY entity_id ASC) avec élagage euclidien modal
SELECT
    block_res8, target_res11,
    FIRST(lat ORDER BY entity_id ASC)::DOUBLE AS lat,
    FIRST(lon ORDER BY entity_id ASC)::DOUBLE AS lon,
    MAX(CASE WHEN (walk_max_s > 0 OR tc_max_s > 0) AND d2 <= {max_walk_d2} THEN 1 ELSE 0 END)::INTEGER AS elig_walk,
    MAX(CASE WHEN bike_max_s > 0 AND d2 <= {max_bike_d2} THEN 1 ELSE 0 END)::INTEGER AS elig_bike,
    MAX(CASE WHEN auto_max_s > 0 AND d2 <= {max_auto_d2} THEN 1 ELSE 0 END)::INTEGER AS elig_auto
FROM knn_per_group
GROUP BY block_res8, target_res11;
```

### 2.3. Métriques Réelles Post-`OM-C3` sur Bruxelles (`35_route_valhalla_sparse_res11/reports/01_report_valhalla_sparse_and_shortcircuits.txt`)
1. **Gain de mutualisation par groupe fonctionnel (`Table 4`)** :
   - Sur l'ensemble des **`26` groupes de quotas actifs** (`21` `LEVEL_0_DISCRETE` + `2` `LEVEL_1_RES11_NMS` + `3` `LEVEL_2_RES10_NMS`, couvrant **`56` tuples** et **`14,565` entités qualifiées**), le découplage `OM-C3`/`OM-90` (`knn_safety_margin: 1 -> 0` sur `4` groupes / `10` tuples, avec maintien de la marge `1` sur `supermarket_anchor` et `edu_kindergarten_primary` pour préserver `tt2_*`) ramène le plafond théorique par bloc `h3_res8` de **`40 (+16) = 56`** à **`40 (+12) = 52` ancres maximum par bloc** (`86 (+21) = 107` sur les `51` tuples `STRATUM_0`, `35 (+8) = 43` sur les `21` groupes discrets).
2. **Impact par bloc `h3_res8` et débit Cache Chaud vs Froid (`Table 5`)** :
   - Sur les **`859` blocs `h3_res8` de Bruxelles**, le run chaud post-`OM-C3` (`ISO_20261122T180658`) s'exécute en **`7.48 s`** avec **`0` requête HTTP** (cache hit `100 %` sur `edges_res11_cache.parquet` après pré-filtre isochrone `Res 9` `ring_k = 1`), contre **`338.79 s`** (`2,422` requêtes HTTP) en run froid Lot 12 (`ISO_20261122T125530`, accélération **`45.3x`**).
3. **Efficacité par mode cinématique (`Table 1` — Post-`OM-C3` vs Lot 12 Froid)** :
   - **Post-`OM-C3` (`ISO_20261122T180658`)** : `sparse_edges_res11.parquet` = **`8,905,909` arêtes retenues**, **`32.07 MB`** (`ZSTD`), **`7.48 s`** chaud (`0` req HTTP), avec taux de rejet post-Valhalla divisé jusqu'à **`-57.1 %`** en piéton grâce au pré-filtre topologique anti-barrière `Res 9`.
   - **Référence Lot 12 Froid (`ISO_20261122T125530`, pré-cache / pré-filtre)** : **`10,300,270` arêtes retenues** (`auto: 3,988,114`, `bicycle: 3,212,646`, `pedestrian: 3,099,510`), **`35.66 MB`**, **`338.79 s`** (`2,422` req HTTP, `9.50%` rejet global).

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
1. **`tmp_macro_sampled_parents`** : élit une ancre représentative `origin_res11` par cellule `parent_res9` selon la cascade routable automobile (`primary`/`secondary`/`tertiary`/`residential` > `living_street` > autres voiries motorisées > repli `PEDESTRIAN_ONLY` uniquement pour les cellules 100 % piétonnes, puis `TWOWAY` > `ONEWAY_FWD`/`ONEWAY_REV`, `is_true_intersection DESC`, `n_child_res12 DESC`, `origin_res11 ASC`, avec drapeau `is_auto_routable` utilisé aussi pour le choix `is_auto_routable DESC` du représentant `/route` par `block_res8`). À Bruxelles, les `266,702` aimants `Res 12` (`92,193` ancres `Res 11`) sont représentés par **`4,904` parents `Res 9`** (compression **`54.38x`**) ;
2. **Sélection K-NN régionale sur les `7` catégories macro** : croise les `4,904` parents `Res 9` avec les **`7` `macro_cat` régionaux** (`hospital`, `motorway_onramp`, `nms_n3_urban_core_hub`, `primary_road`, `secondary_road`, `sncb_rail`, `town_hall`), avec élagage euclidien doux en `walk`/`bike` (`max_walk_euclid_m = 5000`, `max_bike_euclid_m = 6000`), mutualisation `(h3_res7, mode)` et flush `chunk_flush_min_rows = 100000` pour matérialiser **`macro_edges_res9.parquet`** (**`205,699` arêtes régionales** post-`OM-C3`, **`210,603` lignes totales** sur l'étape `36` incluant les `4,904` sondes, durée totale Stage `36` chaud : **`1.36 s`** avec `0` requête HTTP vs **`25.22 s`** / `210,685` arêtes en run froid Lot 12, accélération **`18.5x`**).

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

## 5. Architecture Hybride `infra_v3` & Partitionnement `h3_res6_v1` : Cache Incrémental Pushdown, Verrou `valhalla_cache_write_lock`, Pré-Filtre Partitionné & Quotas Découplés (`[GLOBAL-ARC-14]`, `[REG-VAL-07]`, `[REG-VAL-09]`, `[REG-VAL-11]`, `[REG-VAL-12]`)

L'architecture hybride `v1.62` (détaillée dans le [Guide 24](docs/guides/24_referentiel_implementation_valhalla_3_5_et_gtfs.md)) combine quatre garanties complémentaires sans altérer la précision des 75 KPIs continus de Stage 38 (`20/20` étapes OK, `DEAD_ZERO_COL = 0`) :
1. **Cache incrémental Parquet partitionné `H3 Res 6` (`cache_layout = "h3_res6_v1"`, `use_valhalla_cache = True`, `[REG-VAL-11]`)** : persistance sous **`data/infra/valhalla_cache/<tiles_hash>/`** (`edges_res11_cache/h3_res6=<hex>.parquet`, `macro_edges_res9_cache/h3_res6=<hex>.parquet`, `cache_manifest.json`) et sous **`profiles/<profile_id>/`** (`transit_probes_res9_cache/h3_res6=<hex>.parquet`, `valhalla_isochrones_res9/h3_res6=<hex>.parquet`, `profile_cache_manifest.json`), indexée par la tri-empreinte déterministe `infra_v3`. Les lecteurs (`exec_valhalla_cache_sql.py`, `exec_valhalla_probe_cache.py`) appliquent un **pushdown `touched_h3_res6`** (`read_parquet([...], hive_partitioning=false)`, zéro colonne virtuelle `h3_res6`), une résolution delta par `ANTI JOIN` avec negative caching `-1` (`0` requête HTTP sur cache chaud), et un **upsert atomique sélectif par partition** protégé par **`valhalla_cache_write_lock`** (`core/utils/execution/exec_infra_locks.py`) laissant le `mtime` intact sur toutes les partitions non touchées ;
2. **Contrat Fail-Fast ensembliste `INFRA -> ISO` (`verify_infra_preflight`, `[GLOBAL-ARC-14]`)** : avant l'exécution du DAG `ISO`, `core/utils/dag/infra_preflight_guard.py` vérifie `data/infra/manifests/infra_manifest.json` (`infra_v3`), la concordance de la tri-empreinte (`tiles_hash`, `gtfs_bundle_hash`, `active_gtfs_profile`) avec `data/infra/valhalla_tiles/active`, la présence des artefacts et la couverture ensembliste exacte **`required_h3_res6 = p6(r8) U p6(r9)`** du TOI actif. Dans `core/utils/execution/exec_valhalla_isochrone_mask.py`, tout manque de couverture lève une erreur Fail-Fast `[GLOBAL-ARC-14]` (opt-out INI explicite `use_isochrones_prefilter = False` / `use_isochrones_res9_mask = False` requis) ;
3. **Pré-filtre topologique anti-barrière partitionné `H3 Res 6` avec exemption `rk <= knn_quota` (`use_isochrones_prefilter = True`, `isochrone_prefilter_ring_k = 1`)** : `01_unify_targets_and_blocks.sql` projette les drapeaux booléens modaux `is_knn_core_walk`, `is_knn_core_bike`, `is_knn_core_auto` (`rk <= knn_quota`). Via `apply_sparse_isochrone_prefilter`, **tous les candidats prioritaires (`is_knn_core = TRUE`, `rk <= knn_quota`) sont exemptés sans jointure sur l'isochrone** afin de garantir l'anti-`NULL` Stage 38 `[REG-VAL-07]`. Seuls les candidats de marge (`rk > knn_quota`) sont confrontés aux partitions `touched_h3_res6` du masque offline `profiles/<profile_id>/valhalla_isochrones_res9/h3_res6=<hex>.parquet` (`hive_partitioning=false`) dilaté par `grid_disk(target_res9, 1)` (`expand_h3_grid_rings_to_flat_arrow_table`, zéro `UNNEST` `[GLOBAL-ARC-45]`) **avant** le `ANTI JOIN` cache et le dispatch HTTP, avec continuité `transit <= 30m` pour `pedestrian` lorsque `tc_max_s > 900` `[REG-VAL-05]` ;
4. **Découplage des marges K-NN (`valhalla_fetch_margin_cap = 1`)** : Stage 52 étant libéré de la censure K-NN via le masque `Res 9` (`K = ∞`), `knn_safety_margin` est ramené de `1 -> 0` sur `4` groupes (`10` tuples) dans `routing_tuples_cfg.csv` (`STRATUM_0_DISCRETE_POLE` : `86 (+21) = 107` sur les tuples, `35 (+8) = 43` sur les groupes, `40 (+12) = 52` incluant `NMS_POLE`, 100 % compatible cache chaud) et plafonné globalement par `LEAST(knn_safety_margin, {valhalla_fetch_margin_cap})` dans `01_unify_targets_and_blocks.sql`.
