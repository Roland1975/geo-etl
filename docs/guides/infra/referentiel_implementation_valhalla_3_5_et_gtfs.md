# docs/guides/infra/referentiel_implementation_valhalla_3_5_et_gtfs.md

# Référentiel d'Implémentation Valhalla 3.5.1, GTFS Multi-Opérateurs, DAG INFRA (`infra_v3`) & Précision Spatiale H3

Ce vade-mecum technique et opérationnel formalise les invariants internes de **Valhalla `3.5.1`**, de son intégration **GTFS multi-opérateurs multi-versions** (`13` opérateurs `BE/LU/FR/NL/DE`), de son orchestration souveraine par le **DAG `INFRA`** (**`infra_v3`**, `9` étapes `00..55`, cache partitionné `h3_res6_v3`, tri-empreinte `gtfs_bundle_hash` / `tiles_hash` / `profile_id`, cycle de vie révocable `make infra-promote` / `make infra-rollback`), de son contrat d'API HTTP et de sa précision spatiale sur grille **H3 (`Res 7..12`)** (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-52]`, `[REG-GEN-DAT-01]`, `[REG-GTFS-01]`, `[REG-VAL-05]` à `[REG-VAL-12]`, `[TOOL-DEVEX-17]`). Toute validation pipeline `INFRA`/`ISO` s'appuie sur la **double sentinelle canonique** `brussels_ring2_res6` (`82` tuiles `H3 Res 6`) + `westhoek_rural_ring1_res6` (`60` tuiles `H3 Res 6`, total `142` tuiles, `0` chevauchement).

---

## 1. Topologie Interne Valhalla `3.5.1`, Arborescence `infra_v3` & Découplage `tiles_hash` vs `profile_id` (`[REG-VAL-10]`, `[REG-VAL-11]`, `[GLOBAL-ARC-52]`)

### 1.1. Hiérarchie des 4 Niveaux de Tuiles dans `data/infra/valhalla_tiles/active/valhalla_tiles.tar`
Pour l'extrait belge (`data/in/osm/2026-09-09/belgium.osm.pbf` en lecture seule `:ro` + flux patchés `data/infra/gtfs_patched/<gtfs_bundle_hash>/`), l'archive `/custom_files/valhalla_tiles.tar` (montée en `:ro` depuis le symlink atomique `data/infra/valhalla_tiles/active -> <tiles_hash>`) embarque exactement **`225` tuiles `.gph`** réparties en 4 niveaux hiérarchiques :

| Niveau Valhalla | Dossier dans `.tar` | Contenu Routable | Volumétrie Belgique | Rôle dans GEO-ETL |
| :---: | :--- | :--- | :---: | :--- |
| **Niveau `0`** | `0/000/.../*.gph` | Autoroutes & corridors rapides (`highway`) | Inclus dans les `138` tuiles routières | Macro-routage régional (`INFRA 50` `infra_build_routing_pillars`) et longs trajets `auto` |
| **Niveau `1`** | `1/000/.../*.gph` | Artères principales & secondaires (`arterial`) | Inclus dans les `138` tuiles routières | Routage inter-communal `auto` / `bicycle` |
| **Niveau `2`** | `2/000/.../*.gph` | Voirie locale, rues résidentielles & trottoirs (`local`) | **`138` tuiles routières** (`0..2` cumulés) | Ancrage des origines/cibles `Res 11` (`INFRA 50` `infra_build_routing_pillars`) et point d'accroche piéton vers le Niveau `3` |
| **Niveau `3`** | `3/000/.../*.gph` | Graphe horaire GTFS (`13` opérateurs `BE/LU/FR/NL/DE`) | **`87` tuiles transit** | Sondes `POST /route` `multimodal` (`INFRA 55` `infra_build_transit_probes`) et isochrones GTFS offline (`INFRA 45` `infra_build_transit_isochrones`, `profiles/<profile_id>__<gtfs_bundle_hash>/transit_isochrones/`) |

- **Pont Niveau `2` $\leftrightarrow$ Niveau `3`** : la liaison entre la voirie piétonne (Niveau `2`) et les quais/arrêts GTFS (Niveau `3`) repose sur **`512 663` arêtes `kTransitConnection`** créées exclusivement lors de la compilation `INFRA 20` par `TransitBuilder::Build`.

### 1.2. Arborescence `data/infra/` (`infra_v3` + `h3_res6_v3`), Règles `complete`/`partial` & Hiérarchie des Verrous
- **Empreinte `infra_v3` Mono-PBF vs Multi-PBF (`config/csv/osm_sources_cfg.csv`, `core/utils/execution/exec_valhalla_cache.py`)** : pour un bundle mono-PBF (`be_national` ou `benelux_fr_de__osm` préparé, `1` ligne active), le manifeste d'empreinte sérialise la clé `osm_pbf` (**zéro appel `osmium`**). Pour un bundle multi-PBF (`>= 2` lignes actives, ex. `be_lu_crossborder`), il sérialise la liste `osm_pbfs` triée par `(merge_order, osm_source_id)` (taille + `sample_sha256`, zéro `path` / zéro `mtime`), et `INFRA 20` (`core/logic_infra_build_valhalla_graph.py`) exécute une fusion idempotente `osmium merge --overwrite` + sidecar `.sha256` atomique sous `data/infra/osm_merged/<osm_release>/<osm_bundle_id>.osm.pbf` (avec fallback DooD `debian:bookworm-slim` si le binaire `osmium` est absent du conteneur `geo-etl`).
- **Halo Transfrontalier (`compute_halo_bbox`) & Profils `benelux_fr_de__gtfs_{peak,offpeak}`** : `INFRA 40/45` (`core/logic_infra_build_isochrones_res9.py`, `core/logic_infra_build_transit_isochrones.py`) et `verify_infra_preflight()` (`core/utils/dag/infra_preflight_guard.py`) calculent les tuiles `H3 Res 6` requises sur `compute_halo_bbox(toi_bbox, halo_buffer_km)`. Voir [Activation Multi-Pays Transfrontalière](docs/guides/infra/activation_multi_pays_transfrontaliere.md).
- **Workflow multi-versions (`core/utils/execution/exec_gtfs_catalog.py`)** : chaque opérateur de `config/csv/gtfs_sources_cfg.csv` (`19` colonnes, parmi les `28` CSV SSOT) est résolu depuis le Data Lake Silver `global.infra_prepared_dir` (`gtfs_normalized/`) via `operator_release_tag` (ou bascule explicitement vers `fallback_release_tag` avec `used_fallback=True` si le contrôle qualité échoue). L'empreinte `gtfs_bundle_hash` agrège les SHA-256 réels des feeds résolus (cache mémoire module-level `compute_feed_sha256`), le polygone `prune_polygon_scope` et la fenêtre `stop_times_window` — **sans `transit_reference_time`**.
- **Partitionnement spatial `cache_layout = "h3_res6_v3"` (`core/utils/execution/exec_valhalla_h3_partitions.py`)** : découple l'empreinte routière `osm_graph_hash` du profil horaire GTFS sur **`5` tables partitionnées + `2` snapshots `infra_targets`**. Les caches routiers non-transit (`shared_isochrones/`, `shared_routing/edges_res11_cache/`, `shared_routing/macro_edges_res9_cache/`) sont mutualisés sous `data/infra/valhalla_cache/<osm_bundle_id>__<osm_graph_hash>/`, tandis que les artefacts horaires (`transit_isochrones/`, `transit_probes_res9_cache/`, `infra_targets/`, `profile_cache_manifest.json`) sont isolés sous `data/infra/valhalla_cache/<osm_bundle_id>__<osm_graph_hash>/profiles/<profile_id>__<gtfs_bundle_hash>/`. Toutes les lectures DuckDB imposent **`hive_partitioning=false`** (zéro colonne virtuelle `h3_res6`, préservation des contrats Parquet stricts).
- **Règles `complete` vs `partial` des tuiles isochrones (`INFRA 40/45` & `make infra-migrate to_h3_res6=1` / `to_h3_res6_v2=1`)** : chaque tuile `h3_res6` couvre les origines multi-résolutions (`allowed_origin_res = [7, 8, 9, 10]`, `build_h3_res6_tile_origins()`). Une tuile intégralement calculée est marquée **`status = "complete"`** (réutilisable par tout TOI ultérieur) ; une tuile partiellement couverte est marquée **`status = "partial"`** avec **`covered_tois = [...]`** (re-complétée incrémentalement lors de l'élargissement vers un TOI plus large).
- **Hiérarchie stricte des verrous POSIX (`core/utils/execution/exec_infra_locks.py`, zéro deadlock)** : toute opération administrative mutatrice (`make infra-cache-purge`, `make infra-migrate to_h3_res6=1`, `make infra-migrate to_h3_res6_v2=1`, `rollback`) acquiert toujours **`infra_swap_lock(..., exclusive=True)` AVANT `valhalla_cache_write_lock(cache_dir)`**.
- **Cycle de vie révocable (`tools/mixins/build_transit_baseline/mixin_infra_lifecycle.py`)** : chaque exécution `INFRA 55`, `make infra-promote` ou `make infra-migrate` écrit un snapshot immuable dans `data/infra/manifests/revisions/REV_*.json`, met à jour `data/infra/manifests/profiles/<profile_id>.json` et bascule atomiquement `data/infra/manifests/infra_manifest.json` (`revision_id` / `previous_revision_id`). Pour deux profils intra-journée partageant le même `tiles_hash`, **`make infra-promote` et `make infra-rollback` s'exécutent en $O(1)$ avec `docker_recreated=False` (`0` redémarrage Docker)**.

```text
make infra-activate stages="0-55" toi=brussels_ring2_res6 profile=benelux_fr_de__gtfs_peak && make infra
  │
  ├─► [INFRA 00] infra_audit_drop (core/logic_infra_audit_drop.py)
  │                └─► audit READ_ONLY du drop brut, profils, dry-run hashes & plan Crescendo
  │
  ├─► [INFRA 05] infra_prep_gtfs (core/logic_infra_prep_gtfs.py)
  │                └─► data/infra/gtfs_patched/<gtfs_bundle_hash>/ (catalogue multi-versions + élagage + patch calendrier)
  │
  ├─► [INFRA 10] infra_build_transit_baseline (core/logic_infra_build_transit_baseline.py)
  │                └─► data/infra/transit_baseline/<gtfs_bundle_hash>/*.parquet (ZSTD + contrat YAML)
  │
  ├─► [INFRA 20] infra_build_valhalla_graph (core/logic_infra_build_valhalla_graph.py, UID 1000:1000)
  │                ├─► [20.1_config_support] valhalla_build_config + valhalla_build_admins + valhalla_build_timezones
  │                ├─► [20.2_ingest_convert_transit] valhalla_ingest_transit + valhalla_convert_transit (AVANT build_tiles !)
  │                ├─► [20.3_build_tiles] Patch /tmp/vbt (-4789) + /tmp/vbt + nettoyage 0x4004 (630 055 arêtes)
  │                └─► [20.4_build_tar] valhalla_build_extract -> data/infra/valhalla_tiles/<tiles_hash>/valhalla_tiles.tar
  │
  ├─► [INFRA 30] infra_swap_and_healthcheck (core/logic_infra_swap_and_healthcheck.py)
  │                └─► fcntl.flock exclusif -> symlink atomique active -> <tiles_hash> -> sondes multimodales (rollback auto si échec)
  │
  ├─► [INFRA 40] infra_build_isochrones_res9 (core/logic_infra_build_isochrones_res9.py)
  │                └─► data/infra/valhalla_cache/<osm_bundle_id>__<osm_graph_hash>/shared_isochrones/ (h3_res6_v3)
  │
  ├─► [INFRA 45] infra_build_transit_isochrones (core/logic_infra_build_transit_isochrones.py)
  │                └─► .../profiles/<profile_id>__<gtfs_bundle_hash>/transit_isochrones/ (h3_res6_v3)
  │
  ├─► [INFRA 50] infra_build_routing_pillars (core/logic_infra_build_routing_pillars.py)
  │                └─► .../shared_routing/{edges_res11_cache,macro_edges_res9_cache}/ + infra_targets/ (h3_res6_v3)
  │
  └─► [INFRA 55] infra_build_transit_probes (core/logic_infra_build_transit_probes.py)
                   ├─► .../profiles/<profile_id>__<gtfs_bundle_hash>/transit_probes_res9_cache/ (h3_res6_v3)
                   └─► publication atomique manifests/{revisions/REV_*.json, profiles/<profile_id>.json, infra_manifest.json}
```

### 1.3. Les Deux Invariants Binaires Critiques de Valhalla `3.5.1` (`[REG-VAL-10]`)
1. **Invariant 1 — Neutralisation du `SIGSEGV` (`exit 139`) dans `TransitBuilder::Build`** :
   - **Cause exacte** : lorsqu'un arrêt GTFS transfrontalier ou isolé (`stib`, `tec`, `delijn` ou `sncb`) se trouve à **`> 500 m`** de toute arête piétonne OSM de Niveau `2`, Valhalla `3.5.1` émet le log `WARN` `Could not find connection point for in/egress` puis déréférence un pointeur nul dans `TransitBuilder::Build` (`SIGSEGV`, `exit 139`) ;
   - **Contournement chirurgical dans `INFRA 20` (`core/logic_infra_build_valhalla_graph.py`)** : le conteneur éphémère (UID `1000:1000`) copie `/usr/local/bin/valhalla_build_tiles` vers `/tmp/vbt`, patche 4 octets à l'**offset `2705487`** avec un saut relatif signé `<i` de **`-4789`**, puis exécute `/tmp/vbt`.
2. **Invariant 2 — Nettoyage du masque `kBicycleAccess` (`0x4004`) sur les arêtes de transit** :
   - **Cause exacte** : après liaison Niveau `2` $\leftrightarrow$ `3`, certaines arêtes de transit conservent les bits d'accès vélo (`0x4004`). En `costing = "bicycle"`, `loki::Search` peut alors accrocher une origine/cible sur une arête de transit (`opp_index = 127`), corrompant les calculs matriciels près des gares ;
   - **Contournement post-compilation dans `INFRA 20`** : un post-traitement Python efface le masque **`0x4004`** sur les **`630 055` arêtes** Niveau `3` avant `valhalla_build_extract`.

---

## 2. Contrat des Endpoints HTTP (`/sources_to_targets`, `/route`, `/isochrone`, `/transit_available`) (`[REG-VAL-06]`, `[REG-VAL-09]`, `[REG-VAL-10]`)

### 2.1. Tableau Synthétique des 4 Endpoints et Limites `valhalla.json`

| Endpoint HTTP | Modes Supportés | Usage GEO-ETL | Limites Critiques `valhalla.json` (`3.5.1`) |
| :--- | :--- | :--- | :--- |
| **`POST /sources_to_targets`** | `pedestrian`, `bicycle`, `auto` (**jamais `multimodal`**) | Matrices creuses `Res 11` et macro `Res 9` (`INFRA 50` `infra_build_routing_pillars`, `0` HTTP en `ISO`) | **`service_limits.multimodal.max_matrix_location_pairs = 0`**. En `auto`/`bicycle`/`pedestrian`, découpé en chunks `40 x 60` (jusqu'à `2 400` paires via `eff_src_step <= 80`). |
| **`POST /route`** | `pedestrian`, `bicycle`, `auto`, **`multimodal`** | Sondes régionales `transit_probes_res9_cache` (`INFRA 55` `infra_build_transit_probes`), `INFRA 30`, `make infra-check` & `make infra-promote` | Exige `date_time = {"type": 1, "value": "<transit_reference_date>T<transit_reference_time>"}` résolu dynamiquement depuis `gtfs_profiles_cfg.csv`. |
| **`POST /isochrone`** | `pedestrian`, `bicycle`, `auto`, **`multimodal`** | Étapes `INFRA 40` (`shared_isochrones`) & `INFRA 45` (`transit_isochrones`) consommées à `0` HTTP par `ISO 52` | **`service_limits.isochrone.max_contours = 4`** : bundling natif de contours en **`1` seule requête HTTP**. |
| **`POST /transit_available`** | Sondage spatial GTFS | Garde-fou bloquant `INFRA 30`, `make infra-check` & `make infra-promote` (`[REG-VAL-06]`) | Paramètres `locations: [{"lat": 50.8456, "lon": 4.3571, "radius": 5000}]` ; doit retourner `istransit: true` sur `valhalla` et `valhalla-2`. |

### 2.2. Détection du Comportement Dégradé Silencieux de `/isochrone` `multimodal`
Contrairement à `/route` `multimodal` qui lève explicitement `HTTP 400`, **`POST /isochrone` en `costing = "multimodal"` échoue silencieusement en retombant en mode piéton pur** :

| État du Graphe GTFS Niveau `3` | Isochrone `45 min` depuis Bruxelles-Central (`50.8456, 4.3571`) | Surface Couverte (`H3 Res 9`) | Diagnostic |
| :--- | :---: | :---: | :--- |
| **Déconnecté / absent** (repli piéton silencieux) | **`214` cellules `H3 Res 9`** | $\approx 22{,}5\text{ km}^2$ | **ANOMALIE** (facteur **`10x`** inférieur au nominal) |
| **Nominal (`225` tuiles, `512 663` `kTransitConnection`)** | **`2 134` cellules `H3 Res 9`** | $\approx 224{,}7\text{ km}^2$ | **OK** (`STIB` + `SNCB` + `TEC` + `De Lijn` actifs) |

### 2.3. Paramètres de Requêtage Dual-Valhalla & Référentiels CSV/INI (`config/csv/`, `config/ini/`)
- **Référentiels métier CSV 1NF (`28` CSV SSOT au total, dont les tables INFRA/Valhalla)** : `config/csv/osm_sources_cfg.csv` (`9` cols), `config/csv/gtfs_sources_cfg.csv` (`19` cols), `config/csv/gtfs_route_types_cfg.csv` (`8` cols), `config/csv/valhalla_routing_profiles_cfg.csv` (`17` cols), `config/csv/gtfs_prune_polygons_cfg.csv` (`7` cols), `config/csv/gtfs_profiles_cfg.csv` (`13` cols, sélecteur unique `global.active_gtfs_profile`) ;
- **Instances Dual-Valhalla `2x14` Round-Robin & santé (`docker-compose.yml`)** : `valhalla_api_urls = ["http://valhalla:8002", "http://valhalla-2:8002"]` (`INFRA 40/45/50/55`), `mem_limit: 20g`, `VALHALLA_CONCURRENCY=14`, `MALLOC_ARENA_MAX=4`, `mjolnir.max_cache_size=2147483648` (`2 GiB`), `thor.clear_reserved_memory=true`, et sondes `global.valhalla_health_*` (`INFRA 30` / `make infra-check` / `make infra-promote`) ;
- **Concurrence, vagues, mémoire & TTL (`infra_build_{routing_pillars,transit_probes}.ini`, `global_routing_cube.ini`)** : `valhalla_io_workers = 28`, `valhalla_timeout_sec = 45`, `h3_res6_wave_size = 64`, `pillars_memory_limit_gb = 44` (`INFRA 50`), `probes_memory_limit_gb = 16` (`INFRA 55`), `valhalla_matrix_src_chunk = 40`, `valhalla_matrix_tgt_chunk = 60`, `global.valhalla_max_inflight_multiplier = 4`, `global.valhalla_coalesce_parent_h3_res = 7`, `global.valhalla_cache_schema_version = "cache_v1"`, `global.valhalla_cache_ttl_days = 0`, `global.valhalla_negative_cache_error_codes = [171, 442]`, `global.valhalla_max_stored_tt_sec = 32000` ;
- **Garde-fous isochrones offline (`INFRA 40/45`, `global_routing_cube.ini`)** : `valhalla_isochrone_http_workers = 28`, `valhalla_isochrone_polyfill_workers = 12`, `valhalla_isochrone_tile_pipeline = 10`, `global.valhalla_isochrone_max_contours = 4`, `global.valhalla_isochrone_allowed_origin_res = [7, 8, 9, 10]`, `global.valhalla_isochrone_allowed_target_res = [8, 9, 10]`, `global.valhalla_isochrone_target_res = 9`, `global.valhalla_isochrone_min_coverage_ratio = 0.5`, `global.valhalla_isochrone_min_transit_vs_ped_ratio = 1.0`.

---

## 3. Précision Spatiale H3 (`Res 8..12`), Offsets Euclidiens & Règles Directionnelles (`[REG-VAL-05]`, `[REG-VAL-07]`, `[REG-VAL-09]`)

### 3.1. Erreur d'Offset Radial par Résolution H3 et Justification Architecturale

| Résolution H3 | Longueur d'Arête Moyenne | Erreur d'Offset Radial Typique | Rôle Architectural GEO-ETL |
| :---: | :---: | :---: | :--- |
| **`H3 Res 12`** | $\approx 9\text{ m}$ | $\approx 5\text{ m}$ | Grain atomique des aimants habitables (`road_magnets_res12`, `res12_tt_edges`, `res12_tt_matrix`, `wide_feature_*_res12`). |
| **`H3 Res 11`** | $\approx 25\text{ m}$ | **$\approx 15\text{ m}$** (médiane mesurée Bruxelles : **`14.43 m`**, `P90 = 21.19 m`, `Max = 54.14 m`) | Grain optimal du routage matriciel local (`OVERTURE 58` / `INFRA 50`) : compression `2.89x` (`266,702` $\to$ `92,193` origines). |
| **`H3 Res 9`** | $\approx 174\text{ m}$ | **$\approx 116\text{ m}$** | Grain du macro-routage régional (`INFRA 50/55`, compression `54.38x`) et des isochrones offline (`INFRA 40/45`). |
| **`H3 Res 8`** | $\approx 461\text{ m}$ | **$\approx 306\text{ m}$** | Grain de découpage des blocs K-NN (`859` blocs à Bruxelles) et de déduplication régionale des sondes `/route` (`INFRA 55`). |

### 3.2. Règles Exactes d'Application de `ONEWAY` (`oneway_detour_factor = 1.35`)
1. **`OVERTURE` Stage `58` (`overture_build_habitable_origins`, `core/sql/overture_build_habitable_origins/01_ov_habitable_origins.sql`)** : `d_orig_offset_m` est une **distance euclidienne pure (`1.0x`)** en `EPSG:3035` entre `origin_res12` et `origin_res11` ;
2. **`ISO` Stage `37` (`backprop_tt_edges_res12`, `core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql`)** : `oneway_detour_factor = 1.35` est appliqué **exclusivement à `e.mode = 'auto'`** sous le prédicat `COALESCE(om.flow_direction, 'TWOWAY') IN ('ONEWAY_FWD', 'ONEWAY_REV')`, et **uniquement sur `om.d_orig_offset_m`** ;
3. **`ISO` Stage `38` (`compute_tt_matrix_res12`)** : `dist_to_parent_anchor_m` demeure en distance euclidienne pure (`1.0x`).

### 3.3. Garde-Fous Anti-Faux Négatifs
- **Anneau tampon spatial `grid_disk(..., 1)`** : autour des cellules frontières et polygones `2D_POLY`, élimine les effets de bord ;
- **Disjonction K-NN `OR slug_rk <= tuple_knn_quota`** : en `INFRA 50` et `ISO 37`, garantit la survie des `K` cibles les plus proches en périurbain ;
- **Repli régional `macro_edges_res9_cache` (`INFRA 50`) & synthèse SQL de secours `tt_transit_hub_s` (`INFRA 55`)** : résilience sur `HTTP 400` ponctuel `/route` `multimodal`.

---

## 4. Checklist & Commandes de Diagnostic Rapide `infra_v3` (`[REG-VAL-06]`, `[REG-VAL-10]`, `[REG-VAL-11]`, `[GLOBAL-ARC-52]`)

### 4.1. Séquence de Vérification Opérationnelle `infra_v3`
```bash
# 1. État synthétique infra_v3 (tri-empreinte, revision_id, previous_revision_id, Parquets) & contrôle bloquant
make infra-status
make infra-check

# 2. Inventaire de l'archive active valhalla_tiles.tar (attendu : 225 tuiles = 138 L0..2 + 87 L3)
tar -tf data/infra/valhalla_tiles/active/valhalla_tiles.tar | wc -l
tar -tf data/infra/valhalla_tiles/active/valhalla_tiles.tar | grep -c '^3/'

# 3. Sonde /transit_available (attendu : "istransit":true)
curl -s -X POST http://valhalla:8002/transit_available \
  -H "Content-Type: application/json" \
  -d '{"locations":[{"lat":50.8456,"lon":4.3571,"radius":5000}]}'

# 4. Sonde /route multimodal GTFS (ex. profil weekday_peak_0800 ou weekday_offpeak_1400)
curl -s -X POST http://valhalla:8002/route \
  -H "Content-Type: application/json" \
  -d '{"locations":[{"lat":50.8065,"lon":4.3458},{"lat":50.8456,"lon":4.3571}],"costing":"multimodal","date_time":{"type":1,"value":"2026-10-13T08:00"}}'

# 5. Compilation multi-profils intra-journée (0 recompilation Valhalla, Stage 40 uniquement)
make infra-activate stages="40" toi=brussels profile=weekday_offpeak_1400 && make infra
make capsule-inspect dag=infra

# 6. Promotion instantanée O(1) & rollback révocable (0 redémarrage Docker si tiles_hash identique)
make infra-promote profile=weekday_offpeak_1400
make infra-rollback

# 7. Administration CLI H3 Res 6, migration sans perte & purge sélective [REG-VAL-11]
make infra-cache-status toi=brussels
make infra-cache-status profile=weekday_offpeak_1400 toi=brussels
make infra-migrate to_h3_res6=1 dry_run=1
make infra-migrate to_h3_res6=1
make infra-cache-purge h3_res6=861fa46ffffffff dry_run=1
make prune-valhalla-cache
```

### 4.2. Table de Correspondance SSOT (`REG_GEN_DAT_01`, `REG_GTFS_01`, `REG_VAL_05` à `REG_VAL_12`, `GLOBAL_ARC_14`, `GLOBAL_ARC_52`)

| Règle SSOT | Fichier Spec (`docs/ssot/yaml/specs/`) | Périmètre Principal | Test(s) Unitaire(s) Lié(s) (`tests/`) |
| :--- | :--- | :--- | :--- |
| **`[REG-GEN-DAT-01]`** | `reg/REG_GEN_DAT_01.yaml` | Patch calendrier universel, polygones d'élagage (`gtfs_prune_polygons_cfg.csv`) & profils horaires (`gtfs_profiles_cfg.csv`) | `test_REG_GEN_DAT_01_valhalla_patch.py`, `test_REG_GEN_DAT_01_gtfs_profiles_and_polygons.py` |
| **`[REG-GTFS-01]`** | `reg/REG_GTFS_01.yaml` | Préfixage IDs GTFS, catalogue multi-opérateurs multi-versions (`operator_release_tag` / `fallback_release_tag`) & contrôle qualité | `test_REG_GTFS_01_id_prefixing.py`, `test_REG_GTFS_01_multi_operator_and_fallback.py` |
| **`[REG-VAL-05]`** | `reg/REG_VAL_05.yaml` | Routage sparse `Res 11`, rétro-propagation `Res 12`, `ONEWAY` exclusif `auto`, matrice 75 KPIs | `test_REG_VAL_05_tt_matrix_res12.py`, `test_REG_VAL_05_macro_res9_auto_anchor.py` |
| **`[REG-VAL-06]`** | `reg/REG_VAL_06.yaml` | Préfixes `tuple_slug` sans joker `_`, garde-fou `INFRA 30` / `make infra-check`, repli SQL `tt_transit_hub_s` | `test_REG_VAL_06_slug_prefix_and_macro_fallback.py` |
| **`[REG-VAL-07]`** | `reg/REG_VAL_07.yaml` | Double déduplication `entity_id` / `target_res11`, disjonction K-NN anti-shadowing | `test_REG_VAL_07_knn_tuple_selection_and_no_shadowing.py` |
| **`[REG-VAL-08]`** | `reg/REG_VAL_08.yaml` | Partitionnement `routing_stratum` (`STRATUM_0..3`) et calibration belge des quotas | `test_REG_VAL_08_routing_stratum_and_be_calibration.py` |
| **`[REG-VAL-09]`** | `reg/REG_VAL_09.yaml` | Élagage euclidien modal (`max_*_euclid_m`), mutualisation `(h3_res7, mode)`, `eff_src_step`, `allowed_tgts` | `test_REG_VAL_09_modal_bounds_and_coalescing.py` |
| **`[REG-VAL-10]`** | `reg/REG_VAL_10.yaml` | DAG `INFRA` (`9` étapes), ordre canonique `INFRA 20`, patch `/tmp/vbt` (`-4789`), nettoyage `0x4004`, swap atomique + rollback | `test_REG_VAL_10_valhalla_gtfs_invariants.py`, `test_REG_VAL_10_infra_dag_and_atomic_swap.py` |
| **`[REG-VAL-11]`** | `reg/REG_VAL_11.yaml` | Tri-empreinte `infra_v3` (mono-PBF & multi-PBF `osm_sources_cfg.csv`), partitionnement `h3_res6_v3` (`osm_graph_hash`, `5` tables + `2` `infra_targets`, CLI `infra-cache-status`/`purge`), migration réversible (`to_h3_res6=1` / `to_h3_res6_v2=1`), `infra-promote` / `infra-rollback` | `test_REG_VAL_11_valhalla_incremental_cache.py`, `test_REG_VAL_11_deterministic_graph_hash_and_migration.py`, `test_REG_VAL_11_multi_pbf_fingerprint_parity.py`, `test_REG_VAL_11_infra_promote_and_rollback.py`, `test_REG_VAL_11_h3_res6_partition_primitives.py`, `test_REG_VAL_11_h3_res6_cache_status_and_purge.py`, `test_REG_VAL_11_h3_res6_migration_and_rollback.py` |
| **`[REG-VAL-12]`** | `reg/REG_VAL_12.yaml` | Isochrones offline incrémentaux `H3 Res 9` partitionnés `H3 Res 6` (`INFRA 40`), `complete`/`partial`, polyfill `spawn`, Z-Order & garde GTFS | `test_REG_VAL_12_valhalla_isochrones_offline_res9.py`, `test_REG_VAL_12_h3_res6_incremental_isochrones.py` |
| **`[GLOBAL-ARC-14]`** | `global_arc/GLOBAL_ARC_14.yaml` | Résilience aux états vides & frontière Fail-Fast `INFRA -> ISO` ensembliste `required_h3_res6` (`verify_infra_preflight`) | `test_GLOBAL_ARC_14_empty_states.py`, `test_GLOBAL_ARC_14_infra_preflight_fail_fast.py`, `test_GLOBAL_ARC_14_infra_profiles_preflight.py`, `test_GLOBAL_ARC_14_h3_res6_preflight_coverage.py` |
| **`[GLOBAL-ARC-52]`** | `global_arc/GLOBAL_ARC_52.yaml` | Registre *N*-DAG (`[dags].registry`), cloisonnement capsules/overrides, révisions `REV_*.json` & gouvernance SSOT | `test_GLOBAL_ARC_52_multi_dag_registry.py`, `test_REG_VAL_10_infra_dag_and_atomic_swap.py`, `test_REG_VAL_11_infra_promote_and_rollback.py`, `test_REG_VAL_11_h3_res6_cache_status_and_purge.py` |
