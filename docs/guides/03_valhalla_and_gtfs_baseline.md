# docs/guides/03_valhalla_and_gtfs_baseline.md

# Multimodal Valhalla 3.5.1 Routing Graph, GTFS Transit Baseline & Matrix Routing (`v1.60`)

Source: [https://data.gtfs.be](https://data.gtfs.be)

Valhalla `3.5.1` compiles a routable multimodal graph combining the OpenStreetMap road network (`belgium.osm.pbf`) and Belgian public transit schedules (GTFS: `STIB`, `TEC`, `De Lijn`, `SNCB`). For deep internal invariants (tile levels `0..3`, binary workarounds, HTTP limits and diagnostic commands), see [Guide 24 — Référentiel d'Implémentation Valhalla 3.5.1 & GTFS](docs/guides/24_referentiel_implementation_valhalla_3_5_et_gtfs.md).

---

## 1. Bare-Metal Dual-Valhalla Architecture & Data Lifecycle (`docker-compose.yml`)

### Dual-Valhalla Container Topology
The routing tier runs two identical Valhalla `3.5.1` HTTP servers in parallel behind Round-Robin dispatch (`valhalla_api_urls = ["http://valhalla:8002", "http://valhalla-2:8002"]`):

| Service | Host Port | Internal URL | Image | Runtime & Memory Tuning |
| :--- | :---: | :--- | :--- | :--- |
| **`valhalla`** | `8002:8002` | `http://valhalla:8002` | `ghcr.io/gis-ops/docker-valhalla/valhalla:latest` (`3.5.1`) | `user: "1000:1000"`, `ulimits.nofile = 1048576`, `MALLOC_ARENA_MAX=2`, `GLIBC_TUNABLES=glibc.malloc.trim_threshold=131072:glibc.malloc.mmap_threshold=131072` |
| **`valhalla-2`** | `8003:8002` | `http://valhalla-2:8002` | `ghcr.io/gis-ops/docker-valhalla/valhalla:latest` (`3.5.1`) | `user: "1000:1000"`, `ulimits.nofile = 1048576`, `MALLOC_ARENA_MAX=2`, `GLIBC_TUNABLES=glibc.malloc.trim_threshold=131072:glibc.malloc.mmap_threshold=131072` |

### Volumes & Physical Artifacts Lifecycle
```text
data/in/osm/2026-09-09/belgium.osm.pbf ───────────────► /osm:ro
data/in/gtfs/20261002/{stib,tec,delijn,sncb} ─────────► /gtfs_feeds:ro
  (transit_reference_date = "2026-10-13", transit_reference_time = "08:00")
        │
        ├──► make prep-transit (tools/build_transit_baseline.py)
        │      └─► data/in/transit_baseline/
        │            ├── transit_stop_baseline.parquet
        │            └── transit_route_baseline.parquet
        │
        ├──► make build-valhalla (makefiles/02_datalake_valhalla.mk)
        │      └─► data/valhalla_tiles/ ◄─────────────► /custom_files
        │            ├── valhalla.json
        │            ├── admin_data/admins.sqlite
        │            ├── timezone_data/timezones.sqlite
        │            ├── transit_tiles/          (Level 3 intermediate GTFS tiles)
        │            └── valhalla_tiles.tar      (225 tiles: 138 road L0..2 + 87 transit L3,
        │                                         512 663 kTransitConnection edges)
        │
        └──► Hybrid Scenario C Offline Cache & Isochrones ([REG-VAL-11], [REG-VAL-12])
               └─► data/in/valhalla_cache/<graph_fingerprint>/
                     ├── edges_res11_cache.parquet          (Stage 35 incremental cache)
                     ├── macro_edges_res9_cache.parquet     (Stage 36 macro edges cache)
                     ├── transit_probes_res9_cache.parquet  (Stage 36 GTFS /route probes cache)
                     ├── valhalla_isochrones_res9.parquet   (make build-valhalla-isochrones, K=inf)
                     └── cache_manifest.json                (graph fingerprint & mode stats)
```

---

## 2. Architectural Decoupling: OOP Transit Baseline Builder (`tools/build_transit_baseline.py`)

GTFS preparation is decoupled from the dynamic ETL. Raw GTFS feeds are pruned once to generate a static **Transit Baseline** (`data/in/transit_baseline/`), consumed by both Valhalla and Stage `00` (`ingest_overture_transit`).

### OOP Mixin Architecture & "Universal Time Travel Patch" (`[REG-GEN-DAT-01]`, `[REG-GTFS-01]`)
To prevent Valhalla C++ crashes (`std::bad_array_new_length`) and OOM errors caused by atypical SNCB calendars, `make prep-transit` invokes `TransitBaselineTool` (`tools/build_transit_baseline.py`), structured into 3 orthogonal mixins under `tools/mixins/build_transit_baseline/`:
1. **`GtfsPrunerMixin` (`mixin_gtfs_pruner.py`)**:
   - Unzips enabled operator archives declared in `config/csv/gtfs_sources_cfg.csv` (`global.gtfs_sources_cfg_csv`) and applies `0755` permissions.
   - Prunes schedules to a single reference date (`global.transit_reference_date = "2026-10-13"`).
   - Filters stops spatially within `global.gtfs_prune_polygon_wkt` using `TRY_CAST` resilience.
   - Cascades deletion of orphan trips with `< global.gtfs_min_stops_per_trip` valid stops.
   - Overwrites `calendar.txt` (without CSV quotes) so all surviving trips remain active 24/7 from `global.gtfs_calendar_patch_start_date` to `global.gtfs_calendar_patch_end_date`, and empties `calendar_dates.txt`.
2. **`GtfsQueriesMixin` (`mixin_gtfs_queries.py`)**:
   - Loads `config/csv/gtfs_sources_cfg.csv` and `config/csv/gtfs_route_types_cfg.csv` strictly (zero hardcoded operators or route types) and builds operator-prefixed DuckDB SQL projections enforcing strict `id_prefix` prefixing (`[REG-GTFS-01]`) and canonical multimodal labels.
3. **`GtfsExporterMixin` (`mixin_gtfs_exporter.py`)**:
   - Extracts `transit_stop_baseline.parquet` and `transit_route_baseline.parquet` into `data/in/transit_baseline/` with ZSTD compression and throttled `ROW_GROUP_SIZE` (`[GLOBAL-ARC-43]`).
   - Exposes `check_valhalla_multimodal_health()` driven by `global.valhalla_health_*` INI keys for blocking pre-flight health checks (`make check-valhalla`, `[REG-VAL-06]`).

### Physical Overture `standard_gauge` Rail Replacement (`[REG-DL-01]`, `[REG-DL-02]`)
Because raw GTFS `shapes.txt` / stop-to-stop sequences represent national rail lines as straight Euclidean chords between stations, Stage `00` (`ingest_overture_transit`) applies `hygiene_rule_enum = GTFS_SNCB_RAIL_REPLACE` on `transit_route` (`IngestRailFallbackMixin._inject_overture_rail_fallback_if_missing` via `core/sql/ingest_overture_transit/01_sncb_rail_fallback.sql` driven by `ingest_overture_transit.gtfs_sources_cfg_csv`):
- Iterates over enabled operators with `rail_fallback_mode = OVERTURE_STANDARD_GAUGE`, purges coarse GTFS rail chords, and injects physical Overture `transportation_segment` railway tracks (`subtype = 'rail'`, `class = 'standard_gauge'`, excluding `rail_fallback_exclude_subclasses_pipe` and `service IS NOT NULL`) within a BBOX halo around the active Territory of Interest (`[REG-DL-02]`).

```bash
make prep-transit
```

---

## 3. Canonical Valhalla Compilation Chain, Offline Cache & Blocking Health Guard (`[REG-VAL-06]`, `[REG-VAL-10]`, `[REG-VAL-11]`, `[REG-VAL-12]`)

### Strict Compilation Order (`makefiles/02_datalake_valhalla.mk`)
`make build-valhalla` enforces the strict canonical dependency chain:

```text
build-config (prep-transit + clean-valhalla + --check-prereqs + valhalla_build_config)
  └─► [1/4] build-support         (valhalla_build_admins + valhalla_build_timezones)
        └─► [2/4] build-transit   (valhalla_ingest_transit + valhalla_convert_transit -> transit_tiles/)
              └─► [3/4] build-tiles           (patched /tmp/vbt + kBicycleAccess 0x4004 cleanup)
                    └─► [4/4] build-extract-transit (packages 225 tiles into valhalla_tiles.tar)
```

**Why `build-transit` MUST precede `build-tiles` (`[REG-VAL-10]`)**:
During `build-tiles`, Valhalla's `TransitBuilder::Build` reads the pre-converted Level `3` tiles from `/custom_files/transit_tiles` to stitch pedestrian Level `2` road edges to Level `3` GTFS stop nodes via **`512 663` `kTransitConnection` edges**. Running `build-transit` after `build-tiles` leaves Level `3` disconnected from the road graph, causing `/route` `multimodal` to return `HTTP 400` and `/isochrone` `multimodal` to silently degrade to pedestrian-only reachability.
- For full binary details of the two Valhalla `3.5.1` workarounds applied in `build-tiles` (temporary binary patch `/tmp/vbt` at offset `2705487` with relative jump `-4789` against `SIGSEGV`, and post-build `kBicycleAccess` `0x4004` bitmask cleanup across `630 055` transit/connection edges), consult [Guide 24](docs/guides/24_referentiel_implementation_valhalla_3_5_et_gtfs.md).

### Blocking Multimodal Health Check (`make check-valhalla`, `[REG-VAL-06]`)
`make check-valhalla` invokes `tools/build_transit_baseline.py --check-valhalla` $\to$ `GtfsExporterMixin.check_valhalla_multimodal_health()` (`tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py`):
1. **Disk prerequisites**: verifies presence of `data/in/osm/2026-09-09/belgium.osm.pbf` and `data/in/gtfs/20261002` (`--check-prereqs`).
2. **Live Dual-Valhalla probes** on both `http://valhalla:8002` and `http://valhalla-2:8002`:
   - `POST /transit_available` (`lat = 50.8456, lon = 4.3571, radius = 5000`) — requires `istransit == True`;
   - `POST /route` (`costing = "multimodal"`, `date_time = {"type": 1, "value": "2026-10-13T08:00"}`) — requires `HTTP 200` and `trip.summary.time > 0`.

```bash
make clean-valhalla                     # 1. Wipe data/valhalla_tiles/* and recreate subdirs (UID 59999)
make build-valhalla                     # 2. Full canonical build: build-support -> build-transit -> build-tiles -> build-extract-transit
make start-valhalla                     # 3. Start valhalla (8002) and valhalla-2 (8003)
make check-valhalla                     # 4. Blocking disk + live multimodal GTFS probe on valhalla & valhalla-2
make build-valhalla-isochrones toi=brussels  # 5. Build offline Res 9 isochrones (valhalla_isochrones_res9.parquet) [REG-VAL-12]
make prune-valhalla-cache               # 6. Prune obsolete fingerprinted cache dirs (or all=1 to wipe active) [REG-VAL-11]
```

### Matrix, Incremental Cache & Offline Isochrones Routing Pipeline (`v1.60` — Stages `35` to `38` & `52`)
The `v1.60` engine executes a **Hybrid Scenario C architecture** driven by `config/csv/valhalla_routing_profiles_cfg.csv` (`global.valhalla_routing_profiles_cfg_csv`) and `config/ini/01_global_routing_cube.ini`, combining fingerprinted incremental Parquet caching (`data/in/valhalla_cache/<graph_fingerprint>/`), offline `Res 9` isochrones (`valhalla_isochrones_res9.parquet`), and zero-HTTP vectorized SQL (`[REG-VAL-05]..[REG-VAL-12]`):
1. **Stage `35` (`route_valhalla_sparse_res11`)**:
   - Pre-computes zero-latency `d=0` colocation short-circuits (`origin_res11 == target_res11` $\Rightarrow$ `0 s, 0 m`) in DuckDB.
   - Applies the anti-barrier topological Hash `SEMI JOIN` pre-filter (`use_isochrones_prefilter = True`, `isochrone_prefilter_ring_k = 1`, `[REG-VAL-09]`, `[REG-VAL-12]`) and resolves only missing `(origin_res11, target_res11, mode)` delta pairs via DuckDB `ANTI JOIN` against `edges_res11_cache.parquet` (`use_valhalla_cache = True`, `[REG-VAL-11]`).
   - Queries Dual-Valhalla HTTP **`/sources_to_targets`** only on cache-miss deltas across `pedestrian`, `bicycle`, and `auto` (`valhalla_io_workers = 24`, `valhalla_matrix_src_chunk = 40`, `valhalla_matrix_tgt_chunk = 60`), upserts `edges_res11_cache.parquet` atomically, and emits `sparse_edges_res11.parquet`.
2. **Stage `36` (`probe_regional_macro_routes`)**:
   - Resolves macro deltas against `macro_edges_res9_cache.parquet` and `transit_probes_res9_cache.parquet` (`use_valhalla_cache = True`, `[REG-VAL-11]`).
   - Samples 1 representative `origin_res11` anchor per `parent_res9` cell and queries HTTP **`/sources_to_targets`** toward long-range macro targets (`is_macro_regional_target = true`) and HTTP **`/route`** (`costing = "multimodal"` at `2026-10-13T08:00`) toward the dynamically elected regional hub (`nms_n3_urban_core_hub` or `sncb_rail` anchor, falling back to `central_hub_lat` / `central_hub_lon`).
3. **Stage `37` (`backprop_tt_edges_res12`), Stage `38` (`compute_tt_matrix_res12`) & Stage `52` (`build_wide_feature_table_res12`)**:
   - Pure vectorized DuckDB SQL (`0` HTTP calls): Stage `37` backpropagates `Res 11` and `Res 9` edges to every `h3_res12` road magnet with directional `ONEWAY` detour penalty (`oneway_detour_factor = 1.35`, applied **exclusively on `mode = 'auto'`**) and isolates analytic `transit` synthesis behind `enable_transit_synthesis = True` (dedicated to the `75` Stage `38` continuous KPIs and Stage `52` automatic fallback).
   - Stage `52` consumes `valhalla_isochrones_res9.parquet` natively (`use_isochrones_res9_mask = True`, `[REG-VAL-12]`) for exhaustive `K = ∞` counting and native GTFS `transit` reachability, with automatic safe fallback to `res12_tt_edges.parquet`.

---

## 4. Overture Maps Data Lake Fetch, Spatial BBOX Guardrail & Run Validation CLI (`[TOOL-DEVEX-01]` / `[TOOL-DEVEX-03]` / `[TOOL-DEVEX-05]`)

`tools/fetch_overture.py`, `tools/audit_overture.py`, and `tools/toggle_aliases.py` decouple the raw **Data Lake** (`ingest_overture_transit.overture_source_dataset`) from the processed **Data Mart** (`global.active_toi`):
- **Spatial BBOX Inclusion Guardrail (`toi <= dataset`, `[GLOBAL-CFG-2]`, `[TOOL-DEVEX-05]`)**: During `make activate`, `ToggleCliActionsMixin._resolve_and_validate_dataset_bounds()` automatically deduces `dataset` from `toi` if `dataset=` is omitted, and verifies that 100% of the `toi` bounding box is geometrically covered by the `dataset` bounding box (`min_lon`, `min_lat`, `max_lon`, `max_lat`). Any violation immediately raises a Fail-Fast `ValueError` tagged `[GLOBAL-CFG-2] [TOOL-DEVEX-05]`.

```bash
# 1. Activate DAG stages with automatic BBOX inclusion verification (toi <= dataset)
make activate aliases="0-52" toi=uccle_churchill dataset=uccle_churchill
make activate aliases="0-52" toi=uccle_churchill dataset=brussels

# 2. Full Data Lake mode (default: downloads all 17 Overture schemas for active dataset)
make fetch-overture
make fetch-overture dataset=belgium

# 3. Lean mode (restricts download to active schemas in INI)
make fetch-overture dataset=brussels lean=1

# 4. Streamed ASCII Schema & Vertical Samples Audit on the raw Overture Data Lake
make audit-overture dataset=brussels samples=3

# 5. Package run validation artifacts into tmp/validation_<run_id>.txt
make export_validate
make export_validate run="ISO_20261122T125530_2026-10-21.0_brussels_brussels" incl="18,21,25,35,38,52"
```

---

## 5. Valhalla & GTFS Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `std::bad_array_new_length` during Transit build | Corrupted or empty GTFS calendar. | Run `make prep-transit` (`tools/build_transit_baseline.py`) to apply the universal `calendar.txt` patch before building. |
| `SIGSEGV` (`exit 139`) in `TransitBuilder::Build` | Isolated or cross-border GTFS stop `> 500 m` from a Level `2` pedestrian road edge. | Use `make build-tiles` (`makefiles/02_datalake_valhalla.mk`), which applies the temporary `/tmp/vbt` patch (`offset 2705487`, `-4789`). See Guide `24`. |
| `istransit: false` or `/route` `multimodal` `HTTP 400` | `build-transit` was executed after `build-tiles`, leaving Level `3` disconnected from Level `2`. | Rebuild via `make build-valhalla` (`build-support -> build-transit -> build-tiles -> build-extract-transit`) and verify with `make check-valhalla`. |
| `bicycle` matrix failures near train stations (`opp_index = 127`) | Residual `kBicycleAccess` (`0x4004`) bit on Level `3` transit/connection edges. | Run `make build-tiles && make build-extract-transit && make start-valhalla` so the post-build Python bitmask cleanup runs before tarring. |
| `timezones.sqlite: No such file or directory` | OverlayFS permission conflict or missing folder. | Run `make clean-valhalla` to recreate `timezone_data` with UID `59999`. |
| Valhalla HTTP connection or timeout error during Stage `35` or `36` | Valhalla HTTP server is still loading `valhalla_tiles.tar` into RAM or chunk sizes exceed socket timeout. | Wait a few seconds after `make start-valhalla`, run `make check-valhalla`, or check `valhalla_matrix_src_chunk = 40`, `valhalla_matrix_tgt_chunk = 60`, `valhalla_timeout_sec = 30`. |
| `ValueError: [GLOBAL-CFG-2] [TOOL-DEVEX-05] TOI '...' BBOX is not contained within dataset '...' BBOX` | Selected `dataset` does not spatially cover the requested `toi` (e.g. `toi=belgium dataset=brussels`). | Pass a `dataset` whose BBOX covers 100% of `toi` (e.g. `dataset=belgium`) or omit `dataset=` to let `make activate` deduce it automatically. |
