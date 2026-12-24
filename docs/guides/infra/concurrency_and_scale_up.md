# docs/guides/infra/concurrency_and_scale_up.md

# High-Concurrency Scale-Up Architecture: Multi-Resolution H3, `spawn` Workers & Z-Ordering

Scaling the **29-stage Multi-DAG V3 pipeline (`4` DAGs: `9 OVERTURE + 9 INFRA + 7 ISO + 4 EXPORTS`, with `0` Valhalla HTTP calls in `ISO` & `EXPORTS`)** to metropolitan (`brussels`), national (`belgium`), and cross-border (`benelux_fr_de`) datasets on `tuxedo2` (AMD Ryzen 9 9950X, 16 Physical Cores / 32 Threads, 128 GB RAM) combines:
1. **Multi-Resolution H3 Spatial Hierarchy (`Res 6` to `Res 12` + `Res 15` anti-stacking)**:
   - Upstream Bronze validation, administrative divisions `L1..L5` (`Res 9` bridge) and streaming territory profiling in `OVERTURE 00..40` (`overture_fetch_raw`, `overture_validate_contracts`, `overture_diff_and_audit`, `overture_build_division_store`, `overture_profile_territory_rules`, `[REG-DL-03]`),
   - Atomic `1:1` road magnets, phased 3D BOSA facade snapping, sub-metric `Res 15` point deduplication, Overture nuisances and road canopy in `OVERTURE 48/50` (`overture_build_road_network`, `overture_build_morphology_store`, `[REG-SUPER-01]`) complemented by GTFS enrichment in `ISO 15` (`enrich_gtfs_layer_res12`) and `63`-column indexing in `ISO 21` (`build_daas_index_res12`),
   - Habitable `Res 11` origins, `0D/1D/2D` Overture routing targets and `N3` cell masses in `OVERTURE 58/60` (`overture_build_habitable_origins`, `overture_build_routing_targets`, `[REG-VAL-08]`),
   - Multi-scale Ring-3 ($k=3$, $37$ hexes) NMS pole election across `Res 11`, `Res 10`, and `Res 9` in `ISO 25` (`build_pyramid_poles_nms`) and sovereign `0D` target hygiene in `ISO 31` (`prep_targets_0d_point`),
   - `H3 Res 6` partitioned Dual-Valhalla isochrone pyramids (`Res 7..10`), sparse `Res 11` routing pillars, macro `Res 9` edges, and transit probes in `INFRA 40/45/50/55` (`infra_build_isochrones_res9`, `infra_build_transit_isochrones`, `infra_build_routing_pillars`, `infra_build_transit_probes`, `[REG-VAL-05]`, `[REG-VAL-11]`, `[REG-VAL-12]`),
   - Zero-HTTP vectorized backpropagation and dual `Res 12` analytical matrices in `ISO 37/38/52` (`backprop_tt_edges_res12`, `compute_tt_matrix_res12`, `build_wide_feature_table_res12`, `[REG-WIDE-01]`),
   - Commercial canonical packaging, rollups/GIS layers, Datarade portal kits and offline `geo-sandbox` validation in `EXPORTS 10..40` (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`, `exp_assemble_portal_kits_and_map`, `exp_validate_sandbox_and_publish`, `[REG-EXP-01]`..`[REG-EXP-04]`).
2. **Strict 1NF Flat Relational Schemas (`[GLOBAL-ARC-45]`) & C++ Bitwise H3 Macros (`[GLOBAL-ARC-49]`)**: Zero `STRUCT`, zero nested arrays, and zero `UNNEST` across the entire routing and analytical subgraph (`OVERTURE 30/40/58/60`, `INFRA 40/45/50/55`, `ISO 25/31/37/38/52`), preventing DuckDB Vector Capacity Skew.
3. **Deterministic Mathematical Bounds & `[OPS-VALHALLA-MEM]`**: Strict OS process, Python thread, C++ engine thread, and RAM ceilings (`[GLOBAL-ARC-42]`, `[GLOBAL-ARC-48]`) combined with Dual-Valhalla memory isolation (`make valhalla-restart` before `INFRA 40..55`; `make valhalla-stop` before `OVERTURE` / `ISO` v3 to reclaim up to `~40 GiB`).

---

## 1. Reference Hardware Profiles (`[engine.profiles]` in `config/ini/global_dags.ini`)

Each sovereign DAG binds its own tuned `*_aggressive` profile via `[dags.<dag>].engine_profile`, alongside the shared `very_aggressive` reference profile (`[GLOBAL-ARC-42]`):

| Profile (`[engine.profiles]`) | Bound DAG | `cpu_max_workers` | `io_max_workers` | `max_memory_per_thread` | `max_memory_global` |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **`very_aggressive`** *(default)* | Fallback / CLI | `30` | `128` | `3GB` | `72GB` |
| **`overture_aggressive`** | `OVERTURE` (`Valhalla OFF`) | `28` | `16` | `3GB` | **`96GB`** |
| **`infra_aggressive`** | `INFRA` (`Dual-Valhalla ON`) | `16` | `32` | `2GB` | **`44GB`** |
| **`iso_aggressive`** | `ISO` (`Valhalla OFF`) | `24` | `16` | `2GB` | **`56GB`** |
| **`exports_aggressive`** | `EXPORTS` (`Valhalla OFF`) | `16` | `16` | `2GB` | **`44GB`** |

```ini
very_aggressive = {"cpu_max_workers": 30, "io_max_workers": 128, "spatial_batch_size_cpu": 10000, "spatial_batch_size_io": 500, "parquet_row_group_size": 100000, "max_memory_per_thread": "3GB", "max_memory_global": "72GB"}
overture_aggressive = {"cpu_max_workers": 28, "io_max_workers": 16, "spatial_batch_size_cpu": 10000, "spatial_batch_size_io": 200, "parquet_row_group_size": 100000, "max_memory_per_thread": "3GB", "max_memory_global": "96GB"}
infra_aggressive = {"cpu_max_workers": 16, "io_max_workers": 32, "spatial_batch_size_cpu": 5000, "spatial_batch_size_io": 500, "parquet_row_group_size": 100000, "max_memory_per_thread": "2GB", "max_memory_global": "44GB"}
iso_aggressive = {"cpu_max_workers": 24, "io_max_workers": 16, "spatial_batch_size_cpu": 10000, "spatial_batch_size_io": 200, "parquet_row_group_size": 100000, "max_memory_per_thread": "2GB", "max_memory_global": "56GB"}
exports_aggressive = {"cpu_max_workers": 16, "io_max_workers": 16, "spatial_batch_size_cpu": 5000, "spatial_batch_size_io": 200, "parquet_row_group_size": 100000, "max_memory_per_thread": "2GB", "max_memory_global": "44GB"}
```

---

## 2. Taxonomy of a Worker: Spawned Process vs. Thread vs. Master DuckDB C++
The engine uses three orthogonal concurrency primitives managed through `BaseProcessor` and `BaseMapReduceProcessor`:

1. **Spawned OS Process Worker (`ProcessPoolExecutor` with `mp_context="spawn"`, `[GLOBAL-ARC-48]`)**:
   - **What it is**: An independent OS child process with its own PID, private virtual address space, and dedicated Python interpreter (100% immune to the Python GIL and POSIX `fork()` mutex deadlocks).
   - **Internal Thread Confinement (`BaseMapReduceProcessor` & `spawn_thread_cap_env()`)**: Every spawned worker locks its internal C++ engines to **1 thread** (`pa.set_cpu_count(1)`, `pa.set_io_thread_count(1)`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `PRAGMA threads=1`) to prevent thread oversubscription ($30 \times 32 = 960\text{ threads}$).
   - **Where it is used**:
     - **`INFRA 40` (`infra_build_isochrones_res9`) & `INFRA 45` (`infra_build_transit_isochrones`)**: `12` spawned polyfill workers (`valhalla_isochrone_polyfill_workers = 12`, `valhalla_isochrone_tile_pipeline = 10`, `valhalla_isochrone_http_workers = 28`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`) converting Dual-Valhalla isochrone WKB polygons into flat `1NF` `H3 Res 7..10` pyramid rows (`allowed_origin_res = [7, 8, 9, 10]`, `allowed_target_res = [8, 9, 10]`, `tools/build_valhalla_isochrones.py`, `core/utils/execution/exec_valhalla_habitable_index.py`).
     - **Parallel H3/WKB micro-batch processing**: Isolated `spawn` workers confined by `core/engine.py` (`safe_gb` per worker) whenever multi-process spatial indexing is invoked (`[GLOBAL-ARC-48]`).

2. **Python I/O Thread Worker (`ThreadPoolExecutor`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-39]`)**:
   - **What it is**: A lightweight POSIX thread inside `MainProcess` releasing the GIL during HTTP socket waits (`urllib3` / `requests`) against the Dual-Valhalla containers (`valhalla_io_workers = 28`, Dual-Valhalla `2x14` 50/50 least-in-flight LB). Zero SQL is executed inside HTTP callbacks (`[GLOBAL-ARC-39]`).
   - **Where it is used (strictly confined to `INFRA 40..55`; `0` HTTP in `OVERTURE`, `ISO` & `EXPORTS`)**:
     - **`INFRA 40` / `INFRA 45` (`infra_build_isochrones_res9`, `infra_build_transit_isochrones`)**: Concurrent HTTP `/isochrone` pyramid fetchers (`valhalla_isochrone_http_workers = 28`, `tile=10`) writing `h3_res6_v3` partitions (`shared_isochrones` vs `transit_isochrones`).
     - **`INFRA 50` (`infra_build_routing_pillars`)**: Concurrent HTTP `/sources_to_targets` matrix requests (`valhalla_io_workers = 28`, `valhalla_timeout_sec = 45`, `valhalla_matrix_src_chunk = 40`, `valhalla_matrix_tgt_chunk = 60`, `eff_src_step <= 80`) streamed in waves of `h3_res6_wave_size = 64` tiles (`pillars_memory_limit_gb = 44`, inter-wave `DROP TABLE IF EXISTS`) to `h3_res6_v3` ZSTD partitions (`edges_res11_cache`, `macro_edges_res9_cache`).
     - **`INFRA 55` (`infra_build_transit_probes`)**: Concurrent HTTP `/route` (`costing = "multimodal"`) probes on fresh DuckDB connection (`valhalla_io_workers = 28`, `valhalla_timeout_sec = 45`, `h3_res6_wave_size = 64`, `probes_memory_limit_gb = 16`, outside `iso60`) writing `transit_probes_res9_cache` and publishing `infra_manifest.json`.

3. **Master DuckDB C++ Vectorized Engine (`PRAGMA threads` & `PRAGMA memory_limit` per DAG `*_aggressive` profile: `96GB` `overture_aggressive`, `44GB` `infra_aggressive`, `56GB` `iso_aggressive`, `44GB` `exports_aggressive`, or `72GB` `very_aggressive`)**:
   - **What it is**: Native C++ morsel-driven parallelism inside a single DuckDB connection in `MainProcess` when `context_id` does not contain `"worker"`.
   - **Key vectorization mechanisms (`[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`)**:
     - Pure C++ bitwise macro `h3_to_parent_macro(cell, parent_res)` computing hierarchical H3 parents in $O(1)$ CPU registers without Python transitions,
     - Bounded $O(N)$ Hash Joins partitioned on `h3_res8` / `h3_res7` parents (`h3_to_parent_macro(..., 7)`) and bounded lat/lon windows (`[GLOBAL-ARC-51]`),
     - Zero-Copy PyArrow / NumPy matrix assembly (`fetchnumpy()` + `pa.Table.from_arrays()`) with tier-batched `origin_h3` radial offsets in `ISO 52` (`build_wide_feature_table_res12`).

---

## 3. Asymmetric Thread & RAM Calculation Formula (`core/engine.py` — `[GLOBAL-ARC-42]`)
- **Isolated Worker Connection (`"worker" in context_id.lower()`)**:
  $$\text{safe\_gb} = \max\left(1, \min\left(\text{max\_memory\_per\_thread}, \left\lfloor \frac{\text{max\_memory\_global}}{\text{cpu\_max\_workers}} \right\rfloor\right)\right)$$
  With `very_aggressive` (`max_memory_global = 72GB`, `cpu_max_workers = 30`, `max_memory_per_thread = 3GB`), `safe_gb = min(3, floor(72 / 30)) = 2 GB` per worker (`PRAGMA memory_limit = '2GB'`, `PRAGMA threads = 1`), bounding worst-case aggregate worker RAM to $30 \times 2\text{ GB} = \mathbf{60\text{ GB}}$ with automatic `data/temp_spill` cleanup on `close()` (`[GLOBAL-ARC-23]`).
- **Master / Reducer / Audit Connection (`"worker" not in context_id.lower()`)**:
  Inherits the active DAG profile (`overture_aggressive = 96GB / 28c`, `infra_aggressive = 44GB / 16c`, `iso_aggressive = 56GB / 24c`, `exports_aggressive = 44GB / 16c`, fallback `very_aggressive = 72GB / 30c`) with stage-specific overrides such as `profiler_memory_limit_gb <= 4GB` in `OVERTURE 40`, `morphology_memory_limit_gb = 96` in `OVERTURE 50`, `pillars_memory_limit_gb = 44` in `INFRA 50`, and `probes_memory_limit_gb = 16` in `INFRA 55` while Dual-Valhalla is active.
- **NVMe Spill Cap, GTFS Temp Routing & `[OPS-VALHALLA-MEM]` (`[GLOBAL-ARC-23]`, `[GLOBAL-ARC-42]`)**:
  - In `engine.mode = "disk"`, `get_duckdb_connection()` enforces `SET max_temp_directory_size = '100GB'` (`config/ini/global_dags.ini`: `engine.max_temp_directory_size = 100GB`) after `PRAGMA temp_directory`.
  - `GtfsCatalogMixin.resolve_operator_gtfs_source()` routes `gtfs_qcheck_` temporary zip extractions to NVMe `config["engine.temp_dir"]` instead of the Docker `/tmp` overlay.
  - Dual-Valhalla (`valhalla` + `valhalla-2`, `mem_limit: 20g`, `VALHALLA_CONCURRENCY=14`, `MALLOC_ARENA_MAX=4`, `mjolnir.max_cache_size=2147483648` (`2 GiB`), `thor.clear_reserved_memory = true`) bounds worst-case co-resident memory to **`44 + 40 = 84 GiB / 123 GiB`** (preserving `>= 36 GiB` OS headroom): enforce `make valhalla-restart` before `INFRA 40/50`, `make valhalla-stop` before `OVERTURE`/`ISO` v3 (`0` HTTP, reclaiming up to `~40 GiB`), and `make valhalla-start` before the next `INFRA` run.

---

## 4. Complete 29-Stage Multi-DAG V3 Concurrency & Resource Matrix (`4` DAGs, Per-DAG `*_aggressive` Profiles)

### 4.1. DAG `OVERTURE` (`9` Stages — `config/ini/overture_dag.ini`, `overture_aggressive` `28c/16io` `96GB`, Dual-Valhalla Stopped `[OPS-VALHALLA-MEM]`)
| `idx` | Stage `id` | Concurrency Model (`Executor` / `Processor`) | Spawned / I/O | C++ DDB Threads | DuckDB RAM Cap |
| :---: | :--- | :--- | :---: | :---: | :---: |
| `00` | `overture_fetch_raw` | CLI `overturemaps` atomic staging + $O(1)$ PyArrow audit | `0` / CLI | `1` | — |
| `10` | `overture_validate_contracts` | $O(1)$ PyArrow metadata + DuckDB `LIMIT 0` dry-probe | `0` / `1` | `28` | `96 GB` |
| `20` | `overture_diff_and_audit` | Arrow schema diff + DuckDB semantic stats | `0` / `1` | `28` | `96 GB` |
| `30` | `overture_build_division_store` | Master C++ `L1..L5` contours + `1NF` `division_h3_res9_bridge` | `0` / `1` | `28` | `96 GB` |
| `40` | `overture_profile_territory_rules` | Streaming DuckDB address/3D/POI brand catalog + 4 derived CSVs | `0` / `1` | `28` | `<= 4 GB` (`profiler_memory_limit_gb`) |
| `48` | `overture_build_road_network` | Master C++ `1:N` road topology, `1:1` `Res 12` magnets & `hw_targets` | `0` / `1` | `28` | `96 GB` |
| `50` | `overture_build_morphology_store` | Phased `2a/2b/2c` Master C++ (`DROP` + flush, 3D BOSA, nuisances, canopy) | `0` / `1` | `28` | `96 GB` (`morphology_memory_limit_gb = 96`, Valhalla OFF) |
| `58` | `overture_build_habitable_origins` | Master C++ `Res 12 -> Res 11` anchor election & offset map | `0` / `1` | `28` | `habitable_origins_memory_limit_gb` |
| `60` | `overture_build_routing_targets` | Master C++ `0D/1D/2D` targets (`HASH_JOIN` + `2D` prefilter) & `N3` masses | `0` / `1` | `28` | `96 GB` |

### 4.2. DAG `INFRA` (`9` Stages — `config/ini/infra_dag.ini`, `infra_aggressive` `16c/32io` `44GB`, Dual-Valhalla `2x14` Active on `30..55`)
| `idx` | Stage `id` | Concurrency Model (`Executor` / `Processor`) | Spawned / I/O | C++ DDB Threads | DuckDB RAM Cap |
| :---: | :--- | :--- | :---: | :---: | :---: |
| `00` | `infra_audit_drop` | `READ_ONLY` drop/profile/dry-run hash & Crescendo audit | `0` / `1` | `16` | `44 GB` |
| `05` | `infra_prep_gtfs` | Multi-operator GTFS pruning & Universal Calendar Patch | `0` / `1` | `1` | — |
| `10` | `infra_build_transit_baseline` | Master C++ ZSTD `transit_{stop,route}_baseline.parquet` | `0` / `1` | `16` | `44 GB` |
| `20` | `infra_build_valhalla_graph` | Isolated DooD Valhalla `3.5.1` (`UID 1000:1000`, `/tmp/vbt`, `0x4004`) | DooD | — | — |
| `30` | `infra_swap_and_healthcheck` | `LOCK_EX` atomic symlink swap + Dual-Valhalla health probes | `0` / HTTP | — | — |
| `40` | `infra_build_isochrones_res9` | Dual-Valhalla `2x14` HTTP (`tile=10`) + `12` `spawn` polyfill workers (`shared_isochrones`) | `12` / `28` | `1` / worker | `<= 44 GB` (`infra_aggressive`, reducer `4 GB`) |
| `45` | `infra_build_transit_isochrones` | Dual-Valhalla `2x14` HTTP (`tile=10`) + `12` `spawn` polyfill workers (`transit_isochrones`) | `12` / `28` | `1` / worker | `<= 44 GB` (`infra_aggressive`, reducer `4 GB`) |
| `50` | `infra_build_routing_pillars` | Waves `h3_res6_wave_size = 64` + `28` HTTP I/O threads (`valhalla_timeout_sec = 45`, inter-wave `DROP`) | `0` / `28` | `16` | `44 GB` (`pillars_memory_limit_gb = 44`) |
| `55` | `infra_build_transit_probes` | Fresh DuckDB + `28` HTTP `/route` threads (`h3_res6_wave_size = 64`, outside `iso60`) + `infra_manifest.json` | `0` / `28` | `16` | `16 GB` (`probes_memory_limit_gb = 16`) |

### 4.3. DAG `ISO` (`7` Stages — `config/ini/global_dags.ini`, `iso_aggressive` `24c/16io` `56GB`, **`0` HTTP Valhalla**, Dual-Valhalla Stopped)
| `idx` | Stage `id` | Concurrency Model (`Executor` / `Processor`) | Spawned / I/O | C++ DDB Threads | DuckDB RAM Cap |
| :---: | :--- | :--- | :---: | :---: | :---: |
| `15` | `enrich_gtfs_layer_res12` | Master C++ GTFS snapping, `GTFS_STANDARD_GAUGE_RAIL_REPLACE` & GTFS nuisances | `0` / `1` | `24` | `56 GB` |
| `21` | `build_daas_index_res12` | Master C++ 3D morpho/canopy join, Dual-Gate brands & `63`-col `super_magnet_index` | `0` / `1` | `24` | `56 GB` |
| `25` | `build_pyramid_poles_nms` | Master C++ + PyArrow `Ring-3` (`k=3`) expansion & adaptive `NMS (k=3)` | `0` / `1` | `24` | `56 GB` |
| `31` | `prep_targets_0d_point` | Master C++ sovereign `0D` hygiene filter, `NMS_POLE` union & colocation | `0` / `1` | `24` | `56 GB` |
| `37` | `backprop_tt_edges_res12` | Master C++ `0`-HTTP `h3_res6_v3` wave backpropagation (`wave=256`) + $O(1)$ streaming `ParquetWriter` | `0` / `1` | `24` | `56 GB` |
| `38` | `compute_tt_matrix_res12` | Master C++ `0`-HTTP entity ranking, Hansen gravity & `75`-col DaaS pivot (`disk` presorted merge) | `0` / `1` | `24` | `56 GB` |
| `52` | `build_wide_feature_table_res12` | Master C++ `0`-HTTP pyramid `h3_res6_v3` 3-way radial offsets (`100k` `origin_h3` batches) + Zero-Copy PyArrow | `0` / `1` | `24` | `56 GB` |

### 4.4. DAG `EXPORTS` (`4` Stages — `config/ini/exports_dag.ini`, `exports_aggressive` `16c/16io` `44GB`, **`0` HTTP Valhalla**, Dual-Valhalla Stopped)
| `idx` | Stage `id` | Concurrency Model (`Executor` / `Processor`) | Spawned / I/O | C++ DDB Threads | DuckDB RAM Cap |
| :---: | :--- | :--- | :---: | :---: | :---: |
| `10` | `exp_build_canonical_packs` | Master C++ territory slicing (`territory={slug}`), strict `INT32`/`INT64` & `OGC:CRS84` ZSTD packs | `0` / `1` | `16` | `44 GB` |
| `20` | `exp_build_rollups_and_gis` | Master C++ `H3 Res 9/10` commercial rollups, GeoPackage/GIS layers & sample slices | `0` / `1` | `16` | `44 GB` |
| `30` | `exp_assemble_portal_kits_and_map` | Zero-copy hardlink flat kits `01..06`, Datarade `.txt` sidecars, SVG/PNG maps & `s3_upload_manifest.json` | `0` / `1` | `16` | `44 GB` |
| `40` | `exp_validate_sandbox_and_publish` | Ephemeral offline `geo-sandbox` container (`--profile sandbox`, `8g`, `8` CPUs, `network_mode: "none"`, `[REG-EXP-04]`) | DooD Sandbox | `16` | `44 GB` (`8g` sandbox) |

---

## 5. Z-Order Spatial Sorting & Bounded Window Reachability (`[GLOBAL-ARC-50]`)
Every exported GeoParquet file is physically sorted on disk along the 64-bit integer H3 space-filling curve (`Z-Order`) and verified prior to completion by `_verify_z_order_sorting` in `core/audit/utils_contract_validator.py`:
- **`ORDER BY h3_res12 ASC`**: `ov_road_topology_res12.parquet`, `ov_road_magnets_res12.parquet`, `ov_magnet_bosa_stats_res12.parquet`, `ov_building_3d_bosa_res12.parquet`, `ov_magnet_nuisances_res12.parquet`, `gtfs_magnet_nuisances_res12.parquet`, `super_magnet_index.parquet`, `magnet_pyramid_scores_res12.parquet`, `res12_tt_matrix.parquet`, `wide_feature_bool_res12.parquet`, `wide_feature_count_res12.parquet`.
- **`ORDER BY COALESCE(h3_res12, 0), entity_role, entity_id`**: `ov_super_magnet_features.parquet`, `gtfs_magnet_features.parquet` (composite key preserving unsnapped entities `h3_res12 = NULL` first).
- **`ORDER BY origin_res11 ASC` / `target_res11 ASC`**: `ov_origins_res11.parquet`, `elected_nms_poles_res11.parquet`, `targets_0d_point_res11.parquet`, `ov_targets_1d_line_res11.parquet`, `edges_res11_cache` (`h3_res6_v3`).
- **`ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`**: `res12_tt_edges.parquet`.
- **`ORDER BY h3_cell ASC, hierarchy_level ASC, division_id ASC`**: `division_h3_res9_bridge.parquet`.

In `ISO` Stage `52` (`build_wide_feature_table_res12`), because both `tmp_wide12_spine` (`h3_res12`) and `res12_tt_edges.parquet` (`origin_res12`) are sorted in ascending H3 Z-Order, `WideRes12MatrixMixin._compute_mode_profile_matrices` scans `res12_tt_edges` in contiguous windows of `z_order_window_size = 25000` magnets (`WHERE e.origin_res12 BETWEEN {r12_lo} AND {r12_hi}` in `03_window_reachability.sql`), while the primary `h3_res6_v3` isochrone pyramid path uses `origin_h3` batching (`100k`, `div {10:1, 9:1, 8:6, 7:10}`) with core/border ZSTD streaming.

---

## 6. Phased Disk-Spill (`OVERTURE 50`) & Cross-Border RAM Telemetry (`benelux_fr_de`)

To guarantee `Zero-OOM` execution at corridor scale (`benelux_fr_de`, `2,682` `H3 Res 6` tiles, `14.97M` `H3 Res 12` cells on `tuxedo2` `128 GB RAM`), the former monolithic morphology/snapping and routing stages were migrated into **`OVERTURE 48/50/60`** and **`INFRA 50/55`**, leaving **`ISO` (`7` stages)** at `0` Valhalla HTTP calls:
1. **`OVERTURE 50` Phased `2a/2b/2c` Drop & Flush (`core/logic_overture_build_morphology_store.py`, `core/sql/overture_build_morphology_store/02a_ov_snapping_and_3d.sql`, `02b_ov_nuisances.sql`, `03_ov_road_canopy_res9.sql`)**: runs with Dual-Valhalla stopped (`morphology_memory_limit_gb = 96`, `overture_aggressive`, `[OPS-VALHALLA-MEM]`), drops `tmp_ov_flt_*`/`la` right after `2a` + flushes via `on_phase2a_ready`, runs `2b` nuisances on slim `7`-col `tmp_road_magnets` + pushdown + flush, then builds `2c` `ov_road_canopy_res9`.
2. **Pre-Sorted Streaming Merge (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`)**: `ExportAndAuditMixin._stream_merge_presorted_chunks()` (`executors/mixins/base_executor/mixin_export_audit.py`) streams pre-sorted ZSTD row groups in $O(1)$ RAM (`ISO 37`, `ISO 38`, `OVERTURE 50`), followed by automatic `data/temp_spill` cleanup on `managed_processor` exit.

### Active ISO V3 Baseline & Historical V1/V2 Reference Telemetry (`benelux_fr_de` on `tuxedo2`, `128 GB RAM`)
| Run ID | Scope / Stage | Duration | Output Volume & ZSTD Size | Peak Container RAM & DuckDB Spill |
| :--- | :---: | :---: | :--- | :--- |
| **`ISO_20261212T125842`** *(Active V3 Baseline — `7` ISO stages, `0` HTTP)* | **`15..52` Total** (`stages="0-100"`) | **`2,453.96 s`** (`40.9 min`) | `7/7` stages, `10` Parquets, **`1,752,567,071` rows**, **`8,598.763 MB`** | **`V1_RAM=0.0 MB`**, **`V2_RAM=0.0 MB`** (Dual-Valhalla stopped `[OPS-VALHALLA-MEM]`), `0` spill leak |
| `ISO_20261130T194253` *(Historique V2 — pré-migration `OVERTURE 48/50/60` & `INFRA 50/55`)* | Ancien monolithe `00..52` Warm | `5,205.11 s` (`1.45 h`) | `30,442.5 MB` ZSTD total (incl. anciens stages migrés en `OVERTURE`/`INFRA`) | Pic `geo-etl` `58,642.5 MB` + `v1 18,176.6 MB` + `v2 20,533.3 MB` (`~97.4 GB`) |
| `ISO_20261130T163649` *(Historique V2 — pré-migration `INFRA 50/55`)* | Anciens stages HTTP routage | `7,278.59 s` | `470.14M` + `20.63M` rows (désormais mutualisés dans `INFRA 50/55` `h3_res6_v3`) | Pic combiné historique `~91.4 GB` (`geo-etl 52.1 GB` + `v1/v2 39.3 GB`) |

---

## 7. 3-Container cgroup v2 Telemetry (`anon` vs `file` Cache, PIDs) & `tmp/` Footprint (`[GLOBAL-ARC-46]`, `[TOOL-DEVEX-06]`)

To distinguish non-reclaimable anonymous heap/stack allocations (`anon`) from reclaimable Linux Page Cache (`file` / `mmap` tiles in Valhalla) and detect process or scratch-disk leaks in real time, `core/telemetry_docker.py` delegates cgroup v2 parsing and directory scanning to `core/utils/logging/docker_cgroup_stats.py` and persists **33-column** ZSTD heartbeats in `logs/telemetry_heartbeats.parquet` (3-way SSOT parity across `meta_prompt.yaml`, `config/contracts/contract_telemetry.yaml`, and `_HEARTBEAT_SCHEMA`) alongside `7`-column `logs/telemetry_events.parquet`:

1. **Per-Container Memory Breakdown (`geo-etl`, `valhalla`, `valhalla-2`)**:
   - **Working Set (`*_ram_mb`)**: `max(0, usage - inactive_file)` (fallback `cache` on cgroup v1), matching `docker stats` memory accounting.
   - **Anonymous Heap (`*_ram_anon_mb`)**: cgroup v2 `memory_stats.stats.anon` (fallback `rss` on cgroup v1) — isolates true DuckDB/Python/Valhalla heap pressure from `mmap` tile cache.
   - **File Page Cache (`*_ram_cache_mb`)**: cgroup v2 `memory_stats.stats.file` (`active_file + inactive_file`, fallback `cache` on cgroup v1).
   - **Process/Thread Count (`*_pids`)**: `pids_stats.current` for detecting zombie workers or thread leaks.
2. **Scratch Disk Separation (`data/temp_spill/` vs `tmp/` — `33` Heartbeat Columns)**:
   - `temp_spill_files` / `temp_spill_mb` track aggregate scratch usage under `config['engine.temp_dir']`, split cleanly into **`duckdb_spill_files` / `duckdb_spill_mb`** (native DuckDB `.tmp` spill files) vs **`app_chunks_files` / `app_chunks_mb`** (streaming ZSTD Parquet chunks before presorted merge), and trigger a blocking **`[FAIL-TEMP-SPILL-LEAK]`** (`exit_code = 1`) if `temp_spill_files > 0` on `STAGE_END`.
   - `tmp_dir_files` / `tmp_dir_mb` track `/app/tmp/` via iterative `os.scandir` (`scan_dir_footprint()`) and emit a non-blocking **`[WARN-TMP-DIR-GROWTH]`** when `STAGE_END - STAGE_START` grows by `> 5.0 MB` or `> 0` files.
3. **Forensic Inspection & Inter-Run Comparison (`make capsule-inspect [compare=...]`)**:
   - The `R1` stage summary table exposes **30 columns** (`R1_HEADERS`: adding `DDB_Spill_F`, `DDB_Spill_MB`, `Chunk_F`, `Chunk_MB` on top of `ETL_Anon`, `ETL_Cache`, `V1_Anon`, `V2_Anon`, `3C_RAM_MB`, `ETL_PIDs`, `V1_PIDs`, `V2_PIDs`, `Tmp_F`, `Tmp_MB`) via `build_heartbeat_r1_query()`, with automatic schema introspection ensuring seamless backward compatibility with legacy `18c` / `29c` / `33c` capsules.
   - `compare=<ref_run_id>` displays **15 columns**, preserving `Delta_Rows` at index `9` while appending `Delta_V1`, `Delta_V2`, `Delta_3C`, `Delta_Spill`, and `Delta_Tmp` at indices `10..14`.
