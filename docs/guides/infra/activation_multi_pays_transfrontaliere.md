# docs/guides/infra/activation_multi_pays_transfrontaliere.md

# Activation Multi-Pays & Corridors Transfrontaliers (`BE` / `LU` / `FR` / `NL` / `DE`)

Ce guide constitue le runbook opérationnel complet qui étend l'architecture **Multi-DAG (`4` DAGs : `OVERTURE` / `INFRA` / `ISO` / `EXPORTS`, `29` étapes, `28` CSV SSOT)** sur l'ensemble de la Belgique nationale et des **corridors transfrontaliers européens (`BE` + `LU`, `FR`, `NL`, `DE`)** en projection pan-européenne unique **`EPSG:3035`** (ETRS89-LAEA Europe), avec double enveloppe mathématique `TOI + halo_buffer_km`, fusion multi-PBF `osmium-tool`, catalogues GTFS multi-opérateurs, divisions administratives `L1..L5` multi-pays et enrichissement multilingue (`FR` / `NL` / `DE` / `LB`).

---

## 1. Socle Déclaratif des Périmètres (`config/csv/perimeters_toi_cfg.csv` & `config/ini/perimeters_toi.ini`)

Les **`30` périmètres** (`25` actifs `enabled=true` + `5` en réserve `enabled=false`) sont déclarés dans `config/csv/perimeters_toi_cfg.csv` (`22` colonnes incluant `scale_order`, PK `toi_slug`), complétés par **`18` typologies `*_ring{1,2,3}_res6`** dans `config/ini/perimeters_toi.ini`, et leurs BBOX sont hydratées dynamiquement par `config/settings.py` (`[GLOBAL-DEF-TOI]`, `[TOOL-DEVEX-05]`, `[TOOL-DEVEX-17]`).

| `toi_slug` | Pays Actifs (`active_countries_pipe`) | `metric_crs` | `halo_buffer_km` | `osm_bundle_id` | `default_gtfs_profile` | Statut (`enabled`) |
| :--- | :---: | :---: | :---: | :--- | :--- | :---: |
| `uccle_churchill` .. `belgium` + pôles BE (`19` TOI BE / BE-FR / BE-NL / BE-DE) | `*\|BE` (ou `BE\|{FR,NL,DE}`) | `EPSG:3035` | `0.0` | `benelux_fr_de__osm` | `benelux_fr_de__gtfs_peak` | `true` |
| **`luxembourg`** (`scale_order=5`) | **`*\|LU`** | **`EPSG:3035`** | **`0.0`** | **`benelux_fr_de__osm`** | **`benelux_fr_de__gtfs_peak`** | **`true`** |
| **`arlon_luxembourg`** (`scale_order=4`) & **`lux_saar_lorraine_triborder`** | `*\|BE\|LU` / `*\|BE\|DE\|FR\|LU` | **`EPSG:3035`** | `15.0` / `0.0` | **`benelux_fr_de__osm`** | **`benelux_fr_de__gtfs_peak`** | **`true`** |
| **`benelux_fr_de`** (`scale_order=6`, `2 682` tuiles `H3 Res 6`, baseline release) | **`*\|BE\|FR\|NL\|LU\|DE`** | **`EPSG:3035`** | **`0.0`** | **`benelux_fr_de__osm`** | **`benelux_fr_de__gtfs_peak`** | **`true`** |
| `lille_mouscron_crossborder`, `maastricht_liege_crossborder`, `aachen_eupen_crossborder`, `hainaut_crossborder`, `benelux_border_corridor` (`5` TOI réserve) | `*\|BE\|{FR,NL,DE}` / `5` pays | `EPSG:3035` | `15.0` / `0.0` | Bundles legacy / `benelux_fr_de__osm` | Profils legacy / `benelux_fr_de__gtfs_peak` | `false` |

- **Double sentinelle canonique (`config/agent_harness_contract.yaml`, `[TOOL-DEVEX-17]`)** : toute validation pipeline `OVERTURE`/`INFRA`/`ISO` exécute **`brussels_ring2_res6`** (`82` tuiles `H3 Res 6`, `metropolis`, `BE`, `FR/NL`, `4` GTFS) + **`westhoek_rural_ring1_res6`** (`60` tuiles `H3 Res 6`, `rural_crossborder`, `BE/FR`, `NL/FR`, `10` GTFS) = **`142` tuiles**, `0` chevauchement (`dataset=benelux_border_corridor`) ; `benelux_fr_de` (`2 682` tuiles) est réservé aux benchmarks, montées en charge et releases commerciales (`0` nano-sentinelle).

Lors de `make iso-activate` ou `make infra-activate`, `tools/mixins/toggle_aliases/mixin_override_builder.py` et `tools/mixins/toggle_aliases/mixin_cli_actions.py` valident d'abord `toi` via `resolve_toi_context(require_enabled=True)` (Fail-Fast sans repli INI silencieux), vérifient la parité `profile.osm_bundle_id == spec.osm_bundle_id`, puis propagent automatiquement dans l'override horodaté `active_countries`, `default_country_iso2`, `default_region_scope`, `metric_crs`, `halo_buffer_km`, `active_osm_bundle`, `active_gtfs_profile`, `valhalla_health_probe_*` et les coordonnées `central_hub_lat/lon` utilisées par `INFRA 50/55` (`infra_build_routing_pillars` / `infra_build_transit_probes`).

### Résolveur SSOT Unique, Invariants `I1..I9` & Arbitrage `n -> k` Pays (`make check-footprint` & `make toi-select`)
- **Résolveur SSOT unique** (`core/utils/config/ssot_footprint_resolver.py`, façade `core/utils/utils_config.py`) : centralise `resolve_active_csv_footprint()`, `resolve_toi_context()`, `resolve_osm_bundle_pbfs()` et `resolve_toi_active_operators()`, audité en pré-vol dans `main.py` (`verify_active_footprint_preflight`), dans `make check-q` (`CsvFootprintAuditorMixin`) et en CLI via **`make check-footprint [toi=<slug>]`**.
- **9 Invariants bloquants `I1..I9`** : `I1` (empreinte non vide), `I2` (couverture PBF par pays du TOI), `I3` (zéro PBF orphelin `enabled=true`), `I4` (profil GTFS actif, `osm_bundle_id` concordant et polygone actif), `I5` (bijection directe + inverse `k pays <-> k GTFS`), `I6` (fenêtre `valid_from..valid_to`), `I7` (bijection nominative `TRANSIT_STOP` sur `routing_tuples_cfg.csv` & `wide_isochrone_tuples_cfg.csv` + parité `enabled`), `I8` (couverture `division_levels_cfg.csv` niveaux `2..5` & `targets_0d_hygiene_cfg.csv`), `I9` (zéro profil GTFS orphelin `enabled=true`).
- **Session Q&R déterministe `n -> k` pays** (`tools/toi_country_selector.py`) : `make toi-select toi=<slug> [countries=BE,LU] [dataset=...] [apply=1]` détecte les `n` pays Overture intersectés (`detect_bbox_intersecting_countries`), résout de façon déterministe bundle OSM, profil GTFS, opérateurs GTFS et tuples `TRANSIT_STOP` pour les `k` pays retenus (`k <-> k` Fail-Fast) et met à jour atomiquement `config/csv/*.csv` avec `--apply`.
- **Découpage topologique `TOI_effectif = BBOX ∩ Country` (`core/utils/geometry/toi_country_clip.py`)** : en amont des stages `OVERTURE v3` (`OVERTURE 30` `overture_build_division_store`, `OVERTURE 48` `overture_build_road_network`, `OVERTURE 50` `overture_build_morphology_store`), `build_effective_toi_polygon_wkt()` intersecte la BBOX (+ halo re-clippé aux pays actifs) avec l'union des polygones pays retenus (tout en préservant l'identité rectangulaire exacte sur `brussels` où `ST_Covers` est vrai et `halo_buffer_km == 0.0`), éliminant `100 %` des entités, divisions et origines issues des coins frontaliers non sélectionnés (`FR`/`DE` sur `arlon_luxembourg`).

---

## 2. Double Enveloppe Mathématique `TOI + halo_buffer_km` & Garde-Fou `[TOOL-DEVEX-05]`

Pour éliminer les effets de bord frontaliers (cibles, routes, arrêts GTFS ou isochrones situés juste au-delà de la limite du TOI), `core/utils/geometry/halo_envelope.py` calcule l'enveloppe étendue **`compute_halo_bbox(toi_bbox, halo_buffer_km)`** (`[GLOBAL-DEF-TOI]`, `[REG-DL-02]`) :

1. **Acquisition Bronze `OVERTURE 00`** (`core/logic_overture_fetch_raw.py`) : télécharge automatiquement chaque dataset sur `compute_halo_bbox(dataset_bbox, ds_spec["halo_buffer_km"])` (`+15.0 km` pour `arlon_luxembourg`, `+0.0 km` strict pour les datasets BE).
2. **Couches Pré-Compilées `OVERTURE 30..60` & `ISO 15..31`** : les divisions (`OVERTURE 30`), aimants/morphologie (`OVERTURE 48/50`), cibles Overture (`OVERTURE 60`) et couches GTFS/NMS/`0D` (`ISO 15/21/25/31`) préservent l'intégralité du tissu transfrontalier atteignable sur l'enveloppe **`TOI + halo`**.
3. **Origines Analytiques (`OVERTURE 58` `overture_build_habitable_origins`) & Étanchéité `ISO 37/38/52`** :
   - **`OVERTURE 30` (`overture_build_division_store`) & `OVERTURE 48` (`overture_build_road_network`)** : qualification explicite des alias SQL dans `core/sql/overture_build_division_store/01_nodes_and_links.sql` (prévention de résolution corrélée implicite DuckDB) et clipping TOI direct garantissant zéro polygone hors-TOI.
   - **`OVERTURE 58/60`, `ISO 38` & `ISO 52`** : `core/logic_overture_build_habitable_origins.py` et `core/logic_overture_build_routing_targets.py` produisent `ov_origins_res11.parquet` et `ov_origin_res12_to_res11_map.parquet` filtrés sur le **`TOI` analytique pur** (`toi_res6_ints` via `resolve_overture_v3_expr`). En `ISO 38` (`compute_tt_matrix_res12`) et `ISO 52` (`build_wide_feature_table_res12`), la spine et `is_local_occ` sont strictement bornés par `ov_origin_res12_to_res11_map.parquet` (`COUNT(wide_feature_*_res12) == COUNT(res12_tt_matrix) == COUNT(ov_origin_res12_to_res11_map)`, `DEAD_ZERO_COL = 0`), tout en conservant les entités de la couronne halo comme cibles d'isochrones ; `PROBE_TT_ORDER_VIOLATION` qualifie en **`WARN`** les modes géographiquement absents (`absent_geo_kpis`).
4. **Isochrones `INFRA 40` & Garde Pré-Vol** : `core/logic_infra_build_isochrones_res9.py` et `core/utils/dag/infra_preflight_guard.py` calculent les tuiles `H3 Res 6` requises sur `compute_halo_bbox(toi_bbox, halo_buffer_km)`.
5. **Garde-Fou Symétrique `[TOOL-DEVEX-05]`** (`tools/mixins/toggle_aliases/mixin_cli_actions.py`) : `make iso-activate` impose `compute_halo_bbox(toi_bbox, toi_halo_km) <= compute_halo_bbox(dataset_bbox, ds_halo_km)`. Un dataset transfrontalier auto-porteur (`dataset=arlon_luxembourg` pour `toi=arlon_luxembourg`) ou englobant (`dataset=benelux_border_corridor`) est accepté ; un dataset national sans halo ou trop étroit (`dataset=arlon`) est rejeté en Fail-Fast (`ValueError` `[GLOBAL-CFG-2] [TOOL-DEVEX-05]`).

---

## 3. Unification Pan-Européenne `metric_crs` (`EPSG:3035` unique) (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-36]`)

- **Liste blanche stricte (`ALLOWED_METRIC_CRS`)** : `ALLOWED_METRIC_CRS = frozenset({"EPSG:3035"})` est défini comme source unique dans `core/utils/config/ssot_footprint_resolver.py` (ré-exporté par `core/audit/utils_parquet_contracts.py` et `core/utils/geometry/halo_envelope.py`). Toute projection legacy hors `EPSG:3035` lève une `ValueError` Fail-Fast `[GLOBAL-ARC-10]`.
- **Unification pan-européenne (`30/30` TOI en `EPSG:3035`)** : l'ensemble des `30` périmètres (`25` actifs + `5` réserve) et des `18` typologies `perimeters_toi.ini` partagent la même projection ETRS89-LAEA Europe (`EPSG:3035`), garantissant une conservation stricte des aires (`Equal-Area`) et supprimant tout biais métrique entre TOI nationaux et transfrontaliers (écart linéaire `< 0.05 %` vs Lambert 2008).
- **Contrats Parquet paramétriques (`target_crs: "METRIC_CRS"`)** : les contrats Parquet (`config/contracts/*.yaml`) déclarent `target_crs: "METRIC_CRS"`, résolu dynamiquement en `GEOMETRY('EPSG:3035')` via `ParquetContractValidator` (`core/parquet_contracts.py`).
- **Règle d'axe immuable** : toutes les projections SQL conservent le 4e argument `always_xy = true` (`ST_Transform(..., 'OGC:CRS84', '{metric_crs}', true)`).

---

## 4. Fusion Multi-PBF OSM (`config/csv/osm_sources_cfg.csv` & `osmium-tool`) (`[REG-VAL-10]`, `[REG-VAL-11]`)

`config/csv/osm_sources_cfg.csv` (`15` lignes, `9` colonnes, PK `osm_source_id`) définit **`7` bundles OSM** (`benelux_fr_de__osm` actif `enabled=true` + `6` bundles en réserve : `be_national`, `be_lu_crossborder`, `be_fr_nord`, `be_nl_limburg`, `be_de_aachen`, `benelux_border_corridor`) :

1. **Co-localisation Bronze (`data/in/osm/<osm_release>/`)** : tous les fichiers PBF d'un bundle (ex. `belgium.osm.pbf` et `luxembourg.osm.pbf`) résident côte à côte dans `data/in/osm/<osm_release>/` (monté `:ro`).
2. **Empreinte déterministe `tiles_hash`** (`core/utils/execution/exec_valhalla_cache.py`) :
   - En mono-PBF (`be_national`, `1` ligne active) : clé `osm_pbf` identique à l'historique BE (`8f8e102a8e5d2ab3`), **zéro appel `osmium`**.
   - En multi-PBF (`>= 2` lignes actives) : liste `osm_pbfs` triée par `(merge_order, osm_source_id)` contenant taille + `sample_sha256` (zéro `path`, zéro `mtime`).
3. **Fusion idempotente (`core/logic_infra_build_valhalla_graph.py`)** :
   - Exécute `osmium merge --overwrite -o <tmp> <pbf_1> <pbf_2> ...` puis publie atomiquement `data/infra/osm_merged/<osm_release>/<osm_bundle_id>.osm.pbf` et son sidecar `.sha256`.
   - Si le conteneur vivant `geo-etl` pré-rebuild n'a pas `/usr/bin/osmium` dans `PATH`, `_prepare_input_pbf()` bascule automatiquement en **fallback DooD éphémère** (`debian:bookworm-slim` + `osmium-tool`, montages `/osm:ro` et `/out:rw` via `resolve_dood_host_path`, `chown` UID/GID `valhalla_docker_uid_gid`) avec `WARNING` `[REG-VAL-10]`.
   - **Protection multi-bundles `infra_v3` dans `prune_valhalla_cache()`** (`core/utils/execution/exec_valhalla_manifest_refs.py`) : `make prune-valhalla-cache` protège conjointement `active_fp`, `infra_manifest.json`, tous les snapshots `profiles/*.json` et tous les couples `(osm_bundle_id, default_gtfs_profile, active_countries_pipe)` actifs (`enabled=true`) de `perimeters_toi_cfg.csv`, préservant ainsi simultanément le cache national (`8f8e102a8e5d2ab3`) et les caches transfrontaliers (`20e1aea449943918`).

---

## 5. Catalogues GTFS Multi-Pays, Divisions `L1..L5` & Enrichissement Multilingue (`FR`/`NL`/`DE`/`LB`)

1. **GTFS Multi-Pays (`config/csv/gtfs_sources_cfg.csv`, `19` colonnes, `13/13` opérateurs actifs `BE/LU/FR/NL/DE`)** :
   - **Opérateurs actifs (`enabled=true`, `13` opérateurs)** : `BE` (`STIB`, `TEC`, `De Lijn`, `SNCB`), `LU` (`Mobiliteit_LU`), `FR` (`SNCF_OpenData`, `Grand_Est`, `Ilevia`, `DKBUS`, `STIBUS`, `Transvilles`), `NL` (`OVapi_NL`) et `DE` (`DELFI_DE`), tous couverts par des tuples `TRANSIT_STOP` en bijection `1:1` dans `routing_tuples_cfg.csv` et `wide_isochrone_tuples_cfg.csv` (**`813` tuples**).
   - **Bijection bidirectionnelle & isolation runtime `O_toi`** : le résolveur SSOT unique `core/utils/config/ssot_footprint_resolver.py` (`[GLOBAL-ARC-30]`) impose les invariants `I1..I9` dont la bijection bidirectionnelle sur `enabled=true` entre `gtfs_sources_cfg.operator_name` et les tuples `TRANSIT_STOP` de `routing_tuples_cfg.csv` / `wide_isochrone_tuples_cfg.csv`, ainsi que l'isolation runtime `O_toi` dans `load_cfg_csv_to_temp_table()`.
   - **Co-localisation sans sous-dossiers pays** : les dossiers opérateurs résident directement sous `data/in/gtfs/<gtfs_release>/<folder_name>/` (ou sous `data/infra/prepared/active/gtfs_normalized/<folder_name>/`).
   - **Profils transfrontaliers actifs (`config/csv/gtfs_profiles_cfg.csv`, `10` lignes / `13` cols)** : `benelux_fr_de__gtfs_peak` (`08:00`) et `benelux_fr_de__gtfs_offpeak` (`14:00`), `stop_times_window = ALL_DAY`, polygone d'élagage **`BE_CROSSBORDER_HALO`** (`config/csv/gtfs_prune_polygons_cfg.csv`), et préfixage strict `id_prefix` anti-collision (`[REG-GTFS-01]`).
2. **Divisions Administratives Multi-Pays `L1..L5` (`config/csv/division_levels_cfg.csv`, `29` règles, `17` cols)** :
   - Règles hiérarchiques `L1..L5` dédiées pour `BE`, `FR`, `NL`, `LU` et `DE` (`core/logic_overture_build_division_store.py`).
   - Neutralisation stricte du repli `country = 'BE'` hors Belgique (`core/sql/overture_build_division_store/02_merged_filtered_view.sql`) : chaque commune luxembourgeoise (Luxembourg, Steinfort, Käerjeng, Differdange) porte `country = 'LU'` sans aucune fuite `'BE'`.
3. **Enrichissement Multilingue (`FR` / `NL` / `DE` / `LB`)** :
   - `config/csv/street_lexical_rules_cfg.csv` (`157` règles, `9` cols), `config/csv/brands_affluence_cfg.csv` (`269` motifs dont enseignes `BE`/`LU`/`FR`/`NL`/`DE`, `12` cols), `config/csv/building_3d_rules_cfg.csv` (`34` règles, `10` cols) et `config/csv/targets_0d_hygiene_cfg.csv` (`22` règles, `13` cols, incluant les gares `CFL` et hôpitaux `CHL`).

---

## 6. Runbook Opérationnel : Activation d'un Corridor Transfrontalier & Retour Bruxelles

```bash
# 1. Acquisition, validation & promotion globale Bronze Overture (halo +15 km automatique)
make overture-activate stages="0,10,20" release=2026-10-21.0 dataset=arlon_luxembourg
make overture
make capsule-inspect dag=overture
# Toujours promouvoir SANS dataset= afin de conserver tous les datasets dans overture_manifest.json :
make overture-promote release=2026-10-21.0
make overture-status && make overture-check

# 2. Compilation INFRA multi-PBF (be_lu_crossborder) + GTFS multi-pays (be_crossborder_peak_0800)
make infra-activate stages="0-40" toi=arlon_luxembourg profile=be_crossborder_peak_0800
make infra
make capsule-inspect dag=infra
make infra-status && make infra-check
make infra-cache-status profile=be_crossborder_peak_0800 toi=arlon_luxembourg

# 3. Exécution complète du DAG analytique ISO (7 étapes 0-HTTP en EPSG:3035, Valhalla arrêté [OPS-VALHALLA-MEM])
make valhalla-stop
make iso-activate stages="0-100" release=2026-11-18.0 dataset=arlon_luxembourg toi=arlon_luxembourg profile=be_crossborder_peak_0800
make etl
make capsule-inspect run=<arlon_lu_run_id>
make doc run=data/runs/iso/<arlon_lu_run_id>

# 4. Bascule retour Bruxelles (ORDRE STRICT : activer l'override BE AVANT infra-promote !)
make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels profile=weekday_peak_0800
make infra-promote profile=weekday_peak_0800
make infra-check
make etl
```

> **Ordre critique lors du retour Bruxelles** : exécuter impérativement `make iso-activate ... toi=brussels profile=weekday_peak_0800` **avant** `make infra-promote profile=weekday_peak_0800` afin que la sonde de santé post-swap utilise les coordonnées Bruxelles (`50.8456, 4.3571 -> 50.8126, 4.3547`) et non celles du corridor Arlon–Luxembourg.

---

## 7. Découverte Amont (`make sources-discover`), Téléchargement Atomique (`make sources-fetch`), Compilateur Silver (`make infra-prepare`) & Élection Date Commune (`[TOOL-DEVEX-10]`, `[GLOBAL-ARC-32]`)

Le pipeline sépare la découverte pré-vol amont (`tools/discover_sources.py`, `config/sources_catalog.yaml`), le téléchargement atomique (`make sources-fetch`), la zone **Bronze** mensuelle (`data/in/drops/<YYYY-MM-DD>/{osm,gtfs,manifests,overture}/`) et la zone **Silver** compilée (`data/infra/prepared/<drop>/` + symlink atomique `data/infra/prepared/active -> <drop>`), pilotée par `tools/prepare_infra_sources.py` :

```bash
# 1. Découverte amont GTFS (10 flux) / OSM Geofabrik (BBOX) + pré-vol Overture STAC/Arrow O(1) -> manifests/ & overture/
make sources-discover toi=benelux_fr_de drop=2026-11-26 target_drop=2026-12-02
make overture-schema-check release=latest dataset=brussels baseline=active

# 2. Téléchargement atomique depuis discovery_manifest.json (exécuter sur l'hôte en rw, garde :ro intégrée)
make sources-fetch target_drop=2026-12-02 dry_run=1
make sources-fetch target_drop=2026-12-02
# Filtres optionnels : only=osm|gtfs, keys=be_national,be_gtfs, force=1 (repli auto sur le dernier drop YYYY-MM-DD si target_drop/drop omis)

# 3. Audit pré-vol READ_ONLY du drop puis compilation mensuelle Silver (clip+merge OSM, dédoublonnage GTFS, élection P90)
# Résolution automatique du dernier drop raw YYYY-MM-DD si drop= est omis (surcharge explicite possible via drop=YYYY-MM-DD)
make infra-audit
make infra-prepare
make infra-sources-status
```

- **Résolution automatique du dernier drop raw (`make infra-audit` / `make infra-prepare`) & invariance Stage 00** : lorsque `drop=` est omis, `PrepareInfraSourcesTool.audit_sources()` et `prepare_sources()` sélectionnent automatiquement le sous-répertoire `YYYY-MM-DD` le plus récent sous `data/in/drops/` via `InfraSourcesStatusMixin.resolve_latest_raw_drop_id()` (`[GLOBAL-ARC-32]`, `[TOOL-DEVEX-03]`) ; après `--build`, `execute()` propage `effective_drop` vers `--status` afin d'afficher le drop fraîchement compilé. En revanche, le DAG INFRA Stage 00 (`core/logic_infra_audit_drop.py` via `make infra-activate drop=<YYYY-MM-DD> && make infra`) reste strictement épinglé sur `global.active_infra_drop` afin de garantir la reproductibilité même si un drop raw plus récent est déposé sur disque. La rétention de `data/in/drops/<YYYY-MM-DD>/` demeure strictement manuelle (aucune commande `prune`).

- **Arborescence de découverte non intrusive & garde `:ro`** : `make sources-discover` et `make sources-fetch` valident d'abord l'accès en écriture sur `data/in/drops/` via `SourcesFetchMixin.assert_drops_dir_writable()` (échec Fail-Fast `PermissionError` `[TOOL-DEVEX-10]` si exécutés dans un conteneur avec montage `:ro` ; exécution depuis l'hôte requise). `make sources-discover` persiste atomiquement `data/in/drops/<YYYY-MM-DD>/manifests/{discovery_manifest.json, discovery_checklist.md}` (`schema_version="sources_discovery_v1"`) et `data/in/drops/<YYYY-MM-DD>/overture/overture_preflight_schema_report.json` (`schema_version="overture_preflight_schema_v1"`) sans jamais perturber la grammaire `InfraSourcesOsmMixin.validate_drop_naming()`.
- **Téléchargement atomique, `osm/checksums.md5` & idempotence `ALREADY_FETCHED`** : `make sources-fetch` copie localement par chunks `4 MiB` les sources `UNCHANGED` depuis `reference_drop_id`, télécharge en streaming `1 MiB` (`User-Agent` catalogue, retries `429`/`5xx`, Fail-Fast immédiat `400`/`403`/`404`) les sources `UPDATE_AVAILABLE` / `NEW`, vérifie taille / MD5 / SHA-256 avant promotion atomique `os.replace`, puis met à jour atomiquement `osm/checksums.md5`, `discovery_manifest.json` et `discovery_checklist.md`. Les relances sans `force=1` court-circuitent les fichiers conformes en `ALREADY_FETCHED` (`0` appel HTTP). Par conception, aucune commande de purge automatique des anciens drops n'est fournie : la rétention de `data/in/drops/<YYYY-MM-DD>/` reste strictement manuelle.

- **Découplage OSM unique / GTFS $k$ pays** : `benelux_fr_de__osm.osm.pbf` (`country_iso2='*'` dans `config/csv/osm_sources_cfg.csv`) est résolu comme mono-PBF par `core/utils/config/infra_prepared_resolver.py`, court-circuitant `osmium merge` dans `make infra`, tandis que `gtfs_normalized/` expose les `13` opérateurs normalisés (`be_gtfs` éclaté par `agency_id` préservant `shapes.txt`, `grand_est` sans `SNCF`, `ovapi_nl` sans `DELIJN`/`IFF:NMBS`).
- **Élection Date Commune (`P90`, $\alpha = 0.70$)** : exclut les périodes `PUBLIC_HOLIDAY` / `SCHOOL_HOLIDAY` de `config/csv/school_holidays_cfg.csv` et élit de manière déterministe la date de référence commune (ex. `2026-12-03`, déclinée en `2` créneaux `08:00` / `14:00` dans `benelux_fr_de__gtfs_peak` et `benelux_fr_de__gtfs_offpeak`).

---

## 8. Complétion Incrémentale Cache H3 Res 6 (`valhalla_isochrones_res9`) — Palier 3 (`benelux_fr_de`)

La complétion du cache partitionné `H3 Res 6` (aujourd'hui aligné en `cache_layout=h3_res6_v3` découplant `shared_isochrones` / `transit_isochrones` / `shared_routing` sous `osm_graph_hash` ; jalon historique pré-V3 `2026-11-30` ci-dessous sur `drop=2026-11-26`, `active_osm_bundle=benelux_fr_de__osm`, `active_gtfs_profile=benelux_fr_de__gtfs_peak`, `tiles_hash=dae097261af7ed04`, `gtfs_bundle_hash=8badb9008e84bdf4`) sur les **`2,682` tuiles `H3 Res 6`** de `benelux_fr_de` (`[REG-VAL-11]`, `[REG-VAL-12]`) est pilotée en vagues incrémentales découpées en sous-vagues atomiques de `100` tuiles (checkpoint `profile_cache_manifest.json` et reprise idempotente zéro perte) :

| Jalon (`2026-11-30`) | Couverture `H3 Res 6` | Partitions (`Complete / Partial`) | Volume (`Rows`) | Taille ZSTD (`Size_MB`) | Ratio `transit / pedestrian` | Durée & Débit |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **État Initial** (pré-Mission 204) | `924 / 2,682` (`34.5 %`) | `924 / 0` | `377,389,798` | `328.478` | `6.30x` (`181.86 / 28.85`) | Référence |
| **Vague 1 — Mission 204** (`+900` tuiles) | `1,824 / 2,682` (`68.0 %`) | `1,824 / 0` | `655,007,239` | `561.566` | `6.08x` (`160.11 / 26.32`) | `5,560.3 s` (`6.18 s/tuile` moy. & méd.) |
| **Vague 2 — Mission 205** (`+858` tuiles : `8×100` + Stage 40 `58`) | `2,682 / 2,682` (`100.0 %`) | `2,682 / 0` | `941,428,684` | `810.694` | `5.87x` (`158.94 / 27.07`) | `5,766.5 s` (`6.72 s/tuile` moy.) — `REV_20261130T130419_benelux_fr_de__gtfs_peak_dae097261af7ed04` (`valhalla_graph_hash=c17ca88bd0faea82`, `cache_res6_hash=39dfb9175926f5fa`) |

```bash
# Pré-vol Dual Valhalla & empreintes actives, sous-vagues atomiques de 100 tuiles, puis finalisation Stage 40 & publication INFRA :
make infra-check
python tools/build_valhalla_isochrones.py --toi benelux_fr_de --h3-res6 <100_tiles_csv>
make infra-activate stages="40" drop=2026-11-26 profile=benelux_fr_de__gtfs_peak toi=benelux_fr_de && make infra && make infra-check && make infra-cache-status toi=benelux_fr_de && make infra-map
```

- **Tuiles offshore Mer du Nord (`rows == 0`, `HTTP 400 error_code=171`)** : sur les `2,682` partitions complètes de `BE_CROSSBORDER_HALO` (`config/csv/gtfs_prune_polygons_cfg.csv`), exactement **`2` partitions 100 % maritimes** (`86194c2c7ffffff` et `86194c2e7ffffff`, `size_bytes=194`, `origins_r8=0`, `origins_r9=0`, `status="complete"`, `rows=0`, `num_row_groups=0`, `num_columns=5`) ont reçu `HTTP 400 error_code=171` (`"No suitable edges near location"`).
- **Tolérance offshore durcie et couverte par tests unitaires (Mission 205)** : `tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py` (`verify_profile_cache_artifacts`, `[REG-VAL-11]`) et `core/utils/dag/infra_preflight_guard.py` (`_verify_toi_isochrone_coverage`, `[GLOBAL-ARC-14]` `[REG-VAL-12]`) tolèrent désormais les partitions H3 Res 6 à `0` ligne uniquement si le Parquet est lisible avec schéma intact (`num_row_groups == 0 and num_columns > 0`), explicitement déclaré `{"status": "complete", "rows": 0}` dans `profile_cache_manifest.json` et accompagné d'un cumul global `total_rows > 0` (couvert par `test_REG_VAL_11_h3_res6_cache_status_and_purge.py` et `test_GLOBAL_ARC_14_h3_res6_preflight_coverage.py`). Les partitions tronquées/non déclarées, corrompues ou non-ZSTD restent strictement rejetées en Fail-Fast.

---

## 9. Validation Palier 3 (`benelux_fr_de`) : Historique V2 & Baseline V3 (`7` Étapes ISO `0`-HTTP)

La montée en charge réelle du corridor complet **`benelux_fr_de`** (`dataset=benelux_border_corridor`, `toi=benelux_fr_de`, `2,682` tuiles `H3 Res 6`, `tuxedo2` `128 GB RAM`) s'appuie sur l'architecture Multi-DAG V3 (`OVERTURE 00..60`, `INFRA 00..55` `h3_res6_v3`, `ISO 15..52` `0` HTTP) et conserve ci-dessous les jalons historiques V2 (`2026-11-30`) couverts par `tests/reg/super_entity/test_REG_SUPER_01_stage19_disk_spill_and_presorted_merge.py` et `tests/reg/valhalla/test_REG_VAL_12_isochrone_mask_profile_polygon_filter.py` :

1. **Streaming Disk-Spill & Fusion `O(1)` RAM (`OVERTURE 50` & `ISO 37/38`, `[REG-SUPER-01]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`)** : phases `2a/2b/2c` avec `DROP` + flush en `OVERTURE 50`, et fusion `O(1)` RAM via `ExportAndAuditMixin._stream_merge_presorted_chunks()`.
2. **Filtre Polygone GTFS Transfrontalier (`INFRA 50` & `ISO 52`, `[REG-VAL-12]`, `[GLOBAL-ARC-14]`)** : `resolve_isochrones_res9_mask_info()` dans `core/utils/execution/exec_valhalla_isochrone_mask.py` intersecte les tuiles `h3_res6` avec `set(compute_profile_required_h3_res6(config))`.

### Synthèse des Runs Réels `benelux_fr_de` (Baseline Active V3 & Jalons Historiques V2)

| Run (`benelux_fr_de`) | Périmètre & Statut | Volume & Taille ZSTD | Télémétrie RAM / Spill & Diagnostic |
| :--- | :--- | :--- | :--- |
| **`ISO_20261212T125842`** *(Baseline V3 Active)* | **`7/7` étapes ISO (`15..52`, `0` HTTP Valhalla)** **DONE** (`2,453.96 s` / `40.9 min`) | `10` Parquets, **`1,752,567,071` rows**, **`8,598.763 MB`** (`14,968,592` cellules `H3 Res 12`) | `V1_RAM=0.0 MB`, `V2_RAM=0.0 MB` (Dual-Valhalla arrêté `[OPS-VALHALLA-MEM]`), `0` OOM, `0` spill leak |
| `ISO_20261130T194253` *(Historique V2 pré-V3)* | Ancien monolithe `00..52` Warm **DONE** (`5,205.11 s`) | `30,442.5 MB` ZSTD total (avant migration `OVERTURE 48/50/60` & `INFRA 50/55`) | Pic `geo-etl` `58,642.5 MB` (combiné `~97.4 GB`), `0` OOM |

### Architecture Courante du Cache Valhalla `h3_res6_v3` & Jalon Historique Pré-V3 (`benelux_fr_de`)
- **Identité d'infrastructure V3 (`cache_layout = h3_res6_v3`)** : découple l'empreinte routière `osm_graph_hash` du profil horaire `profile_id__gtfs_bundle_hash` sur **`5` tables partitionnées `H3 Res 6`** (`shared_isochrones`, `transit_isochrones`, `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`) + `infra_targets/`.
- **Jalon historique pré-V3 (`2026-11-30`, `tiles_hash = dae097261af7ed04`, `gtfs_bundle_hash = 8badb9008e84bdf4`, `profile_id = benelux_fr_de__gtfs_peak`)** :

| Table Cache (`h3_res6_v3` / Jalon historique `2026-11-30`) | Partitions `H3 Res 6` | Volume Historique (`Rows`) | Taille ZSTD (`MB`) |
| :--- | :---: | :---: | :---: |
| `edges_res11_cache` (`shared_routing/`, `INFRA 50`) | `3,063` | `520,456,162` | `2,063.491` |
| `macro_edges_res9_cache` (`shared_routing/`, `INFRA 50`) | `3,063` | `16,049,948` | `77.336` |
| `transit_probes_res9_cache` (`profiles/`, `INFRA 55`) | `3,063` | `129,607` | `4.767` |
| `shared_isochrones` + `transit_isochrones` (`INFRA 40/45`, ex-isochrones unifiés pré-V3) | `2,682 / 2,682` (complètes) | `941,428,684` | `810.694` |

---

## 10. Clôture Palier 3 — Axe A1 (`P3_A1` : `benelux_fr_de`, jalon historique pré-V3 Warm Cache & Matrice Crescendo `4/12 DONE`)

La validation autonome historique pré-V3 du corridor 5 pays **`benelux_fr_de`** (`stages="0-100"`, `19/19` étapes historiques `CURRENT RUN`, `0` fallback, `100 %` Warm Cache — aujourd'hui refactorée en DAG ISO v3 `7` étapes `0` HTTP Valhalla consommant `OVERTURE v3` + `INFRA v3`) a clôturé la cellule **`P3_A1 = DONE`** (`4 / 12 DONE` avec `P1_A1`, `P2_A1`, `P2_A2`) :

| Dimension `P3_A1` | Valeur Mesurée (`ISO_20261130T194253_2026-10-21.0_benelux_border_corridor_benelux_fr_de`) |
| :--- | :--- |
| **Triplet `(release, dataset, toi)`** | `release=2026-10-21.0`, `dataset=benelux_border_corridor`, `toi=benelux_fr_de` (`BE \| FR \| NL \| LU \| DE`, `EPSG:3035`) |
| **Empreintes `lineage_v1`** | `drop_date=2026-11-26`, `profile=benelux_fr_de__gtfs_peak`, `tiles_hash=dae097261af7ed04`, `gtfs_bundle_hash=8badb9008e84bdf4`, `valhalla_graph_hash=c17ca88bd0faea82`, `cache_res6_hash=a109260a42cb5652` |
| **Empreinte Spatiale** | **`2,682` tuiles `H3 Res 6`**, `552,839` parents `H3 Res 9`, **`17,207,871` aimants `H3 Res 12`** (`17,206,262` lignes TT Matrix Stage `38`) |
| **Durée & Volumes Clés (Warm)** | **`5,205.11 s`** (`1 h 26 m 45 s` total / `5,186.55 s` télémétrie) — anciens stages routage/sondes migrés en `INFRA 50/55` (`511.88 s`, `470.15M` rows, `1,728.7 MB`) ; Stage `37` : `422.58 s` (**`1,451.64M` rows**, `4,921.0 MB`) ; Stage `38` : `742.53 s` (`17.21M` rows, `979.0 MB`) ; Stage `52` : `214.91 s` (`34.42M` rows, `348.2 MB`) ; Total capsule `30,442.5 MB` |
| **Télémétrie RAM / Spill** | Pic `geo-etl` : `58,642.5 MB` (Stage `38`, combiné `~97.4 GB`) ; Stage `37` streaming `O(1)` : **`9,913.9 MB`** ; Spill disque max : `10,805.16 MB` (anciens stages routage/sondes migrés en `INFRA 50/55`) & `9,508.17 MB` (ancien stage morphologie migré en `OVERTURE 50`) |
| **Matrice Crescendo & Dashboard** | **`4 / 12 DONE`** (`P1_A1`, `P2_A1`, `P2_A2`, `P3_A1`) dans `data/metrics/crescendo_matrix.{parquet,report.md}` et `data/metrics/metrics_charts.html` (`43 KB`, `0` URL externe) |

### Prévisions Recalibrées (`make metrics-forecast toi=benelux_fr_de`, `150` runs) & Forensics Stage 52
- **Coûts unitaires médians (`150` runs : `99` ISO, `42` INFRA, `9` OVERTURE)** : ISO `3.94 s/Res6` (`4.15 s/10k Res12`), Cache Res 6 `4.68 s/tuile`, Densité `9,525.07 Res12/Res6`, Disque `29.89 MB/Res6`.
- **4 scénarios de renouvellement (`N = 2,682` Res 6, est. `25,546,241` Res 12)** : `full_rebuild = 6.75 h` (`24,284.7 s`), `gtfs_only = 6.75 h` (`24,281.2 s`, `-0.0 %`), `osm_pbf_only = 6.74 h` (`24,278.7 s`, `-0.0 %`), **`overture_only = 2.94 h`** (`10,580.2 s`, **`-3.81 h` / `-56.4 %`**).
- **Sondes Stage 52 (`make capsule-audit`)** : `PROBE_MONOTONICITY_AND_BOOL_COUNT = OK` (`0` violation / `880` checks), `PROBE_DEAD_HORIZON_PLATEAUS = OK` (`0 / 307` paires), `PROBE_SPATIAL_ORPHANS = WARN` (`850,154` : `transit=460,126`, `pedestrian=390,028` / `9,844,883` peuplées), `PROBE_TERRITORY_STARVATION = WARN` (`8` alertes sur `10/15` zones), `PROBE_DEAD_TARGETS = WARN` (`522 / 472,433` = `0.11 %` sur `2` slugs) — `audit_wide_blind_spots.parquet` (`2.6 KB`) & `02_report_wide_feature_blind_spots.html` (`82 KB`).
- **Widget Interactif (`make capsule-widget`)** : `reports/capsule_widget.html` (**`352.453 MB`**), cellule focus `8c1fa44f5326bff` / `891fa44f533ffff` (`552,839` Res 9, `506` Res 12 focus, `800` pôles, `2,800` cibles, `449` règles).
