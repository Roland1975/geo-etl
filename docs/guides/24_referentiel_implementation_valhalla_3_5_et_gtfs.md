# docs/guides/24_referentiel_implementation_valhalla_3_5_et_gtfs.md

# Guide 24 — Référentiel d'Implémentation Valhalla 3.5.1, GTFS Multi-Opérateurs & Précision Spatiale H3 (`v1.60`)

Ce vade-mecum technique et opérationnel formalise les invariants internes de **Valhalla `3.5.1`**, de son intégration **GTFS multi-opérateurs** (`STIB`, `TEC`, `De Lijn`, `SNCB`), de son contrat d'API HTTP et de sa précision spatiale sur grille **H3 (`Res 8..12`)** (`[REG-GEN-DAT-01]`, `[REG-GTFS-01]`, `[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[REG-VAL-09]`, `[REG-VAL-10]`, `[REG-VAL-11]`, `[REG-VAL-12]`). Il sert de socle d'ingénierie direct pour l'exploitation courante et pour l'architecture Hybride déployée (`OM-C1` cache incrémental Parquet, `OM-C2` isochrones offline `Res 9`, `OM-C3` bascule Stage `52` `K = ∞` & pré-filtre Stage `35`).

---

## 1. Topologie Interne Valhalla `3.5.1` & Tuiles Multi-Niveaux (`0..3`) (`[REG-VAL-10]`, `[REG-GEN-DAT-01]`, `[REG-GTFS-01]`)

### 1.1. Hiérarchie des 4 Niveaux de Tuiles dans `/custom_files/valhalla_tiles.tar`
Pour l'extrait belge (`data/in/osm/2026-09-09/belgium.osm.pbf` + `data/in/gtfs/20261002/`), l'archive `/custom_files/valhalla_tiles.tar` (montée depuis `data/valhalla_tiles/`) embarque exactement **`225` tuiles `.gph`** réparties en 4 niveaux hiérarchiques :

| Niveau Valhalla | Dossier dans `.tar` | Contenu Routable | Volumétrie Belgique | Rôle dans GEO-ETL |
| :---: | :--- | :--- | :---: | :--- |
| **Niveau `0`** | `0/000/.../*.gph` | Autoroutes & corridors rapides (`highway`) | Inclus dans les `138` tuiles routières | Macro-routage régional (`Stage 36`) et longs trajets `auto` |
| **Niveau `1`** | `1/000/.../*.gph` | Artères principales & secondaires (`arterial`) | Inclus dans les `138` tuiles routières | Routage inter-communal `auto` / `bicycle` |
| **Niveau `2`** | `2/000/.../*.gph` | Voirie locale, rues résidentielles & trottoirs (`local`) | **`138` tuiles routières** (`0..2` cumulés) | Ancrage des origines/cibles `Res 11` (`Stage 35`) et point d'accroche piéton vers le Niveau `3` |
| **Niveau `3`** | `3/000/.../*.gph` | Graphe horaire GTFS (`stib`, `tec`, `delijn`, `sncb`) | **`87` tuiles transit** | Sondes `POST /route` `multimodal` (`Stage 36`) et isochrones GTFS offline (`OM-C2`/`OM-C3`, `valhalla_isochrones_res9.parquet`) |

- **Pont Niveau `2` $\leftrightarrow$ Niveau `3`** : la liaison entre la voirie piétonne (Niveau `2`) et les quais/arrêts GTFS (Niveau `3`) repose sur **`512 663` arêtes `kTransitConnection`** créées exclusivement lors de l'étape `build-tiles` par `TransitBuilder::Build`.

### 1.2. Chaîne de Compilation Canonique (`makefiles/02_datalake_valhalla.mk`)
```text
make build-valhalla
  │
  ├─► [0/4] build-config (prep-transit + clean-valhalla + --check-prereqs)
  │           └─► valhalla_build_config -> /custom_files/valhalla.json
  │
  ├─► [1/4] build-support
  │           └─► valhalla_build_admins + valhalla_build_timezones
  │
  ├─► [2/4] build-transit  ◄── DOIT OBLIGATOIREMENT PRÉCÉDER build-tiles !
  │           └─► valhalla_ingest_transit + valhalla_convert_transit
  │                 -> /custom_files/transit_tiles/ (87 tuiles GTFS Niveau 3)
  │
  ├─► [3/4] build-tiles
  │           ├─► Invariant 1 : Patch binaire temporaire /tmp/vbt (offset 2705487, saut -4789)
  │           ├─► /tmp/vbt -c /custom_files/valhalla.json /osm/belgium.osm.pbf
  │           │     -> Construit L0..L2 + injecte 512 663 arêtes kTransitConnection (L2 <-> L3)
  │           └─► Invariant 2 : Nettoyage Python du masque kBicycleAccess (0x4004) sur 630 055 arêtes
  │
  └─► [4/4] build-extract-transit
              └─► Empaquette les 225 tuiles (138 routières + 87 transit) -> /custom_files/valhalla_tiles.tar
```

### 1.3. Les Deux Invariants Binaires Critiques de Valhalla `3.5.1` (`[REG-VAL-10]`)
1. **Invariant 1 — Neutralisation du `SIGSEGV` (`exit 139`) dans `TransitBuilder::Build`** :
   - **Cause exacte** : lorsqu'un arrêt GTFS transfrontalier ou isolé (`stib`, `tec`, `delijn` ou `sncb`) se trouve à **`> 500 m`** de toute arête piétonne OSM de Niveau `2`, Valhalla `3.5.1` émet le log `WARN` `Could not find connection point for in/egress` puis déréférence un pointeur nul dans `TransitBuilder::Build`, interrompant brutalement la compilation avec **`SIGSEGV` (`exit 139`)** ;
   - **Contournement chirurgical dans `build-tiles`** : sans jamais modifier l'image Docker immuable `ghcr.io/gis-ops/docker-valhalla/valhalla:latest`, la cible `build-tiles` (`makefiles/02_datalake_valhalla.mk`) copie `/usr/local/bin/valhalla_build_tiles` vers `/tmp/vbt`, patche 4 octets à l'**offset `2705487`** avec un saut relatif signé `<i` de **`-4789`** pour ignorer proprement l'arrêt orphelin, puis exécute `/tmp/vbt`.
2. **Invariant 2 — Nettoyage du masque `kBicycleAccess` (`0x4004`) sur les arêtes de transit** :
   - **Cause exacte** : après liaison Niveau `2` $\leftrightarrow$ `3`, certaines arêtes de transit et de connexion de Niveau `3` conservent les bits d'accès vélo (`0x4004`, combinant `kBicycleAccess` avant/arrière). En `costing = "bicycle"`, `loki::Search` peut alors accrocher une origine ou une cible sur une arête de transit dépourvue d'arête opposée routière valide (`opp_index = 127`), corrompant les calculs matriciels à proximité immédiate des gares ;
   - **Contournement post-compilation dans `build-tiles`** : un post-traitement binaire Python parcourt `/custom_files/valhalla_tiles/[0123]/000/*/*.gph` juste après `/tmp/vbt` et efface le masque **`0x4004`** sur les **`630 055` arêtes** de transit et de connexion Niveau `3` avant l'empaquetage par `build-extract-transit`.

---

## 2. Contrat des Endpoints HTTP (`/sources_to_targets`, `/route`, `/isochrone`, `/transit_available`) (`[REG-VAL-06]`, `[REG-VAL-09]`, `[REG-VAL-10]`)

### 2.1. Tableau Synthétique des 4 Endpoints et Limites `valhalla.json`

| Endpoint HTTP | Modes Supportés | Usage GEO-ETL | Limites Critiques `valhalla.json` (`3.5.1`) |
| :--- | :--- | :--- | :--- |
| **`POST /sources_to_targets`** | `pedestrian`, `bicycle`, `auto` (**jamais `multimodal`**) | Matrices creuses `Res 11` (`Stage 35`) et macro `Res 9` (`Stage 36`) | **`service_limits.multimodal.max_matrix_location_pairs = 0`** : tout appel matriciel en `multimodal` échoue. En `auto`/`bicycle`/`pedestrian`, découpé en chunks `40 x 60` (jusqu'à `2 400` paires via `eff_src_step`). |
| **`POST /route`** | `pedestrian`, `bicycle`, `auto`, **`multimodal`** | Sondes régionales `transit_hub_probes_res9` (`Stage 36`) & `make check-valhalla` | Exige `date_time = {"type": 1, "value": "2026-10-13T08:00"}` en `multimodal` pour interroger les 87 tuiles GTFS Niveau `3`. |
| **`POST /isochrone`** | `pedestrian`, `bicycle`, `auto`, **`multimodal`** | Générateur offline `OM-C2` (`make build-valhalla-isochrones`) consommé par Stages `35` & `52` (`OM-C3`) au grain `H3 Res 9` | **`service_limits.isochrone.max_contours = 4`** : permet le **bundling natif de `3` contours** (ex. `15`, `30`, `45 min`) en **`1` seule requête HTTP**. |
| **`POST /transit_available`** | Sondage spatial GTFS | Garde-fou bloquant `make check-valhalla` (`[REG-VAL-06]`) | Paramètres `locations: [{"lat": 50.8456, "lon": 4.3571, "radius": 5000}]` ; doit retourner `istransit: true` sur `valhalla` et `valhalla-2`. |

### 2.2. Détection du Comportement Dégradé Silencieux de `/isochrone` `multimodal`
Contrairement à `/route` `multimodal` qui lève explicitement `HTTP 400` lorsque les tuiles Niveau `3` sont absentes ou déconnectées, **`POST /isochrone` en `costing = "multimodal"` échoue silencieusement en retombant en mode piéton pur** :

| État du Graphe GTFS Niveau `3` | Isochrone `45 min` depuis Bruxelles-Central (`50.8456, 4.3571`) | Surface Couverte (`H3 Res 9`) | Diagnostic |
| :--- | :---: | :---: | :--- |
| **Déconnecté / absent** (repli piéton silencieux) | **`214` cellules `H3 Res 9`** | $\approx 22{,}5\text{ km}^2$ | **ANOMALIE** (facteur **`10x`** inférieur au nominal) |
| **Nominal (`225` tuiles, `512 663` `kTransitConnection`)** | **`2 134` cellules `H3 Res 9`** | $\approx 224{,}7\text{ km}^2$ | **OK** (`STIB` + `SNCB` + `TEC` + `De Lijn` actifs) |

### 2.3. Paramètres de Requêtage Dual-Valhalla & Référentiels CSV/INI (`config/csv/`, `config/ini/`)
- **Référentiels métier CSV 1NF** : `config/csv/gtfs_sources_cfg.csv` (`global.gtfs_sources_cfg_csv`), `config/csv/gtfs_route_types_cfg.csv` (`global.gtfs_route_types_cfg_csv`) et `config/csv/valhalla_routing_profiles_cfg.csv` (`global.valhalla_routing_profiles_cfg_csv`, encodant `is_matrix_routable = false` sur `transit/multimodal` et les contours isochrones) ;
- **Instances Round-Robin & santé** : `valhalla_api_urls = ["http://valhalla:8002", "http://valhalla-2:8002"]` (Stages `35`/`36`) et `global.valhalla_health_*` (`make check-valhalla`) ;
- **Concurrence, cache & TTL** : `valhalla_io_workers = 24`, `valhalla_matrix_src_chunk = 40`, `valhalla_matrix_tgt_chunk = 60`, `valhalla_timeout_sec = 30`, `global.valhalla_max_inflight_multiplier = 4`, `global.valhalla_coalesce_parent_h3_res = 7`, `global.valhalla_cache_schema_version = "om_c1_v1"`, `global.valhalla_cache_ttl_days = 0`, `global.valhalla_negative_cache_error_codes = [171, 442]`, `global.valhalla_max_stored_tt_sec = 32000` ;
- **Garde-fous isochrones offline** : `global.valhalla_isochrone_max_contours = 4`, `global.valhalla_isochrone_allowed_origin_res = [8, 9]`, `global.valhalla_isochrone_target_res = 9`, `global.valhalla_isochrone_min_coverage_ratio = 0.5`, `global.valhalla_isochrone_min_transit_vs_ped_ratio = 1.0` ;
- **Pas dynamique `eff_src_step`** : lorsque le nombre de cibles dédupliquées d'un super-bloc `(h3_res7, mode)` est inférieur à `60`, le client ajuste dynamiquement `eff_src_step` pour saturer jusqu'à **`2 400` paires** par requête HTTP tout en filtrant les résultats sur `allowed_tgts`.

---

## 3. Précision Spatiale H3 (`Res 8..12`), Offsets Euclidiens & Règles Directionnelles (`[REG-VAL-05]`, `[REG-VAL-07]`, `[REG-VAL-09]`)

### 3.1. Erreur d'Offset Radial par Résolution H3 et Justification Architecturale

| Résolution H3 | Longueur d'Arête Moyenne | Erreur d'Offset Radial Typique | Rôle Architectural GEO-ETL |
| :---: | :---: | :---: | :--- |
| **`H3 Res 12`** | $\approx 9\text{ m}$ | $\approx 5\text{ m}$ | Grain atomique des aimants habitables (`road_magnets_res12`, `res12_tt_edges`, `res12_tt_matrix`, `wide_feature_*_res12`). |
| **`H3 Res 11`** | $\approx 25\text{ m}$ | **$\approx 15\text{ m}$** (médiane mesurée Bruxelles : **`14.43 m`**, `P90 = 21.19 m`, `Max = 54.14 m`) | Grain optimal du routage matriciel local (`Stage 35`) : compression `2.89x` (`266,702` $\to$ `92,193` origines) à précision sub-îlot. |
| **`H3 Res 9`** | $\approx 174\text{ m}$ | **$\approx 116\text{ m}$** | Grain du macro-routage régional (`Stage 36`, compression `54.38x` : `4,904` parents à Bruxelles) et des isochrones GTFS offline (`valhalla_isochrones_res9.parquet`, `OM-C2`/`OM-C3`). |
| **`H3 Res 8`** | $\approx 461\text{ m}$ | **$\approx 306\text{ m}$** | Grain de découpage des blocs K-NN (`859` blocs à Bruxelles) et de déduplication régionale des sondes `/route`. Trop grossier pour le routage piéton direct. |

### 3.2. Règles Exactes d'Application de `ONEWAY` (`oneway_detour_factor = 1.35`)
1. **Stage `30` (`prep_origins_res11`, `01_origins_and_res12_map.sql`)** : `d_orig_offset_m` est une **distance euclidienne pure (`1.0x`)** en `EPSG:3812` entre l'aimant `origin_res12` et son ancre `origin_res11` (`0` facteur `ONEWAY` pré-appliqué) ;
2. **Stage `37` (`backprop_tt_edges_res12`, `02_backprop_res12_edges.sql:32-38`)** : `oneway_detour_factor = 1.35` est appliqué **exclusivement à `e.mode = 'auto'`** sous le prédicat exact `e.mode = 'auto' AND COALESCE(om.flow_direction, 'TWOWAY') IN ('ONEWAY_FWD', 'ONEWAY_REV')`, et **uniquement sur `om.d_orig_offset_m`** (`1.0x` sur `pedestrian`, `bicycle` (SUL belge), `transit`, et `1.0x` sur `t.min_tgt_offset_m`) ;
3. **Stage `38` (`compute_tt_matrix_res12`)** : `dist_to_parent_anchor_m` demeure en distance euclidienne pure (`1.0x`).

### 3.3. Garde-Fous Anti-Faux Négatifs
- **Anneau tampon spatial `grid_disk(..., 1)`** : autour des cellules frontières et polygones `2D_POLY`, l'expansion d'anneau `k = 1` élimine les effets de bord aux limites d'hexagones ;
- **Disjonction K-NN `OR tuple_rk <= knn_quota`** : en étape `35` (`02_finalize_sparse_edges.sql`) et en étape `37` (`02_backprop_res12_edges.sql`, `slug_rk <= tuple_knn_quota`), une origine périurbaine conserve toujours ses `K` cibles les plus proches même au-delà du budget temps urbain nominal ;
- **Repli régional `macro_edges_res9` (`Stage 36`) & synthèse SQL de secours `tt_transit_hub_s`** : garantissent la continuité des indicateurs régionaux (`hospital`, `sncb_rail`, `town_hall`, `nms_n3_urban_core_hub`) et la résilience en cas de `HTTP 400` ponctuel sur `/route` `multimodal`.

---

## 4. Checklist & Commandes de Diagnostic Rapide (`[REG-VAL-06]`, `[REG-VAL-10]`)

### 4.1. Séquence de Vérification Opérationnelle
```bash
# 1. Garde-fou bloquant officiel (prérequis disque + sondes live /transit_available & /route sur valhalla & valhalla-2)
make check-valhalla

# 2. Inventaire de l'archive valhalla_tiles.tar (attendu : 225 tuiles = 138 L0..2 + 87 L3)
tar -tf data/valhalla_tiles/valhalla_tiles.tar | wc -l
tar -tf data/valhalla_tiles/valhalla_tiles.tar | grep -c '^3/'

# 3. Sonde /transit_available (attendu : "istransit":true)
curl -s -X POST http://valhalla:8002/transit_available \
  -H "Content-Type: application/json" \
  -d '{"locations":[{"lat":50.8456,"lon":4.3571,"radius":5000}]}'

# 4. Sonde /route multimodal GTFS (attendu : HTTP 200 et trip.summary.time > 0)
curl -s -X POST http://valhalla:8002/route \
  -H "Content-Type: application/json" \
  -d '{"locations":[{"lat":50.8065,"lon":4.3458},{"lat":50.8456,"lon":4.3571}],"costing":"multimodal","date_time":{"type":1,"value":"2026-10-13T08:00"}}'

# 5. Sonde /isochrone multimodal 3 contours en 1 requête (max_contours = 4, attendu : ~2 134 cellules H3 Res 9 à 45 min)
curl -s -X POST http://valhalla:8002/isochrone \
  -H "Content-Type: application/json" \
  -d '{"locations":[{"lat":50.8456,"lon":4.3571}],"costing":"multimodal","date_time":{"type":1,"value":"2026-10-13T08:00"},"contours":[{"time":15},{"time":30},{"time":45}],"polygons":true}'

# 6. Sonde /sources_to_targets bicycle près de Bruxelles-Central (vérifie l'absence de corruption opp_index = 127)
curl -s -X POST http://valhalla:8002/sources_to_targets \
  -H "Content-Type: application/json" \
  -d '{"sources":[{"lat":50.8456,"lon":4.3571}],"targets":[{"lat":50.8467,"lon":4.3525}],"costing":"bicycle"}'

# 7. Pré-calcul offline des isochrones Valhalla H3 Res 9 (4 modes, polyfill spawn, ZSTD Z-Order [REG-VAL-12])
make build-valhalla-isochrones toi=brussels

# 8. Purge des caches Valhalla obsolètes (ou all=1 pour purger également l'empreinte active [REG-VAL-11])
make prune-valhalla-cache
```

### 4.2. Table de Correspondance SSOT (`REG_VAL_05` à `REG_VAL_12`)

| Règle SSOT | Fichier Spec (`docs/v1.60/yaml/specs/reg/`) | Périmètre Principal | Test Unitaire Lié (`tests/reg/valhalla/`) |
| :--- | :--- | :--- | :--- |
| **`[REG-VAL-05]`** | `REG_VAL_05.yaml` | Routage sparse `Res 11`, rétro-propagation `Res 12`, `ONEWAY` exclusif `auto`, matrice 75 KPIs | `test_REG_VAL_05_tt_matrix_res12.py` |
| **`[REG-VAL-06]`** | `REG_VAL_06.yaml` | Préfixes `tuple_slug` sans joker `_`, garde-fou `make check-valhalla`, repli SQL `tt_transit_hub_s` | `test_REG_VAL_06_slug_prefix_and_macro_fallback.py` |
| **`[REG-VAL-07]`** | `REG_VAL_07.yaml` | Double déduplication `entity_id` / `target_res11`, disjonction K-NN anti-shadowing | `test_REG_VAL_07_knn_tuple_selection_and_no_shadowing.py` |
| **`[REG-VAL-08]`** | `REG_VAL_08.yaml` | Partitionnement `routing_stratum` (`STRATUM_0..3`) et calibration belge des quotas | `test_REG_VAL_08_routing_stratum_and_be_calibration.py` |
| **`[REG-VAL-09]`** | `REG_VAL_09.yaml` | Élagage euclidien modal (`max_*_euclid_m`), mutualisation `(h3_res7, mode)`, `eff_src_step`, `allowed_tgts` | `test_REG_VAL_09_modal_bounds_and_coalescing.py` |
| **`[REG-VAL-10]`** | `REG_VAL_10.yaml` | Ordre canonique `build-valhalla`, patch `/tmp/vbt` (`-4789`), nettoyage `0x4004`, limites API `3.5.1` | `test_REG_VAL_10_valhalla_gtfs_invariants.py` |
| **`[REG-VAL-11]`** | `REG_VAL_11.yaml` | Cache incrémental Parquet ZSTD (`edges_res11`, `macro_edges_res9`, `transit_probes_res9`), negative caching `-1` | `test_REG_VAL_11_valhalla_incremental_cache.py` |
| **`[REG-VAL-12]`** | `REG_VAL_12.yaml` | Générateur offline d'isochrones `H3 Res 9` (`make build-valhalla-isochrones`), polyfill `spawn`, Z-Order & garde GTFS | `test_REG_VAL_12_valhalla_isochrones_offline_res9.py` |
