# docs/guides/03_valhalla_and_gtfs_baseline.md

# Multimodal Valhalla 3.5.1 Routing Graph, GTFS Transit Baseline, DAG INFRA & Multi-DAG Extension (`v1.61`)

Source: [https://data.gtfs.be](https://data.gtfs.be)

Valhalla `3.5.1` compiles a routable multimodal graph combining the OpenStreetMap road network (`belgium.osm.pbf`) and Belgian public transit schedules (GTFS: `STIB`, `TEC`, `De Lijn`, `SNCB`). Since `v1.61`, the full infrastructure lifecycle is orchestrated by the sovereign **`INFRA` DAG** (`5` stages, `infra_v2` disk layout, deterministic `graph_hash`, atomic `active` symlink swap with rollback, and Fail-Fast `INFRA -> ISO` pre-flight contract). For deep internal invariants (tile levels `0..3`, binary workarounds, HTTP limits and diagnostic commands), see [Guide 24 — Référentiel d'Implémentation Valhalla 3.5.1 & GTFS](docs/guides/24_referentiel_implementation_valhalla_3_5_et_gtfs.md).

---

## 1. Bare-Metal Dual-Valhalla Architecture & `infra_v2` Disk Layout (`docker-compose.yml`)

### Dual-Valhalla Container Topology
The routing tier runs two identical Valhalla `3.5.1` HTTP servers in parallel behind Round-Robin dispatch (`valhalla_api_urls = ["http://valhalla:8002", "http://valhalla-2:8002"]`), mounting `data/infra/valhalla_tiles/active` directly into `/custom_files`:

| Service | Host Port | Internal URL | Image | Runtime & Memory Tuning |
| :--- | :---: | :--- | :--- | :--- |
| **`valhalla`** | `8002:8002` | `http://valhalla:8002` | `ghcr.io/gis-ops/docker-valhalla/valhalla:latest` (`3.5.1`) | `user: "1000:1000"`, `ulimits.nofile = 1048576`, `MALLOC_ARENA_MAX=2`, `GLIBC_TUNABLES=glibc.malloc.trim_threshold=131072:glibc.malloc.mmap_threshold=131072` |
| **`valhalla-2`** | `8003:8002` | `http://valhalla-2:8002` | `ghcr.io/gis-ops/docker-valhalla/valhalla:latest` (`3.5.1`) | `user: "1000:1000"`, `ulimits.nofile = 1048576`, `MALLOC_ARENA_MAX=2`, `GLIBC_TUNABLES=glibc.malloc.trim_threshold=131072:glibc.malloc.mmap_threshold=131072` |

### Strict Separation: Immutable Inputs `data/in/` (`:ro`) vs Compiled Artifacts `data/infra/` (`infra_v2`)
Zero `.log` files are ever written at the `data/` root; all execution logs live inside Time Capsules (`data/runs/INFRA_*/` and `data/runs/ISO_*/`):

```text
IMMUTABLE RAW INPUTS (READ-ONLY :ro)
  data/in/osm/<osm_release>/belgium.osm.pbf           ──► /osm:ro
  data/in/gtfs/<gtfs_release>/{stib,tec,delijn,sncb}  ──► /gtfs_feeds:ro
  (transit_reference_date = "2026-10-13", transit_reference_time = "08:00")
        │
        ▼
DAG INFRA (make infra-activate / make infra -> data/runs/INFRA_<TS>_<osm>_<gtfs>_<toi>/)
  │
  ├──► [00] infra_prep_gtfs
  │      └─► data/infra/gtfs_patched/<gtfs_release>_<ref_date>/
  │            ├── {stib,tec,delijn,sncb}/*.txt       (spatially pruned + universal calendar patch)
  │            └── gtfs_patched_manifest.json
  │
  ├──► [10] infra_build_transit_baseline
  │      └─► data/infra/transit_baseline/<gtfs_release>/
  │            ├── transit_stop_baseline.parquet      (contract_infra_build_transit_baseline.yaml)
  │            ├── transit_route_baseline.parquet     (ZSTD, ROW_GROUP_SIZE=100000)
  │            └── transit_baseline_manifest.json
  │
  ├──► [20] infra_build_valhalla_graph  (isolated UID 1000:1000, deterministic graph_hash)
  │      └─► data/infra/valhalla_tiles/<graph_hash>/
  │            ├── valhalla.json, admin_data/, timezone_data/, transit_tiles/
  │            ├── valhalla_tiles.tar                 (225 tiles: 138 road L0..2 + 87 transit L3)
  │            └── valhalla_tiles_manifest.json
  │
  ├──► [30] infra_swap_and_healthcheck  (fcntl.flock exclusive lock + atomic swap + rollback)
  │      └─► data/infra/valhalla_tiles/active -> <graph_hash>   (atomic symlink, Dual-Valhalla 8002/8003 OK)
  │
  └──► [40] infra_build_isochrones_res9  (fcntl.flock cache write lock + atomic manifest publish)
         ├─► data/infra/valhalla_cache/<graph_hash>/
         │     ├── valhalla_isochrones_res9.parquet   (offline Res 9 isochrones, K=inf [REG-VAL-12])
         │     ├── edges_res11_cache.parquet          (Stage 35 incremental cache [REG-VAL-11])
         │     ├── macro_edges_res9_cache.parquet     (Stage 36 macro edges cache [REG-VAL-11])
         │     ├── transit_probes_res9_cache.parquet  (Stage 36 GTFS /route probes cache)
         │     └── cache_manifest.json
         └─► data/infra/manifests/infra_manifest.json (SSOT contract consumed by ISO pre_flight)
```

---

## 2. Deterministic `graph_hash`, File Locks & 5-Stage `INFRA` DAG (`[GLOBAL-ARC-52]`, `[REG-VAL-10]`, `[REG-VAL-11]`)

### Deterministic `graph_hash` (Zero `path` / Zero `mtime`)
`compute_valhalla_graph_fingerprint()` (`core/utils/execution/exec_valhalla_cache.py`) computes a 16-hex deterministic `graph_hash` (e.g. `f6e25d2d53bb8481`) exclusively from content invariants: `osm_release`, `osm_pbf` size & head/tail `sample_sha256`, `gtfs_release`, `transit_reference_date`, `transit_reference_time`, `gtfs_prune_polygon_sha256`, `gtfs_min_stops_per_trip`, `calendar_patch_window`, `valhalla_cache_schema_version`, `mjolnir_max_cache_size`, `valhalla_workarounds`, and sorted CSV hashes (`gtfs_sources_cfg.csv`, `gtfs_route_types_cfg.csv`, `valhalla_routing_profiles_cfg.csv`). Absolute paths and filesystem `mtime` are strictly excluded so identical inputs always yield the exact same `graph_hash` across hosts and rebuilds.

### The 5 Stages of the `INFRA` DAG (`config/ini/00_infra_dag.ini`)
1. **`00` — `infra_prep_gtfs` (`core/logic_infra_prep_gtfs.py`)**: extracts raw archives from `data/in/gtfs/<gtfs_release>/` in read-only mode, applies spatial pruning (`global.gtfs_prune_polygon_wkt`) and the Universal Time Travel Calendar Patch (`[REG-GEN-DAT-01]`) via `GtfsPrunerMixin`, and atomically writes `gtfs_patched_manifest.json`.
2. **`10` — `infra_build_transit_baseline` (`core/logic_infra_build_transit_baseline.py`)**: materializes `transit_stop_baseline.parquet` and `transit_route_baseline.parquet` under `data/infra/transit_baseline/<gtfs_release>/` validated against `config/contracts/contract_infra_build_transit_baseline.yaml` (`[REG-GTFS-01]`, `[GLOBAL-ARC-36]`, `[GLOBAL-ARC-43]`), plus `transit_baseline_manifest.json`.
3. **`20` — `infra_build_valhalla_graph` (`core/logic_infra_build_valhalla_graph.py`)**: compiles the full graph in an isolated `data/infra/valhalla_tiles/<graph_hash>/` directory under **UID `1000:1000`** (eliminating legacy UID `59999` root/permission issues) in strict order `valhalla_build_config -> build-support -> build-transit (L3) -> build-tiles (/tmp/vbt + 0x4004 cleanup) -> valhalla_build_extract` (`[REG-VAL-10]`), and writes `valhalla_tiles_manifest.json`.
4. **`30` — `infra_swap_and_healthcheck` (`core/logic_infra_swap_and_healthcheck.py`)**: acquires an exclusive `fcntl.flock` lock (`core/utils/execution/exec_infra_locks.py`), performs an **atomic symlink swap** (`data/infra/valhalla_tiles/active -> <graph_hash>`), recreates `valhalla` and `valhalla-2`, and runs blocking multimodal health probes (`/transit_available` + `/route` `multimodal`, `[REG-VAL-06]`). On healthcheck failure, it **automatically rolls back** the `active` symlink to the previous healthy `graph_hash` and re-raises a tagged error.
5. **`40` — `infra_build_isochrones_res9` (`core/logic_infra_build_isochrones_res9.py`)**: acquires `valhalla_cache_write_lock` (`fcntl.flock`), builds or reuses `valhalla_isochrones_res9.parquet` (`[REG-VAL-12]`), optionally prunes obsolete cache directories, and atomically publishes `data/infra/manifests/infra_manifest.json`.

### Physical Overture `standard_gauge` Rail Replacement (`[REG-DL-01]`, `[REG-DL-02]`)
In DAG `ISO` Stage `00` (`ingest_overture_transit`), `hygiene_rule_enum = GTFS_STANDARD_GAUGE_RAIL_REPLACE` (`core/sql/ingest_overture_transit/01_standard_gauge_rail_fallback.sql`) purges coarse GTFS rail chords for operators with `rail_fallback_mode = OVERTURE_STANDARD_GAUGE` and injects physical Overture `transportation_segment` tracks (`subtype = 'rail'`, `class = 'standard_gauge'`) within a BBOX halo around the active TOI.

---

## 3. Fail-Fast `INFRA -> ISO` Contract & Official Operational CLI (`[GLOBAL-ARC-14]`, `[TOOL-DEVEX-01]`)

### Blocking `INFRA -> ISO` Pre-Flight Guard (`core/utils/dag/infra_preflight_guard.py`)
Before executing any `ISO` stage (or any DAG declaring `requires_infra_preflight = true`), `verify_infra_preflight()` (invoked under shared `infra_read_lock()` in `main.py`) enforces 5 blocking checks (`[GLOBAL-ARC-14]`):
1. Presence, JSON validity, required keys, and `schema_version == "infra_v2"` of `data/infra/manifests/infra_manifest.json`;
2. Exact equality between `manifest["graph_hash"]` (plus `osm_release`/`gtfs_release`/`transit_reference_date`/`transit_reference_time`), the non-dangling `active` symlink target (`data/infra/valhalla_tiles/active`), and the live `compute_valhalla_graph_fingerprint(config)`;
3. Presence of mandatory `transit_baseline_manifest.json` and `transit_stop_baseline.parquet` / `transit_route_baseline.parquet` with $O(1)$ Parquet footer & manifest concordance (when Stage `00` is active with transit enabled);
4. Presence of `valhalla_isochrones_res9.parquet` ($O(1)$ non-empty footer) and `active_toi` BBOX coverage in `isochrones_coverage_tois` (when Stages `35` or `52` are active with isochrones enabled);
5. Live Dual-Valhalla multimodal health (`valhalla:8002` and `valhalla-2:8002`) when routing stages `35`/`36` are active.

### Official `INFRA` & `ISO` Commands (`makefiles/01_pipeline_devex.mk`, `makefiles/02_datalake_valhalla.mk`)
```bash
# 1. Inspect current infra_v2 state & run blocking health check
make infra-status
make infra-check

# 2. One-shot migration from legacy layout (supports dry_run=1 and rollback=1)
make infra-migrate

# 3. Activate and execute the sovereign INFRA DAG (generates data/runs/INFRA_<TS>_.../)
make infra-activate aliases="0-40" toi=brussels
make infra
# Partial fast swap + isochrones refresh:
make infra-activate aliases="30,40" toi=brussels && make infra
make capsule-inspect dag=infra

# 4. Activate and execute the ISO DAG with BBOX inclusion guard (toi <= dataset) [TOOL-DEVEX-05]
make activate aliases="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl
make capsule-inspect

# 5. Prune obsolete fingerprinted cache directories (or all=1 to wipe active) [REG-VAL-11]
make prune-valhalla-cache

# 6. Overture Data Lake fetch, audit & streaming validation export
make fetch-overture dataset=brussels
make audit-overture dataset=brussels samples=3
make export_validate dag=iso incl="18,21,25,35,38,52"
```

> **Migration Note (Deprecated Legacy Aliases)**: Legacy standalone targets (`prep-transit`, `build-valhalla`, `start-valhalla`, `check-valhalla`, `build-valhalla-isochrones`) are deprecated wrappers kept only for transitional compatibility (`makefiles/02_datalake_valhalla.mk`); legacy `clean-valhalla` (UID `59999`) and flat `data/valhalla_tiles/` / `data/in/valhalla_cache/` / `data/in/transit_baseline/` paths are replaced by `make infra` and `data/infra/`.

---

## 4. *N*-DAG Extension Pattern: Adding a Future 3rd Acquisition DAG `OVERTURE_*` (`[GLOBAL-ARC-52]`)

The `v1.61` Multi-DAG registry (`core/utils/dag/dag_registry.py`) is 100% configuration-driven. Adding a 3rd sovereign DAG (for example an `OVERTURE_*` acquisition DAG) requires **zero code modification** to `main.py`, `config/settings.py`, `core/utils/dag/dag_dispatcher_runner.py`, `tools/audit_workspace.py`, `tools/inspect_capsule.py`, `tools/generate_docs.py`, or `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py`:

1. **Register the DAG in `config/ini/00_global.ini`**:
   - Append `"overture"` to `[dags].registry = ["iso", "infra", "overture"]`;
   - Add section `[dags.overture]` declaring `prefix = OVERTURE`, `order_key = overture_dag.execution_order`, `run_id_fields = ["ingest_overture_transit.overture_release", "global.active_toi"]`, and `requires_infra_preflight = false`.
2. **Declare the stage order in `00_overture_dag.ini`** (`config/ini/<dag>_dag.ini`):
   - Define `[overture_dag]` with `execution_order = [{"idx": 0, "id": "<stage_id>"}, ...]`, plus one `config/ini/<stage_id>.ini` per stage.
3. **Implement stages & SSOT contracts**:
   - Create `core/logic_<stage_id>.py`, `executors/exec_<stage_id>.py`, `config/contracts/contract_<stage_id>.yaml`, and `docs/v1.62/yaml/pipeline/<stage_id>.yaml` with `dag: "overture"`.
4. **Expose DevEx shortcuts (`makefiles/01_pipeline_devex.mk`)**:
   - Add thin targets `make overture` (`python main.py --dag overture`) and `make overture-activate` (`python tools/toggle_aliases.py --dag overture ...`).
   - All downstream tooling (`tools/audit_workspace.py`, `tools/inspect_capsule.py`, `tools/generate_docs.py`, `pipeline.html` / `configuration.html` Multi-DAG grouping, and `test_GLOBAL_ARC_30_pipeline_ini_sync.py`) discovers the new DAG automatically from `[dags].registry`.

---

## 5. Valhalla & `INFRA` Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `[GLOBAL-ARC-14]` `infra_manifest.json` missing or `graph_hash` mismatch | Active `ISO` config points to an OSM/GTFS release or CSV state not yet compiled by `INFRA`. | Run `make infra-status`, then `make infra-activate aliases="0-40" toi=<toi> && make infra` and verify with `make infra-check`. |
| `std::bad_array_new_length` during Transit build | Corrupted or unpatched GTFS calendar. | Run `make infra-activate aliases="0-40" && make infra` so `00 infra_prep_gtfs` applies the universal calendar patch. |
| `SIGSEGV` (`exit 139`) in `TransitBuilder::Build` | Isolated GTFS stop `> 500 m` from a Level `2` pedestrian edge. | Stage `20` (`infra_build_valhalla_graph`) automatically applies the temporary `/tmp/vbt` patch (`offset 2705487`, `-4789`). See Guide `24`. |
| `istransit: false` or `/route` `multimodal` `HTTP 400` | Level `3` transit tiles disconnected or unhealthy container after swap. | Stage `30` (`infra_swap_and_healthcheck`) automatically rolls back `active` on failure; inspect `data/runs/INFRA_*/` with `make capsule-inspect dag=infra`. |
| `ValueError: [GLOBAL-CFG-2] [TOOL-DEVEX-05] TOI '...' BBOX is not contained within dataset '...' BBOX` | Selected Overture `dataset` does not cover 100% of `toi` in `make activate` (`--dag iso`). | Pass a covering `dataset` (e.g. `dataset=belgium`) or omit `dataset=` to auto-deduce it. (Not required for `make infra-activate`.) |
