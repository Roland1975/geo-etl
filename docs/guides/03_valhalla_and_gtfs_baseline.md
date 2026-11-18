# docs/guides/03_valhalla_and_gtfs_baseline.md
# VERSION ID: 03

# Multimodal Valhalla Routing Graph, GTFS Transit Baseline & Matrix Routing (`v1.57`)

Source: [https://data.gtfs.be](https://data.gtfs.be)

Valhalla compiles a routable multimodal graph combining the OpenStreetMap road network (`belgium.osm.pbf`) and public transit schedules (GTFS: `STIB`, `TEC`, `De Lijn`, `SNCB`).

---

## 1. Architectural Decoupling: OOP Transit Baseline Builder (`tools/build_transit_baseline.py`)
GTFS preparation is decoupled from the dynamic ETL. Raw GTFS feeds are pruned once to generate a static **Transit Baseline** (`data/in/transit_baseline/`), consumed by both Valhalla and Stage `00` (`ingest_overture_transit`).

### OOP Mixin Architecture & "Universal Time Travel Patch" (`[REG-GEN-DAT-01]`, `[REG-GTFS-01]`)
To prevent Valhalla C++ crashes (`std::bad_array_new_length`) and OOM errors caused by atypical SNCB calendars, `make prep-transit` invokes `TransitBaselineTool` (`tools/build_transit_baseline.py`), structured into 3 orthogonal mixins under `tools/mixins/build_transit_baseline/`:
1. **`GtfsPrunerMixin` (`mixin_gtfs_pruner.py`)**:
   - Unzips operator archives (`stib`, `tec`, `delijn`, `sncb`) from `global.gtfs_folders` and applies `0755` permissions.
   - Prunes schedules to a single reference date (`global.transit_reference_date`).
   - Filters stops spatially within the Belgium polygon using `TRY_CAST` resilience.
   - Cascades deletion of orphan trips with `< 2` valid stops.
   - Overwrites `calendar.txt` (without CSV quotes) so all surviving trips remain active 24/7 from `20250101` to `20301231`, and empties `calendar_dates.txt`.
2. **`GtfsQueriesMixin` (`mixin_gtfs_queries.py`)**:
   - Builds operator-prefixed DuckDB SQL projections enforcing strict `<operator>_` ID prefixing (`[REG-GTFS-01]`) and canonical multimodal labels (`stop_tram`, `stop_metro`, `stop_rail`, `stop_bus`, `route_tram`, `route_metro`, `route_rail`, `route_bus`).
3. **`GtfsExporterMixin` (`mixin_gtfs_exporter.py`)**:
   - Extracts `transit_stop_baseline.parquet` and `transit_route_baseline.parquet` into `data/in/transit_baseline/` with ZSTD compression and throttled `ROW_GROUP_SIZE` (`[GLOBAL-ARC-43]`).

### Physical Overture `standard_gauge` Rail Replacement for SNCB Chords (`[REG-DL-01]`, `[REG-DL-02]`)
Because raw GTFS `shapes.txt` / stop-to-stop sequences represent SNCB rail lines as straight Euclidean chords between stations, Stage `00` (`ingest_overture_transit`) applies `hygiene_rule_enum = GTFS_SNCB_RAIL_REPLACE` on `transit_route` (`IngestRailFallbackMixin._inject_overture_rail_fallback_if_missing` via `core/sql/ingest_overture_transit/01_sncb_rail_fallback.sql`):
- Purges coarse GTFS SNCB station-to-station chords (`LOWER(CAST(misc.operator AS VARCHAR)) = 'sncb'`).
- Injects physical Overture `transportation_segment` railway tracks (`subtype = 'rail'` and `class = 'standard_gauge'`, excluding `service`, `spur`, `siding`, `yard`, `crossover`) within a BBOX halo around the active Territory of Interest (`[REG-DL-02]`), ensuring realistic Euclidean track-distance nuisance metrics (`dist_rail_track_m`) in Stage `20`.

```bash
make prep-transit
```

---

## 2. Valhalla Graph Build Sequence & Matrix Routing Pipeline (`Stages 35..38`)

### Graph Compilation Commands
```bash
make check-valhalla   # 1. Verify raw OSM PBF and GTFS folders via settings.ini
make clean-valhalla   # 2. Wipe cache and recreate directories with UID 59999
make build-valhalla   # 3. Compile Admin, Timezones, Road Tiles, Transit, and tar extract
make start-valhalla   # 4. Start routing API server in background (Port 8002)
```

### Matrix & Multimodal Routing Architecture (`v1.57` — Stages `35` to `38`)
Instead of generating geometric polygon isochrones via `/isochrone`, the `v1.57` engine executes a **2-tier sparse matrix routing architecture** followed by **zero-HTTP vectorized SQL synthesis** (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`):
1. **Stage `35` (`route_valhalla_sparse_res11`)**:
   - Pre-computes zero-latency `d=0` colocation short-circuits (`origin_res11 == target_res11` $\Rightarrow$ `0 s, 0 m`) in DuckDB.
   - Groups remaining `(origin_res11, target_res11)` pairs by `h3_res8` block and `quota_group_slug` (`knn_quota + knn_safety_margin`), querying Valhalla's HTTP **`/sources_to_targets`** matrix endpoint across `pedestrian`, `bicycle`, and `auto` (`valhalla_io_workers = 16`, `valhalla_matrix_src_chunk = 50`, `valhalla_matrix_tgt_chunk = 100`) to emit `sparse_edges_res11.parquet`.
2. **Stage `36` (`probe_regional_macro_routes`)**:
   - Samples 1 representative `origin_res11` anchor per `parent_res9` cell and queries HTTP **`/sources_to_targets`** toward long-range macro targets (`is_macro_regional_target = true`: `hospital`, `sncb_rail`, `town_hall`, `highway_*`, `nms_n3_urban_core_hub`) to emit `macro_edges_res9.parquet`.
   - Probes regional public transit competitiveness (`transit_hub_probes_res9.parquet`) via HTTP **`/route`** (`costing = "multimodal"` at `global.transit_reference_date` / `transit_reference_time`) toward the dynamically elected regional hub (`nms_n3_urban_core_hub` or `sncb_rail` anchor, falling back to `central_hub_lat` / `central_hub_lon`).
3. **Stage `37` (`backprop_tt_edges_res12`) & Stage `38` (`compute_tt_matrix_res12`)**:
   - Pure vectorized DuckDB SQL (`0` HTTP calls): backpropagates `Res 11` and `Res 9` edges to every `h3_res12` road magnet with directional `ONEWAY` detour penalties (`oneway_detour_factor = 1.40`) and modal access speeds (`offset_walk_speed_mps = 1.33`, `offset_bike_speed_mps = 4.50`, `offset_auto_speed_mps = 8.33`), synthesizes analytic public transit travel times (`transit_wait_penalty_sec = 300`, `transit_tram_rail_speed_mps = 7.50`, `transit_bus_speed_mps = 5.00`), and pivots the 75 DaaS centrality KPIs (`res12_tt_matrix.parquet`).

---

## 3. Overture Maps Data Lake Fetch, Spatial BBOX Guardrail & Run Validation CLI (`[TOOL-DEVEX-01]` / `[TOOL-DEVEX-03]` / `[TOOL-DEVEX-05]`)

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
make export_validate run="ISO_20261118T000000_2026-10-21.0_brussels_brussels" incl="18,21,25,35,38,52"
```

---

## 4. Valhalla & GTFS Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `std::bad_array_new_length` during Transit build | Corrupted or empty GTFS calendar. | Run `make prep-transit` (`tools/build_transit_baseline.py`) to apply the universal `calendar.txt` patch before building. |
| `timezones.sqlite: No such file or directory` | OverlayFS permission conflict or missing folder. | Run `make clean-valhalla` to recreate `timezone_data` with UID 59999. |
| Container `OOM Killed` during `build-transit` | RAM exhausted by unpruned `stop_times`. | Ensure `transit_reference_date` is set in `01_global_routing_cube.ini` and run `make prep-transit`. |
| Valhalla HTTP connection or timeout error during `route_valhalla_sparse_res11` (`35`) or `probe_regional_macro_routes` (`36`) | Valhalla HTTP server is still loading tiles into RAM or chunk sizes exceed socket timeout. | Wait a few seconds after `make start-valhalla`, check `docker compose logs -f valhalla`, or tune `valhalla_matrix_src_chunk = 50` and `valhalla_timeout_sec = 30`. |
| `ValueError: [GLOBAL-CFG-2] [TOOL-DEVEX-05] TOI '...' BBOX is not contained within dataset '...' BBOX` | Selected `dataset` does not spatially cover the requested `toi` (e.g. `toi=belgium dataset=brussels`). | Pass a `dataset` whose BBOX covers 100% of `toi` (e.g. `dataset=belgium`) or omit `dataset=` to let `make activate` deduce it automatically. |
