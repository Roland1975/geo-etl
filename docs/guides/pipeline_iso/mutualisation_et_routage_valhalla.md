# docs/guides/pipeline_iso/mutualisation_et_routage_valhalla.md

# `INFRA 50` (`infra_build_routing_pillars`) & `INFRA 55` (`infra_build_transit_probes`) : Double Déduplication Anti-Shadowing, Mutualisation `(h3_res7, mode)`, Partitionnement `h3_res6_v3` & Consommation `0` HTTP en `ISO 37/38/52`

Ce guide détaille l'architecture de routage matriciel haute performance du moteur **GEO-ETL** au sein de la topologie **`4` DAGs / `29` étapes** (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS`), portée souverainement par le DAG `INFRA` en **`INFRA 50`** (`infra_build_routing_pillars`, `config/ini/infra_build_routing_pillars.ini`) et **`INFRA 55`** (`infra_build_transit_probes`, `config/ini/infra_build_transit_probes.ini`), stockée en partitions **`h3_res6_v3`** et consommée à **`0` appel HTTP Valhalla** par `ISO 37/38/52`. La baseline corridor commerciale certifiée est **`benelux_fr_de`** (`14 968 592` cellules `H3 Res 12` / `14.97M`, `2 682` tuiles `H3 Res 6`), validée en développement sur la double sentinelle canonique **`TEST_ONLY`** (**`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t`) ; les métriques Bruxelles (`ISO_20261123T082456` / `ISO_20261122T125530`) ci-dessous servent de référence historique d'étalonnage `TEST_ONLY` (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[REG-VAL-09]`, `[REG-VAL-10]`, `[REG-VAL-11]`, `[REG-VAL-12]`, `[GLOBAL-ARC-10]`, `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-39]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-50]`).

---

## 1. Unification `1NF` des Cibles & Court-Circuit Mathématique $d = 0$ (`core/sql/infra_build_routing_pillars/01_nms_fusion_and_sparse_p3.sql`)

### 1.1. Fusion des Cibles Overture V3 & GTFS (`INFRA 50`)
Le script `core/sql/infra_build_routing_pillars/01_nms_fusion_and_sparse_p3.sql` consolide les cibles préparées par `OVERTURE 60` (`targets_0d_overture_res11`, `ov_targets_1d_line_res11`, `ov_targets_2d_single_street`, `ov_targets_2d_multi_street`), les arrêts GTFS (`targets_0d_transit_res11`) et les pôles NMS (`elected_nms_poles_infra_res11`) sur les trois strates routées localement :
- `STRATUM_0_DISCRETE_POLE` (`LEVEL_0_DISCRETE`) ;
- `STRATUM_1_PROXIMITY_R11` (`2` tuples `NMS_POLE` : `nms_n1_retail_daily`, `nms_n1_transit_hub_surface`) ;
- `STRATUM_2_QUARTER_R10` (`3` tuples `NMS_POLE` : `nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`).

Chaque cible unifiée porte ses plafonds cinématiques extraits de `routing_tuples_cfg.csv` (`walk_max_s`, `bike_max_s`, `tc_max_s`, `auto_max_s`), son quota `knn_quota` et sa marge de sécurité `knn_safety_margin`.

### 1.2. Court-Circuit Mathématique $d = 0$ & Préparation Piétonne pour la Synthèse TC
Lorsqu'une origine `origin_res11` coïncide exactement avec l'hexagone `target_res11` d'une cible (`o.origin_res11 = u.target_res11`), la distance réseau à parcourir entre l'ancre d'origine et l'ancre de cible est mathématiquement nulle ($d = 0$, seul subsistant le décalage interne `Res 12 -> Res 11` ajouté en `ISO 37`).
- Les arêtes `travel_time_sec = 0`, `network_dist_m = 0` sont injectées directement en SQL dans `ISO 37` (`core/logic_backprop_tt_edges_res12.py`), tandis que `core/logic_infra_build_routing_pillars.py` (`INFRA 50`) court-circuite `if orig_id == tgt_id` sans émettre d'appel HTTP ;
- **Couplage Piéton $\to$ Transport en Commun (`walk_max_s > 0 OR tc_max_s > 0`)** : une cible routée en mode `transit` (`tc_max_s > 0`) est systématiquement marquée éligible au routage `pedestrian` (`elig_walk = MAX(CASE WHEN walk_max_s > 0 OR tc_max_s > 0 THEN 1 ELSE 0 END)`) afin que `INFRA 50` calcule la distance réseau $d_{\text{net}, 11}$ nécessaire à la synthèse vectorisée du mode `transit` en `ISO 37`.

---

## 2. Algorithme de Double Déduplication (`entity_id` puis `target_res11`), Élagage Euclidien Modal & Mutualisation K-NN (`[REG-VAL-07]`, `[REG-VAL-08]`, `[REG-VAL-09]`)

### 2.1. Les Deux Biais Critiques Éliminés par la Double Déduplication
Un algorithme K-NN naïf qui sélectionnerait les $K$ cellules `target_res11` les plus proches d'un bloc `block_res8` souffrirait de deux pathologies majeures :
1. **Auto-saturation multi-entrées d'un grand polygone (`2D_POLY`)** : un grand parc multi-rues (`lu_park__park` en tier `R3_ALL_AT_RES10`) possède jusqu'à 15 entrées `anchor_res11` autour de son périmètre. Sans déduplication préalable par `entity_id`, les $3 + 1 = 4$ places du quota `major_park` (`knn_quota = 3, knn_safety_margin = 1`) seraient intégralement consommées par 4 portes du **même parc**, aveuglant l'indicateur $tt_2$ (`tt2_park_walk_s`) et l'écart $\Delta(tt_3 - tt_1)$ (`delta_tt3_tt1_park_walk_s`) ;
2. **Effet d'éclipse (*Shadowing*) inter-catégories et inflation des quotas par tuple** : le groupe fonctionnel `edu_higher_university` fédère `6` tuples Overture/Bâtiments. Allouer `1 (+1) = 2` cibles séparément à chacun des 6 tuples interrogerait $12$ cibles universitaires redondantes par bloc au lieu des $2$ campus réellement les plus proches.

### 2.2. Cascade SQL K-NN & Élagage Euclidien Modal (`core/sql/infra_build_routing_pillars/01_nms_fusion_and_sparse_p3.sql`)
Le script `01_nms_fusion_and_sparse_p3.sql` résout ces biais sur grille entière `(gx, gy)` (`[GLOBAL-ARC-51]`) puis applique l'élagage euclidien modal (`[REG-VAL-09]`) avant tout appel HTTP Valhalla :
- **`INFRA 50` Sparse (`config/ini/infra_build_routing_pillars.ini`)** : `max_walk_euclid_m = 4500`, `max_bike_euclid_m = 5500`, `max_auto_euclid_m = 12000` (`pillars_memory_limit_gb = 44`, `h3_res6_wave_size = 64`, profil `infra_aggressive = 44GB`, `DROP TABLE IF EXISTS` inter-vagues) ;
- **`INFRA 50` Macro (`02_macro_hybrid_and_p3.sql`) & `INFRA 55` (`config/ini/infra_build_transit_probes.ini`)** : `max_walk_euclid_m = 5000`, `max_bike_euclid_m = 6000` (sans plafond euclidien en `auto` pour garantir la couverture régionale complète ; sondes `/route` hors `iso60` sur DuckDB fraîche `h3_res6_wave_size = 64`, `probes_memory_limit_gb = 16`, soit `16 GB`).

```sql
WITH best_ent_anchor AS (
    -- 1. Déduplication par entité physique : 1 seule entrée anchor_res11 (la plus proche du bloc) par entity_id
    -- Coordonnées métriques EPSG:3035 (reprojection OGC:CRS84 -> EPSG:3035 avec always_xy = true)
    SELECT
        bc.block_res8, u.quota_group_slug, u.entity_id, u.anchor_res11 AS target_res11,
        u.lat, u.lon, u.walk_max_s, u.bike_max_s, u.tc_max_s, u.auto_max_s, u.knn_quota, u.knn_safety_margin,
        ((bc.bx - u.x_3035)*(bc.bx - u.x_3035) + (bc.by - u.y_3035)*(bc.by - u.y_3035)) AS d2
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

### 2.3. Métriques Réelles Historiques Post-`OM-C3` sur Bruxelles (Étalonnage Équivalent `INFRA 50`)
1. **Gain de mutualisation par groupe fonctionnel (`Table 4`)** :
   - Sur l'ensemble des **`26` groupes de quotas actifs** (`21` `LEVEL_0_DISCRETE` + `2` `LEVEL_1_RES11_NMS` + `3` `LEVEL_2_RES10_NMS`, couvrant **`56` tuples** et **`14,565` entités qualifiées**), le découplage `OM-C3`/`OM-90` (`knn_safety_margin: 1 -> 0` sur `4` groupes / `10` tuples, avec maintien de la marge `1` sur `supermarket_anchor` et `edu_kindergarten_primary` pour préserver `tt2_*`) ramène le plafond théorique par bloc `h3_res8` de **`40 (+16) = 56`** à **`40 (+12) = 52` ancres maximum par bloc**.
2. **Impact par bloc `h3_res8` et débit Cache Chaud vs Froid (`Table 5`, référence historique)** :
   - Sur les **`859` blocs `h3_res8` de Bruxelles**, le run chaud historique (`ISO_20261122T180658`) s'exécute en **`7.48 s`** avec **`0` requête HTTP** (cache hit `100 %` après pré-filtre isochrone), contre **`338.79 s`** (`2,422` requêtes HTTP) en run froid Lot 12 (`ISO_20261122T125530`, accélération **`45.3x`**).
3. **Efficacité par mode cinématique (`Table 1` — Historique Post-`OM-C3` vs Lot 12 Froid)** :
   - **Historique Post-`OM-C3` (`ISO_20261122T180658`)** : **`8,905,909` arêtes retenues**, **`32.07 MB`** (`ZSTD`), **`7.48 s`** chaud (`0` req HTTP).
   - **Référence Lot 12 Froid (`ISO_20261122T125530`)** : **`10,300,270` arêtes retenues** (`auto: 3,988,114`, `bicycle: 3,212,646`, `pedestrian: 3,099,510`), **`35.66 MB`**, **`338.79 s`** (`2,422` req HTTP).

---

## 3. Mutualisation par Super-Blocs `(h3_res7, mode)`, Dual-Valhalla Least-In-Flight & Persistance `h3_res6_v3` (`[REG-VAL-09]`, `[REG-VAL-10]`)

1. **Mutualisation `(h3_res7, mode)`, Pas Dynamique `eff_src_step` & Filtrage `allowed_tgts` (`core/logic_infra_build_routing_pillars.py`)** :
   - Les blocs `h3_res8` frères partageant un même parent `h3_res7` sont regroupés par `(h3_res7, mode)` afin de saturer le budget matriciel par requête HTTP et réduire le surcoût réseau ;
   - Le pool HTTP exécute **`valhalla_io_workers = 28`** workers concurrents (`valhalla_timeout_sec = 45`) distribués en least-in-flight 50/50 sur **`valhalla_api_urls = ["http://valhalla:8002", "http://valhalla-2:8002"]`** (**`Dual-Valhalla 2x14`**, `VALHALLA_CONCURRENCY=14`, `mem_limit: 20g`, `MALLOC_ARENA_MAX=4`, `mjolnir.max_cache_size=2147483648`), avec des tuiles nominales **`valhalla_matrix_src_chunk = 40`** $\times$ **`valhalla_matrix_tgt_chunk = 60`** (`2 400` paires/requête), un pas dynamique **`eff_src_step <= 80`**, et un filtrage post-réponse **`allowed_tgts`** ;
   - **Invariant Valhalla `3.5.1` (`[REG-VAL-10]`)** : `/sources_to_targets` est strictement restreint à `pedestrian`, `bicycle` et `auto` (`service_limits.multimodal.max_matrix_location_pairs = 0`), et la stabilité du mode `bicycle` près des gares est garantie par le nettoyage post-compilation du bit `kBicycleAccess` (`0x4004`) sur les tuiles Niveau `3` ;
   - Conformément à **`[GLOBAL-ARC-39]`** (*Zero-Nested Threading*), aucun worker HTTP n'exécute DuckDB : les arêtes sont persistées par vague atomique dans `edges_res11_cache` (`h3_res6_v3`, `ROW_GROUP_SIZE = 100000` `[GLOBAL-ARC-43]`).
2. **Règle d'acceptation Post-Valhalla avec garantie K-NN (`ISO 37` `02_backprop_res12_edges.sql`)** :
   - Les partitions `edges_res11_cache` sont consommées à `0` HTTP en `ISO 37` (`backprop_tt_edges_res12`) où chaque arête est retenue si `is_short_circuit_d0 OR travel_time_sec <= tuple_mode_max_s OR slug_rk <= tuple_knn_quota`, garantissant qu'aucune origine périurbaine ne subit de `NULL` artificiel.

---

## 4. `INFRA 50` (Macro `Res 9`) & `INFRA 55` (`infra_build_transit_probes`) — Ancres Parentes `Res 9` & Sondes Multimodales GTFS Réelles

### 4.1. Échantillonnage des Parents `Res 9` & Sélection K-NN Régionale (`core/sql/infra_build_routing_pillars/02_macro_hybrid_and_p3.sql`)
Pour les équipements rares à rayonnement régional ou métropolitain (`is_macro_regional_target = true` ou `routing_stratum = 'STRATUM_3_CATCHMENT_R9'`), `INFRA 50` opère au grain **`parent_res9`** ($\sim 0{,}105\text{ km}^2$) :
1. **`tmp_macro_sampled_parents`** : élit une ancre représentative `origin_res11` par cellule `parent_res9` selon la cascade routable automobile (`primary`..`residential` > `living_street` > autres voiries motorisées > repli `PEDESTRIAN_ONLY` uniquement pour les cellules 100 % piétonnes, puis `TWOWAY` > `ONEWAY_*`, `is_true_intersection DESC`, `n_child_res12 DESC`, `origin_res11 ASC`).
2. **Sélection K-NN régionale sur les `7` catégories macro** : croise les parents `Res 9` avec les **`7` `macro_cat` régionaux** (`hospital`, `motorway_onramp`, `nms_n3_urban_core_hub`, `primary_road`, `secondary_road`, `sncb_rail`, `town_hall`), et matérialise les partitions `macro_edges_res9_cache` (`h3_res6_v3`, consommées à `0` HTTP en `ISO 37/38`).

### 4.2. Sondes Multimodales GTFS Réelles `/route` (`INFRA 55`, `core/logic_infra_build_transit_probes.py`, `[REG-VAL-06]`, `[REG-VAL-10]`)
Exécutée dans `INFRA 55` (`infra_build_transit_probes`, `config/ini/infra_build_transit_probes.ini`, `core/sql/infra_build_transit_probes/01_transit_probes_iso60.sql`) sur une connexion DuckDB fraîche (`h3_res6_wave_size = 64`, `probes_memory_limit_gb = 16`, `valhalla_io_workers = 28`, `valhalla_timeout_sec = 45`), `_probe_single_route_http()` (`core/mixins/infra_build_routing_pillars/mixin_infra_probes_and_manifest.py`) exécute pour chaque représentant `block_res8` hors `iso_transit(60m)` une sonde point-à-point `POST /route` en mode `auto` et **`multimodal`** (horaires GTFS Niveau `3`, `tt <= 7200s`, `ratio <= 50x`) vers le pôle `nms_n3_urban_core_hub` (ou `sncb_rail`), persiste `transit_probes_res9_cache` (`h3_res6_v3`) et publie atomiquement `infra_manifest.json`.

En cas de `HTTP 400` ponctuel (arrêt isolé hors couverture horaire), un repli SQL de secours sur `tt_transit_hub_s` est conservé :

$$tt_{\text{tc\_s}}(r_9) = \text{ROUND}\!\left(\min\!\left(tt_{\text{walk\_tram\_s}}(r_9) + 180 + \frac{d_{\text{auto\_m}}(r_9)}{6.5},\; tt_{\text{walk\_bus\_s}}(r_9) + 180 + \frac{d_{\text{auto\_m}}(r_9)}{4.8}\right)\right)$$

- **Métriques de référence historiques post-Lot 12 sur Bruxelles (`4,904` parents `Res 9`)** :
  - Temps médian TC réel GTFS Niveau `3` : **`med_transit = 1450.0 s`** ($24{,}2\text{ min}$) vs automobile **`med_auto = 265.0 s`** ($4{,}4\text{ min}$) ;
  - Ratio `tc_vs_car_ratio` : médiane `6.21`, min `1.40`, max `154.31` (`PROBE_TRANSIT_VS_AUTO_HUB_RATIO` — statut **`OK`**).

---

## 5. Architecture Hybride `infra_v3` & Partitionnement `h3_res6_v3` : Cache Incrémental Pushdown, Verrou `valhalla_cache_write_lock` & Consommation `0` HTTP (`[GLOBAL-ARC-14]`, `[REG-VAL-07]`, `[REG-VAL-09]`, `[REG-VAL-11]`, `[REG-VAL-12]`)

L'architecture `infra_v3` + `h3_res6_v3` (détaillée dans le [référentiel d'implémentation Valhalla 3.5 et GTFS](docs/guides/infra/referentiel_implementation_valhalla_3_5_et_gtfs.md)) combine quatre garanties complémentaires permettant au DAG `ISO` (`7` étapes) de s'exécuter avec **`0` appel HTTP Valhalla** (Dual-Valhalla arrêté via `make valhalla-stop` `[OPS-VALHALLA-MEM]`) :
1. **Cache incrémental Parquet partitionné `H3 Res 6` (`cache_layout = "h3_res6_v3"`, `[REG-VAL-11]`)** : persistance des `5` tables partitionnées (`shared_isochrones`, `transit_isochrones`, `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`) avec `hive_partitioning=false`, résolution delta par `ANTI JOIN` + negative caching `-1` (`0` requête HTTP sur cache chaud), et upsert atomique protégé par `valhalla_cache_write_lock` (`core/utils/execution/exec_infra_locks.py`) ;
2. **Contrat Fail-Fast ensembliste `INFRA -> ISO` (`verify_infra_preflight` & `verify_infra_v3_pillars_preflight`, `[GLOBAL-ARC-14]`)** : `core/utils/dag/infra_preflight_guard.py` et `core/utils/dag/infra_pillars_guard.py` vérifient `infra_manifest.json` (`infra_v3`), la concordance de la tri-empreinte (`tiles_hash`, `gtfs_bundle_hash`, `active_gtfs_profile`) et la couverture complète `required_h3_res6` sur les `5` tables `h3_res6_v3` ;
3. **Pré-filtre topologique anti-barrière partitionné `H3 Res 6` avec exemption `rk <= knn_quota` (`INFRA 50`)** : `01_nms_fusion_and_sparse_p3.sql` exempte tous les candidats `is_knn_core` (`rk <= knn_quota`) pour garantir l'anti-`NULL` `ISO 38` `[REG-VAL-07]` et confronte les candidats de marge aux partitions `h3_res6_v3` dilatées par `grid_disk(..., 1)` (`expand_h3_grid_rings_to_flat_arrow_table`, zéro `UNNEST` `[GLOBAL-ARC-45]`) ;
4. **Consommation directe `0` HTTP en `ISO 37/38/52`** : `resolve_infra_v3_table_expr()` (`core/utils/dag/infra_pillars_guard.py`) relie directement `ISO 37`, `ISO 38` et `ISO 52` aux partitions `h3_res6_v3` scopées au TOI actif.
