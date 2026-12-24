# docs/guides/infra/valhalla_and_gtfs_baseline.md

# Multimodal Valhalla 3.5.1 Routing Graph, GTFS Transit Baseline, DAG INFRA (`infra_v3`) & Multi-DAG Extension

Source: [https://data.gtfs.be](https://data.gtfs.be)

Valhalla `3.5.1` compiles a routable multimodal graph combining the OpenStreetMap road network (`belgium.osm.pbf` or merged cross-border bundles via `config/csv/osm_sources_cfg.csv`) and multi-country public transit schedules (GTFS: `13` active operators `BE/LU/FR/NL/DE` under profile `benelux_fr_de__gtfs_peak` / `benelux_fr_de__gtfs_offpeak`). The full infrastructure lifecycle is orchestrated by the sovereign **`INFRA` DAG** (`9` stages: `00, 05, 10, 20, 30, 40, 45, 50, 55`, **`infra_v3`** disk layout & **`h3_res6_v3`** cache, tri-fingerprint `gtfs_bundle_hash` / `tiles_hash` / `profile_id`, multi-operator versioned GTFS catalog with explicit non-silent fallback, immutable revision history `manifests/revisions/REV_*.json`, zero-downtime `make infra-promote` / $O(1)$ `make infra-rollback`, and Fail-Fast `INFRA -> ISO` pre-flight contract enabling `0`-HTTP `ISO` runs). For deep internal invariants, see [Référentiel d'Implémentation Valhalla 3.5.1 & GTFS](docs/guides/infra/referentiel_implementation_valhalla_3_5_et_gtfs.md) and for full cross-border activation (`benelux_fr_de`, `EPSG:3035`), see [Activation Multi-Pays Transfrontalière](docs/guides/infra/activation_multi_pays_transfrontaliere.md).

---

## 1. Bare-Metal Dual-Valhalla Architecture & `infra_v3` Disk Layout (`docker-compose.yml`)

### Dual-Valhalla Container Topology
The routing tier runs two identical Valhalla `3.5.1` HTTP servers in parallel behind Round-Robin dispatch (`valhalla_api_urls = ["http://valhalla:8002", "http://valhalla-2:8002"]`), mounting `data/infra/valhalla_tiles/active` in read-only mode (`:ro`) directly into `/custom_files`:

| Service | Host Port | Internal URL | Image | Runtime & Memory Tuning |
| :--- | :---: | :--- | :--- | :--- |
| **`valhalla`** | `8002:8002` | `http://valhalla:8002` | `ghcr.io/gis-ops/docker-valhalla/valhalla:latest` (`3.5.1`) | `user: "1000:1000"`, `mem_limit: 20g`, `VALHALLA_CONCURRENCY=14` (Dual-Valhalla `2x14`), runtime `jq` patch (`/custom_files/valhalla.json -> /tmp/valhalla_runtime.json`, `thor.clear_reserved_memory=true`, `mjolnir.max_cache_size=2147483648`), `ulimits.nofile = 1048576`, `MALLOC_ARENA_MAX=4`, `GLIBC_TUNABLES=glibc.malloc.trim_threshold=131072:glibc.malloc.mmap_threshold=131072` |
| **`valhalla-2`** | `8003:8002` | `http://valhalla-2:8002` | `ghcr.io/gis-ops/docker-valhalla/valhalla:latest` (`3.5.1`) | `user: "1000:1000"`, `mem_limit: 20g`, `VALHALLA_CONCURRENCY=14` (Dual-Valhalla `2x14`), runtime `jq` patch (`/custom_files/valhalla.json -> /tmp/valhalla_runtime.json`, `thor.clear_reserved_memory=true`, `mjolnir.max_cache_size=2147483648`), `ulimits.nofile = 1048576`, `MALLOC_ARENA_MAX=4`, `GLIBC_TUNABLES=glibc.malloc.trim_threshold=131072:glibc.malloc.mmap_threshold=131072` |

### Strict Separation: Immutable Inputs `data/in/` (`:ro`) vs Compiled Artifacts `data/infra/` (`infra_v3`)
Zero `.log` files are ever written at the `data/` root; all execution logs live inside DAG-partitioned Time Capsules (`data/runs/infra/INFRA_*/`, `data/runs/iso/ISO_*/`, `data/runs/overture/OVERTURE_*/`, `data/runs/exports/EXP_*/`):

```text
IMMUTABLE RAW INPUTS (READ-ONLY :ro) & CSV SSOT (28 CSV tables)
  data/in/osm/<osm_release>/*.osm.pbf                           ──► /osm:ro (mono-PBF or osmium merge -> data/infra/osm_merged/<osm_release>/<osm_bundle_id>.osm.pbf)
  data/in/gtfs/<operator_release_tag|fallback_release_tag>/...  ──► /gtfs_feeds:ro
  config/csv/osm_sources_cfg.csv (9 cols) + gtfs_sources_cfg.csv (19 cols) + gtfs_prune_polygons_cfg.csv (7 cols) + gtfs_profiles_cfg.csv (13 cols) + valhalla_routing_profiles_cfg.csv (17 cols)
        │
        ▼
DAG INFRA (make infra-activate profile=<profile_id> && make infra -> data/runs/infra/INFRA_<TS>_<osm>_<profile>_<toi>/)
  │
  ├──► [00] infra_audit_drop  (READ_ONLY pre-flight audit of raw drop, profiles, dry-run hashes & H3 Res 6 Crescendo plan)
  │      └─► <INFRA_capsule>/00_infra_audit_drop/infra_audit_drop_report.parquet + reports/infra_audit_drop_report.txt (0 writes in data/infra/)
  │
  ├──► [05] infra_prep_gtfs  (multi-operator resolution + traced fallback + spatial pruning + calendar patch)
  │      └─► data/infra/gtfs_patched/<gtfs_bundle_hash>/
  │            ├── {stib,tec,delijn,sncb}/*.txt                 (pruned by prune_polygon_scope + calendar patch)
  │            └── gtfs_patched_manifest.json                   (schema_version="infra_v3", operators_resolved)
  │
  ├──► [10] infra_build_transit_baseline
  │      └─► data/infra/transit_baseline/<gtfs_bundle_hash>/
  │            ├── transit_stop_baseline.parquet                (contract_infra_build_transit_baseline.yaml)
  │            ├── transit_route_baseline.parquet               (ZSTD, ROW_GROUP_SIZE=100000)
  │            └── transit_baseline_manifest.json               (schema_version="infra_v3", files sha256)
  │
  ├──► [20] infra_build_valhalla_graph  (isolated UID 1000:1000, decoupled tiles_hash)
  │      └─► data/infra/valhalla_tiles/<tiles_hash>/
  │            ├── valhalla.json, admin_data/, timezone_data/, transit_tiles/
  │            ├── valhalla_tiles.tar                           (225 tiles: 138 road L0..2 + 87 transit L3)
  │            └── valhalla_tiles_manifest.json                 (schema_version="infra_v3", stop_times_window)
  │
  ├──► [30] infra_swap_and_healthcheck  (fcntl.flock exclusive lock + atomic swap + rollback)
  │      └─► data/infra/valhalla_tiles/active -> <tiles_hash>   (atomic symlink, Dual-Valhalla 8002/8003 OK)
  │
  ├──► [40/45] infra_build_isochrones_res9 & infra_build_transit_isochrones (incremental H3 Res 6 pyramids, h3_res6_v3)
  ├──► [50]    infra_build_routing_pillars (shared sparse Res 11 & macro Res 9 matrix pillars, h3_res6_v3)
  └──► [55]    infra_build_transit_probes (multimodal /route probes outside iso60 + atomic manifest publish)
         ├─► data/infra/valhalla_cache/<osm_bundle_id>__<osm_graph_hash>/                   (cache_layout="h3_res6_v3")
         │     ├── shared_isochrones/<15-hex>__shared_isochrones__<osm_hash8>.parquet       (road-only INFRA 40 pyramid [REG-VAL-12])
         │     ├── shared_routing/
         │     │     ├── edges_res11_cache/<15-hex>__edges_res11__<osm_hash8>.parquet       (shared non-transit INFRA 50 pillars [REG-VAL-11])
         │     │     └── macro_edges_res9_cache/<15-hex>__macro_edges_res9__<osm_hash8>.parquet (shared macro INFRA 50 pillars [REG-VAL-11])
         │     ├── cache_manifest.json                                                      (schema_version="infra_v3", cache_layout="h3_res6_v3")
         │     └── profiles/<profile_id>__<gtfs_bundle_hash>/
         │           ├── transit_isochrones/<15-hex>__transit_isochrones__<gtfs_hash8>.parquet (profile-isolated INFRA 45 transit pyramid [REG-VAL-12])
         │           ├── transit_probes_res9_cache/<15-hex>__transit_probes_res9__<gtfs_hash8>.parquet (profile-isolated INFRA 55 /route probes)
         │           ├── infra_targets/                                                     (profile-scoped transit NMS & infra target snapshots)
         │           └── profile_cache_manifest.json                                        (cache_layout="h3_res6_v3", tiles complete/partial)
         └─► data/infra/manifests/
               ├── revisions/REV_<TS>_<profile_id>_<tiles_hash>.json    (append-only immutable history)
               ├── profiles/<profile_id>.json                           (latest compiled snapshot per profile)
               └── infra_manifest.json                                  (active pointer consumed by ISO pre_flight)
         └─► data/infra/maps/                                           (4 geojson.io diagnostic maps [TOOL-DEVEX-02])
               ├── 01_profiles_bboxes.geojson                           (active GTFS profile prune polygons & hashes)
               ├── 02_toi_perimeters_crescendo.geojson                  (active TOIs ordered by scale_order 1..6 + admin clip)
               ├── 03_<profile_id>__<tiles_hash>_coverage.geojson       (H3 Res 6 cache coverage: green cached / red missing)
               └── 04_osm_and_overture_footprints.geojson               (OSM prepared BBOX, Overture datasets, TOI & halo)
```

---

## 2. Tri-Fingerprint `infra_v3`, Temporal Profiles & Multi-Operator GTFS Catalog (`[GLOBAL-ARC-52]`, `[REG-GEN-DAT-01]`, `[REG-GTFS-01]`, `[REG-VAL-11]`)

### Tri-Fingerprint `infra_v3` (Zero `path`, Zero `mtime`, Intra-Day Graph Reuse)
1. **`gtfs_bundle_hash`** (`compute_gtfs_bundle_fingerprint()` in `core/utils/execution/exec_gtfs_profiles.py`): deterministic 16-hex hash of `transit_reference_date`, `prune_polygon_scope`, `polygon_wkt_sha256`, `gtfs_min_stops_per_trip`, `calendar_patch_window`, `stop_times_window`, CSV hashes (`gtfs_sources_cfg.csv`, `gtfs_route_types_cfg.csv`), and sorted `operators_resolved` (`feed_sha256`, `resolved_release_tag`, `used_fallback`). **`transit_reference_time` is strictly excluded** when `stop_times_window == "ALL_DAY"`.
2. **`tiles_hash` (alias `graph_hash`)** (`compute_valhalla_graph_fingerprint()` in `core/utils/execution/exec_valhalla_cache.py`): deterministic 16-hex hash of `osm_release`, `osm_pbf` size & head/tail `sample_sha256`, `gtfs_bundle_hash`, `valhalla_cache_schema_version`, `mjolnir_max_cache_size`, `valhalla_workarounds`, and `valhalla_routing_profiles_cfg.csv`. Two intra-day profiles sharing the same date and `ALL_DAY` window (e.g. `weekday_peak_0800` and `weekday_offpeak_1400`) produce the **exact same `tiles_hash`** — enabling **0 Valhalla recompilation** and **0 Docker restart** when switching profiles!
3. **`profile_id`** (`config/csv/gtfs_profiles_cfg.csv`, `13` cols, FK `prune_polygon_scope -> config/csv/gtfs_prune_polygons_cfg.csv`): isolates temporal artifacts (`transit_isochrones/`, `transit_probes_res9_cache/`, `infra_targets/`, `profile_cache_manifest.json`) under `data/infra/valhalla_cache/<osm_bundle_id>__<osm_graph_hash>/profiles/<profile_id>__<gtfs_bundle_hash>/` while mutualizing non-transit road caches (`shared_isochrones/`, `shared_routing/{edges_res11_cache,macro_edges_res9_cache}/`) at `<osm_bundle_id>__<osm_graph_hash>/` (`cache_layout = "h3_res6_v3"`).

### Multi-Operator Multi-Version Catalog & Traced Non-Silent Fallback (`core/utils/execution/exec_gtfs_catalog.py`)
`config/csv/gtfs_sources_cfg.csv` (`19` columns) declares per-operator `operator_release_tag`, `fallback_release_tag`, `valid_from`, `valid_to`, and `prune_polygon_scope`. `GtfsCatalogMixin.resolve_operator_gtfs_source()` validates structural feed quality (`stops.txt`, `routes.txt`, `trips.txt`, `stop_times.txt`, `calendar*.txt`, date coverage, minimum stop count) on the primary release tag; if invalid or missing, it falls back **explicitly** to `fallback_release_tag` (`used_fallback = True`, `WARNING` logged and persisted in `gtfs_patched_manifest.json["operators_resolved"]`). If both fail, it raises a tagged Fail-Fast error (`[REG-GTFS-01] [GLOBAL-ARC-27]`).

### The 9 Stages of the `INFRA` DAG (`config/ini/infra_dag.ini`)
1. **`00` — `infra_audit_drop` (`core/logic_infra_audit_drop.py`)**: strictly `READ_ONLY` pre-flight audit of the raw monthly drop (OSM/GTFS integrity & 5-country coverage, active profiles, dry-run `gtfs_bundle_hash` / `tiles_hash` simulation, and `H3 Res 6` Crescendo plan ordered by `scale_order` `1..6`, also runnable via `make infra-audit`).
2. **`05` — `infra_prep_gtfs` (`core/logic_infra_prep_gtfs.py`)**: resolves multi-operator feeds via `GtfsCatalogMixin`, applies per-operator `prune_polygon_scope` pruning and the Universal Time Travel Calendar Patch (`[REG-GEN-DAT-01]`) into `data/infra/gtfs_patched/<gtfs_bundle_hash>/`, and writes `gtfs_patched_manifest.json`.
3. **`10` — `infra_build_transit_baseline` (`core/logic_infra_build_transit_baseline.py`)**: materializes ZSTD `transit_stop_baseline.parquet` and `transit_route_baseline.parquet` under `data/infra/transit_baseline/<gtfs_bundle_hash>/` validated against `config/contracts/contract_infra_build_transit_baseline.yaml` (`[REG-GTFS-01]`, `[GLOBAL-ARC-36]`, `[GLOBAL-ARC-43]`).
4. **`20` — `infra_build_valhalla_graph` (`core/logic_infra_build_valhalla_graph.py`)**: compiles the full graph in `data/infra/valhalla_tiles/<tiles_hash>/` under **UID `1000:1000`** (`valhalla_build_config -> build-support -> build-transit (L3) -> build-tiles (/tmp/vbt + 0x4004 cleanup) -> valhalla_build_extract`, `[REG-VAL-10]`), and writes `valhalla_tiles_manifest.json`.
5. **`30` — `infra_swap_and_healthcheck` (`core/logic_infra_swap_and_healthcheck.py`)**: acquires exclusive `fcntl.flock` (`core/utils/execution/exec_infra_locks.py`), swaps `data/infra/valhalla_tiles/active -> <tiles_hash>`, recreates `valhalla` & `valhalla-2` only if needed, and runs blocking multimodal health probes (`/transit_available` + `/route` `multimodal` using `resolve_active_gtfs_profile`, `[REG-VAL-06]`), auto-rolling back on failure.
6. **`40` — `infra_build_isochrones_res9` (`core/logic_infra_build_isochrones_res9.py`)**: builds or reuses road-only (`walk`, `bike`, `auto`) isochrone pyramid `h3_res6_v3` partitions (`shared_isochrones`, `[REG-VAL-12]`) under `valhalla_cache_write_lock`.
7. **`45` — `infra_build_transit_isochrones` (`core/logic_infra_build_transit_isochrones.py`)**: builds or reuses profile-scoped `transit` isochrone pyramid `h3_res6_v3` partitions (`transit_isochrones`, `[REG-VAL-12]`).
8. **`50` — `infra_build_routing_pillars` (`core/logic_infra_build_routing_pillars.py`)**: compiles sparse `Res 11` and macro `Res 9` Valhalla matrix pillars (`edges_res11_cache`, `macro_edges_res9_cache`) in `h3_res6_v3` (`valhalla_io_workers = 28`, `valhalla_timeout_sec = 45`, `h3_res6_wave_size = 64`, `pillars_memory_limit_gb = 44`, inter-wave `DROP TABLE`) and defers manifest publication to Stage `55`.
9. **`55` — `infra_build_transit_probes` (`core/logic_infra_build_transit_probes.py`)**: runs `/route` `multimodal` probes (`transit_probes_res9_cache`, outside `iso60`, `tt <= 7200s`, `ratio <= 50x`) on a fresh DuckDB connection (`valhalla_io_workers = 28`, `valhalla_timeout_sec = 45`, `h3_res6_wave_size = 64`, `probes_memory_limit_gb = 16`) and atomically publishes `revisions/REV_*.json`, `profiles/<profile_id>.json`, and `infra_manifest.json`.

### Physical Overture `standard_gauge` Rail Replacement (`[REG-DL-01]`, `[REG-DL-02]`)
In DAG `ISO` Stage `15` (`enrich_gtfs_layer_res12`), `hygiene_rule_enum = GTFS_STANDARD_GAUGE_RAIL_REPLACE` (`core/sql/enrich_gtfs_layer_res12/01_gtfs_snapping_and_nuisances.sql`) purges coarse GTFS rail chords for operators with `rail_fallback_mode = OVERTURE_STANDARD_GAUGE` and injects physical Overture `transportation_segment` tracks (`subtype = 'rail'`, `class = 'standard_gauge'`) within a BBOX halo around the active TOI.

---

## 3. Fail-Fast `INFRA -> ISO` Contract (`infra_v3`) & Official Operational CLI (`[GLOBAL-ARC-14]`, `[TOOL-DEVEX-01]`)

### Blocking `INFRA -> ISO` Pre-Flight Guard (`core/utils/dag/infra_preflight_guard.py`)
Before executing any `ISO` stage (`requires_infra_preflight = true`), `verify_infra_preflight()` (under shared `infra_read_lock()` in `main.py`) enforces blocking `infra_v3` checks (`[GLOBAL-ARC-14]`, `0` Valhalla HTTP required in `ISO` v3 -> Dual-Valhalla can be stopped via `make valhalla-stop` `[OPS-VALHALLA-MEM]`):
1. Presence, JSON validity, required keys, and `schema_version == "infra_v3"` of `data/infra/manifests/infra_manifest.json`;
2. Exact equality between `manifest["tiles_hash"]`, `manifest["gtfs_bundle_hash"]`, `manifest["active_gtfs_profile"]`, the non-dangling `active` symlink target (`data/infra/valhalla_tiles/active`), and the live `resolve_valhalla_cache_paths(config)` tri-fingerprint;
3. Presence of `transit_baseline/<gtfs_bundle_hash>/transit_baseline_manifest.json` and ZSTD `transit_*_baseline.parquet` with $O(1)$ Parquet footer & manifest concordance (when `ISO 15` `enrich_gtfs_layer_res12` is active);
4. Presence and exact `required_h3_res6` coverage of the `5` `h3_res6_v3` partitioned tables (`shared_isochrones`, `transit_isochrones`, `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache` via `verify_infra_v3_pillars_preflight` when `ISO 37/38/52` are active).

### Official `INFRA` & `ISO` Commands (`makefiles/02_dag_infra.mk`, `makefiles/03_dag_iso.mk`)
```bash
# 1. Pre-flight READ_ONLY drop audit, current infra_v3 state, H3 Res 6 cache status & blocking health check
make infra-audit drop=2026-11-26
make infra-audit drop=2026-11-26 profile=benelux_fr_de__gtfs_peak
make infra-status
make infra-cache-status toi=brussels
make infra-check

# 2. Lossless disk migrations (legacy infra layouts -> infra_v3 partitioned H3 Res 6 cache via os.replace())
make infra-migrate to_h3_res6=1 dry_run=1
make infra-migrate to_h3_res6=1
make infra-migrate to_h3_res6_v2=1 dry_run=1
make infra-migrate to_h3_res6_v2=1
make infra-migrate to_h3_res6_v2=1 rollback=1

# 3. Incremental multi-TOI workflow (uccle_churchill -> brussels -> belgium: only missing H3 Res 6 tiles are computed!)
make infra-activate stages="40" toi=uccle_churchill profile=weekday_peak_0800 && make infra
make infra-activate stages="40" toi=brussels profile=weekday_peak_0800 && make infra
make infra-activate stages="40" toi=belgium profile=weekday_peak_0800 && make infra
# Compile a second intra-day profile (0 Valhalla rebuild, 0 Docker restart — Stage 40 only):
make infra-activate stages="40" toi=brussels profile=weekday_offpeak_1400 && make infra
make capsule-inspect dag=infra

# 4. Zero-downtime profile promotion & O(1) revision rollback (0 Docker restart if tiles_hash unchanged)
make infra-promote profile=weekday_offpeak_1400
make infra-rollback
make infra-promote rev=REV_20261125T083000_weekday_peak_0800_8f8e102a8e5d2ab3

# 5. Activate and execute the ISO DAG with profile selection & BBOX inclusion guard (toi <= dataset) [TOOL-DEVEX-05]
make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels profile=weekday_peak_0800 && make etl
make capsule-inspect

# 6. Selective H3 Res 6 cache purge (tile, profile, table or all=1) & stale fingerprint pruning [REG-VAL-11]
make infra-cache-purge h3_res6=861fa46ffffffff dry_run=1
make prune-valhalla-cache

# 7. Export the 4 geojson.io diagnostic maps into data/infra/maps/ [TOOL-DEVEX-02]
# Automatically refreshed after INFRA Stage 40 (infra_build_isochrones_res9) and at the end of ISO DAG (main.py)
make infra-map
make infra-map profile=benelux_fr_de__gtfs_peak

# 8. Recreate calibrated Dual-Valhalla containers under infra_swap_lock & verify multimodal probes [REG-VAL-10] [REG-VAL-06]
make valhalla-restart
make valhalla-restart && make infra-status
```

---

## 4. Live `4`-DAG / `29`-Stage Registry & Generic *N*-DAG Extension Pattern (`[GLOBAL-ARC-52]`)

The Multi-DAG registry (`core/utils/dag/dag_registry.py`) is 100% configuration-driven and operates **`4` sovereign DAGs / `29` stages** declared in `config/ini/global_dags.ini` (`[dags].registry = ["iso", "infra", "overture", "exports"]`):
- **`overture`** (`9` stages `00..60`, `config/ini/overture_dag.ini`, `engine_profile = overture_aggressive`, `requires_*_preflight = false`),
- **`infra`** (`9` stages `00..55`, `config/ini/infra_dag.ini`, `engine_profile = infra_aggressive`, `requires_overture_preflight = true`, `requires_footprint_preflight = true`),
- **`iso`** (`7` stages `15..52`, `config/ini/global_dags.ini`, `engine_profile = iso_aggressive`, `requires_infra_preflight = true`, `requires_overture_preflight = true`, `requires_footprint_preflight = true`),
- **`exports`** (`4` stages `10..40`, `config/ini/exports_dag.ini`, `engine_profile = exports_aggressive`, `requires_iso_parent_preflight = true`).

Adding any further sovereign DAG (`<dag_id>`) follows the exact same generic *N*-DAG pattern with **zero code modification** to `main.py`, `config/settings.py`, `core/utils/dag/dag_dispatcher_runner.py`, `tools/audit_workspace.py`, `tools/inspect_capsule.py`, `tools/generate_docs.py`, or `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py`:
1. **Register the DAG in `config/ini/global_dags.ini`**: append `"<dag_id>"` to `[dags].registry` and declare `[dags.<dag_id>]` (`prefix`, `order_key`, `run_id_fields`, `engine_profile = <dag_id>_aggressive`, and `requires_*_preflight` flags).
2. **Declare the stage order in `config/ini/<dag_id>_dag.ini`** + one `config/ini/<stage_id>.ini` per stage.
3. **Implement stages & SSOT contracts**: `core/logic_<stage_id>.py`, `executors/exec_<stage_id>.py`, `config/contracts/contract_<stage_id>.yaml`, and `docs/ssot/yaml/pipeline/<stage_id>.yaml` with `dag: "<dag_id>"`.
4. **Expose DevEx shortcuts (`makefiles/*.mk`)**: `make <dag_id>` / `make <dag_id>-activate`.

---

## 5. Valhalla & `INFRA` (`infra_v3`) Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `[GLOBAL-ARC-14]` `infra_manifest.json` `infra_v3` mismatch (`tiles_hash`/`gtfs_bundle_hash`/`active_gtfs_profile`) | Active `ISO` profile or CSV/OSM/GTFS state differs from `infra_manifest.json`. | Run `make infra-status`. If the target profile is already compiled, run `make infra-promote profile=<id>`; otherwise run `make infra-activate stages="0-55" toi=<toi> profile=<id> && make infra`. |
| `[REG-GTFS-01]` Operator GTFS feed missing/invalid | Both `operator_release_tag` and `fallback_release_tag` failed quality checks. | Check `data/in/gtfs/<tag>/<folder_name>` and `config/csv/gtfs_sources_cfg.csv` (`valid_from`/`valid_to`). |
| `SIGSEGV` (`exit 139`) in `TransitBuilder::Build` | Isolated GTFS stop `> 500 m` from a Level `2` pedestrian edge. | Stage `20` (`infra_build_valhalla_graph`) automatically applies the temporary `/tmp/vbt` patch (`offset 2705487`, `-4789`). See [Référentiel d'Implémentation Valhalla 3.5.1 & GTFS](docs/guides/infra/referentiel_implementation_valhalla_3_5_et_gtfs.md). |
| `istransit: false` or `/route` `multimodal` `HTTP 400` | Level `3` transit tiles disconnected or unhealthy container after swap. | Stage `30` (`infra_swap_and_healthcheck`) and `make infra-promote` automatically roll back `active` on failure; inspect with `make infra-status` and `make capsule-inspect dag=infra`. |
| `ValueError: [GLOBAL-CFG-2] [TOOL-DEVEX-05]` Spatial truncation guard | Selected Overture `dataset` (+ its halo) does not cover 100% of `toi + halo_buffer_km` in `make iso-activate` (`--dag iso`). | Pass a covering `dataset` (e.g. `dataset=arlon_luxembourg`, `dataset=benelux_border_corridor` or `dataset=belgium`) or omit `dataset=` to auto-deduce it. See [Activation Multi-Pays Transfrontalière](docs/guides/infra/activation_multi_pays_transfrontaliere.md). |
| Dual-Valhalla anonymous RAM retention (`> 18 GB` / container) or stale runtime config | Valhalla `3.5.1` retains `~550 MB/worker` of `EdgeLabel` buffers when `thor.clear_reserved_memory=false` or runs with `nproc` workers (`32`). | Ensure `docker-compose.yml` uses the `jq` runtime patch (`/tmp/valhalla_runtime.json`, `VALHALLA_CONCURRENCY=14`, `mem_limit: 20g`, `MALLOC_ARENA_MAX=4`, `mjolnir.max_cache_size=2147483648`) and run `make valhalla-restart && make infra-status` (preserves `:ro` tiles and `tiles_hash`). |
