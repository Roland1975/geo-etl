# docs/guides/02_concurrency_and_scale_up.md

# High-Concurrency Scale-Up Architecture: Multi-Resolution H3, `spawn` Workers & Z-Ordering

Scaling the **19-stage canonical DAG pipeline (`00` to `52`, with `build_division_store` migrated to `OVERTURE` Stage `30`)** to metropolitan (`brussels`), national (`belgium`), and cross-border (`benelux_fr_de`) datasets on `tuxedo2` (AMD Ryzen 9 9950X, 16 Physical Cores / 32 Threads, 128 GB RAM) combines:
1. **Multi-Resolution H3 Spatial Hierarchy (`Res 7` to `Res 12` + `Res 15` anti-stacking)**:
   - Upstream indexing (`[8, 9, 10]` in `build_entity_store` and physical clipping at `active_h3_resolution = 9` in `build_entity_clipped_store`, `[REG-H3-RES-01]`),
   - Sub-metric point deduplication at `Res 15` in `filter_entity_store` (`[REG-FLT-DEDUP-01]`, `[REG-FLT-DEDUP-02]`),
   - Atomic `1:1` road magnets and `1:M` facade snapping at `Res 12` (`build_road_magnets_res12`, `snap_facade_entities_res12`, `compute_local_nuisances_res12`, `build_daas_index_res12`, `[REG-SUPER-01]`),
   - Multi-scale Ring-3 ($k=3$, $37$ hexes) NMS pole election across `Res 11` (`LEVEL_1_RES11_RING3`), `Res 10` (`LEVEL_2_RES10_RING3`), and `Res 9` (`LEVEL_3_RES9_RING3`) in `build_pyramid_poles_nms` (`[REG-VAL-08]`),
   - `Res 11` sparse routing and `Res 9` macro regional probing (`prep_origins_res11`, `prep_targets_*`, `route_valhalla_sparse_res11`, `probe_regional_macro_routes`, `[REG-VAL-05]`, `[REG-VAL-07]`),
   - Vectorized backpropagation and dual `Res 12` analytical matrices (`backprop_tt_edges_res12`, `compute_tt_matrix_res12`, `build_wide_feature_table_res12`, `[REG-WIDE-01]`).
2. **Strict 1NF Flat Relational Schemas (`[GLOBAL-ARC-45]`) & C++ Bitwise H3 Macros (`[GLOBAL-ARC-49]`)**: Zero `STRUCT`, zero nested arrays, and zero `UNNEST` across the entire routing and analytical subgraph (`stages 25, 30..38, and 52`), preventing DuckDB Vector Capacity Skew.
3. **Deterministic Mathematical Bounds** on OS processes, Python threads, C++ engine threads, and RAM (`[GLOBAL-ARC-42]`, `[GLOBAL-ARC-48]`).

---

## 1. Reference Hardware Profile (`very_aggressive` in `config/ini/global_dags.ini`)
```ini
very_aggressive = {
    "cpu_max_workers": 30,
    "io_max_workers": 128,
    "spatial_batch_size_cpu": 10000,
    "spatial_batch_size_io": 500,
    "parquet_row_group_size": 100000,
    "max_memory_per_thread": "2GB",
    "max_memory_global": "48GB"
}
```

---

## 2. Taxonomy of a Worker: Spawned Process vs. Thread vs. Master DuckDB C++
The engine uses three orthogonal concurrency primitives managed through `BaseProcessor` and `BaseMapReduceProcessor`:

1. **Spawned OS Process Worker (`ProcessPoolExecutor` with `mp_context="spawn"`, `[GLOBAL-ARC-48]`)**:
   - **What it is**: An independent OS child process with its own PID, private virtual address space, and dedicated Python interpreter (100% immune to the Python GIL and POSIX `fork()` mutex deadlocks).
   - **Internal Thread Confinement (`BaseMapReduceProcessor.init_worker_connection`)**: Every spawned worker locks its internal C++ engines to **1 thread** (`pa.set_cpu_count(1)`, `pa.set_io_thread_count(1)`, `PRAGMA threads=1`) to prevent thread oversubscription ($30 \times 32 = 960\text{ threads}$).
   - **Where it is used**:
     - **`build_entity_store` (`10`)**: `30` spawned workers executing vectorized PyArrow WKB H3 indexing (`_h3_polygon_wkb_to_cells_arrow_udf`, `ST_Segmentize_UDF`, `ST_DumpPoints_UDF`).
     - **`build_entity_clipped_store` (`11`)**: `30` spawned workers executing physical H3 cell intersection (`ST_Intersection`) and `ST_ExtractMultiParts_UDF`, consolidated via a Zero-RAM virtual `VIEW` (`create_chunks_view`, `[GLOBAL-ARC-44]`).
     - **`snap_facade_entities_res12` (`19`)**: `30` spawned workers processing `h3_res8` spatial blocks sorted in **Longest Processing Time first (`LPT`)** order (`_get_lpt_sorted_r8_cells`) with capped micro-batch step `step = min(64, max(r8_batch_sz, ceil(N / (max_w * 4))))` (`r8_micro_batch_size = 4`, `k=1` halo ring), `tmp_road_magnets` exposed as a `TEMP VIEW`, spillable `ARG_MIN`/`ANY_VALUE`/`MIN` chunk assembly, and `engine.mode = "disk"` 8-quantile pre-sorted spill + $O(1)$ RAM streaming merge (Section 6).

2. **Python I/O Thread Worker (`ThreadPoolExecutor`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-39]`)**:
   - **What it is**: A lightweight POSIX thread inside `MainProcess` releasing the GIL during HTTP socket waits (`urllib3` / `requests`) against the Dual-Valhalla containers (`valhalla_io_workers = 24`). Zero SQL is executed inside HTTP callbacks (`[GLOBAL-ARC-39]`).
   - **Where it is used**:
     - **`route_valhalla_sparse_res11` (`35`)**: Concurrent HTTP `/sources_to_targets` matrix requests streamed in waves of `64` `h3_res6` tiles (`valhalla_matrix_src_chunk = 40`, `valhalla_matrix_tgt_chunk = 60`, `valhalla_io_workers = 24`), streamed to ZSTD Parquet chunks (`row_group_size = 100000`) and merged in $O(1)$ RAM.
     - **`probe_regional_macro_routes` (`36`)**: Concurrent HTTP `/sources_to_targets` matrix requests (`valhalla_io_workers = 24`) from representative `parent_res9` anchors to `is_macro_regional_target = true` targets, plus `/route` (`costing = "multimodal"`) transit hub probes (`transit_hub_probes_res9`).

3. **Master DuckDB C++ Vectorized Engine (`PRAGMA threads = 30`, `PRAGMA memory_limit = '48GB'`)**:
   - **What it is**: Native C++ morsel-driven parallelism inside a single DuckDB connection in `MainProcess` when `context_id` does not contain `"worker"`.
   - **Key vectorization mechanisms (`[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`)**:
     - Pure C++ bitwise macro `h3_to_parent_macro(cell, parent_res)` computing hierarchical H3 parents in $O(1)$ CPU registers without Python transitions,
     - Bounded $O(N)$ Hash Joins partitioned on `h3_res8` / `h3_res7` parents (`h3_to_parent_macro(..., 7)`) and bounded lat/lon windows,
     - Zero-Copy PyArrow / NumPy matrix assembly (`fetchnumpy()` + `pa.Table.from_arrays()`) in `build_wide_feature_table_res12` (`52`).

---

## 3. Asymmetric Thread & RAM Calculation Formula (`core/engine.py` — `[GLOBAL-ARC-42]`)
- **Isolated Worker Connection (`"worker" in context_id.lower()`)**:
  $$\text{safe\_gb} = \max\left(1, \min\left(\text{max\_memory\_per\_thread}, \left\lfloor \frac{\text{max\_memory\_global}}{\text{cpu\_max\_workers}} \right\rfloor\right)\right)$$
  With `very_aggressive` (`max_memory_global = 48GB`, `cpu_max_workers = 30`, `max_memory_per_thread = 2GB`), `safe_gb = min(2, floor(48 / 30)) = 1 GB` per worker (`PRAGMA memory_limit = '1GB'`, `PRAGMA threads = 1`), bounding worst-case aggregate worker RAM to $30 \times 1\text{ GB} = \mathbf{30\text{ GB}}$ (ensuring co-residence with calibrated Dual Valhalla under the `<= 80 GB` 3-container RSS target) with automatic `data/temp_spill` cleanup on `close()` (`[GLOBAL-ARC-23]`).
- **Master / Reducer / Audit Connection (`"worker" not in context_id.lower()`)**:
  `PRAGMA memory_limit = '48GB'` and `PRAGMA threads = 30`.
- **NVMe Spill Cap & GTFS Temp Routing (`[GLOBAL-ARC-23]`, `[GLOBAL-ARC-42]`)**:
  - In `engine.mode = "disk"`, `get_duckdb_connection()` enforces `SET max_temp_directory_size = '100GB'` (`config/ini/global_dags.ini`: `engine.max_temp_directory_size = 100GB`) after `PRAGMA temp_directory` (DuckDB `1.5.6` has no configurable spill compression flag beyond `temp_file_encryption=false`).
  - `GtfsCatalogMixin.resolve_operator_gtfs_source()` routes `gtfs_qcheck_` temporary zip extractions to NVMe `config["engine.temp_dir"]` instead of the Docker `/tmp` overlay.
  - Dual-Valhalla co-residence is hard-capped in `docker-compose.yml` (`mem_limit: ${VALHALLA_MEM_LIMIT:-16g}`, `VALHALLA_CONCURRENCY=${VALHALLA_CONCURRENCY:-12}`, runtime `jq` patch enabling `thor.clear_reserved_memory = true` in `/tmp/valhalla_runtime.json`), maintaining the 3-container combined RSS budget at `<= 80 GB`.

---

## 4. Complete 19-Stage DAG Concurrency & Resource Matrix (`very_aggressive` Profile)

| `idx` | Stage `id` | Concurrency Model (`Executor` / `Processor`) | Spawned Processes | Python Threads | C++ Threads / Unit | DuckDB RAM Cap | Max RAM Ceiling |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `00` | `ingest_overture_transit` | Master C++ + Overture `standard_gauge` rail fallback | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `10` | `build_entity_store` | **Prep**: Master C++<br>**H3 Index**: `ProcessPoolExecutor` (`spawn`) | `0`<br>**`30`** | `1`<br>`1` | `30` (Master DDB)<br>`1` DDB + `1` Arrow | `48 GB` master<br>`1 GB` / worker | `48 GB`<br>**`30 GB` pool** |
| `11` | `build_entity_clipped_store` | **Map**: `ProcessPoolExecutor` (`spawn`)<br>**Reduce**: Master `VIEW` (`create_chunks_view`) + `COPY` | **`30`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`30` (Master DDB) | `1 GB` / worker<br>`48 GB` master | **`30 GB` pool**<br>`48 GB` |
| `12` | `filter_entity_store` | Master C++ Bi-Level Filter + `Res 15` Anti-Stacking Dedup | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `18` | `build_road_magnets_res12` | Master C++ `1:N` Road Topology + `1:1` `Res 12` Magnets + `0D` PiP Divisions | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `19` | `snap_facade_entities_res12` | **Map**: `ProcessPoolExecutor` (`spawn`, LPT `h3_res8` micro-batches, `step = min(64, ...)`)<br>**Reduce**: Master `VIEW` (`ARG_MIN`/`ANY_VALUE`/`MIN`) + `disk` 8-Quantile Spill (`threads <= 4`) + `O(1)` Merge | **`30`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`30` (or `<= 4` disk spill) | `1 GB` / worker<br>`48 GB` master | **`30 GB` pool**<br>`48 GB` |
| `20` | `compute_local_nuisances_res12` | Master C++ `h3_res8` Halo (`k=3`) `1D_TRACE` & `2D_POLY_BOUNDARY` Distances | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `21` | `build_daas_index_res12` | Master C++ 3D BOSA Morphology, Brand Scoring & 63-Col `super_magnet_index` | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `30` | `prep_origins_res11` | Master C++ `Res 12 -> Res 11` Anchor Election & ONEWAY Offset Map | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `25` | `build_pyramid_poles_nms` | Master C++ + PyArrow Ring-3 (`k=3`) Expansion & Adaptive NMS (`nms_k=3`) | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `31` | `prep_targets_0d_point` | Master C++ Sovereign Hygiene Filter, NMS Poles & `origin_res11` Colocation | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `32` | `prep_targets_1d_line` | Master C++ Motorway Onramp Junctions vs Primary/Secondary Intersections | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `33` | `prep_targets_2d_single_street` | Master C++ `Res 11` Single-Street Perimeter & `s1_facade_tiers` (`R1/R2/R3`) | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `34` | `prep_targets_2d_multi_street` | Master C++ `Res 11` Multi-Street 3 Entry Strategies & `sn_perim_tiers` | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` |
| `35` | `route_valhalla_sparse_res11` | **Prep**: Master C++ `d=0` Short-Circuit + `64`-tile `h3_res6` Waves<br>**HTTP**: `ThreadPoolExecutor` (`24` I/O threads) + `O(1)` Streaming Merge (`ParquetWriter`) | `0`<br>`0` | `1`<br>**`24`** | `30` (Master DDB)<br>HTTP I/O + PyArrow | `48 GB` master | `48 GB` |
| `36` | `probe_regional_macro_routes` | **Prep**: Master C++ `parent_res9` Anchors (`64`-tile `h3_res6` Waves)<br>**HTTP**: `ThreadPoolExecutor` (`24` I/O threads, `/sources_to_targets` & `/route`) + `O(1)` Merge | `0`<br>`0` | `1`<br>**`24`** | `30` (Master DDB)<br>HTTP I/O + PyArrow | `48 GB` master | `48 GB` (combined `~90.2–91.4 GB`) |
| `37` | `backprop_tt_edges_res12` | Master C++ Windowed `Res 11/9 -> Res 12` Backpropagation + `O(1)` Streaming `ParquetWriter` & Hist/LAG Audit | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` (observed `9.9 GB`) |
| `38` | `compute_tt_matrix_res12` | Master C++ Zero-HTTP Entity Ranking, Hansen Gravity & 75-Col DaaS Pivot | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` (observed `58.6 GB` RSS) |
| `52` | `build_wide_feature_table_res12` | Master C++ Z-Order Windowed Reachability (`25k` scan / `500k` chunks Z-Order) + Zero-Copy PyArrow Dual Tables | `0` | `1` | `30` (Master DDB) | `48 GB` | `48 GB` (observed `41.2 GB`) |

---

## 5. Z-Order Spatial Sorting & Bounded Window Reachability (`[GLOBAL-ARC-50]`)
Every exported GeoParquet file is physically sorted on disk along the 64-bit integer H3 space-filling curve (`Z-Order`) and verified prior to completion by `_verify_z_order_sorting` in `core/audit/utils_contract_validator.py`:
- **`ORDER BY h3_res12 ASC`**: `road_topology_res12.parquet` (`h3_res12, class_prio, segment_id`), `road_magnets_res12.parquet`, `magnet_bosa_stats_res12.parquet`, `building_3d_bosa_res12.parquet` (`h3_res12, h3_res9, entity_id`), `magnet_nuisances_res12.parquet`, `super_magnet_index.parquet`, `magnet_pyramid_scores_res12.parquet`, `res12_tt_matrix.parquet`, `wide_feature_bool_res12.parquet`, `wide_feature_count_res12.parquet`.
- **`ORDER BY COALESCE(h3_res12, 0), entity_role, entity_id`**: `super_magnet_features.parquet` (composite key preserving unsnapped entities `h3_res12 = NULL` first).
- **`ORDER BY origin_res11 ASC` / `target_res11 ASC`**: `origins_res11.parquet`, `elected_nms_poles_res11.parquet`, `targets_0d_point_res11.parquet`, `targets_1d_line_res11.parquet`, `sparse_edges_res11.parquet` (`origin_res11 ASC, target_res11 ASC, mode ASC`).
- **`ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`**: `res12_tt_edges.parquet`.
- **`ORDER BY h3_cell ASC, hierarchy_level ASC, division_id ASC`**: `division_h3_res9_bridge.parquet`.

In Stage `52` (`build_wide_feature_table_res12`), because both `tmp_wide12_spine` (`h3_res12`) and `res12_tt_edges.parquet` (`origin_res12`) are sorted in ascending H3 Z-Order, `WideRes12MatrixMixin._compute_mode_profile_matrices` scans `res12_tt_edges` in contiguous windows of `z_order_window_size = 25000` magnets (`WHERE e.origin_res12 BETWEEN {r12_lo} AND {r12_hi}` in `03_window_reachability.sql`). This activates **100% Parquet Zone Map Data Skipping**, bounds peak intermediate memory, and guarantees exact `COUNT(DISTINCT entity_idx)` (`DISTINCT_ENTITY_ID`) aggregation across all 4 transport modes.

---

## 6. Stage 19 Disk-Spill, 8-Quantile Pre-Sorted Merge & Real Cross-Border RAM Telemetry (`benelux_fr_de`)

To guarantee `Zero-OOM` execution at corridor scale (`benelux_fr_de`, `61.6M+` facade rows on `tuxedo2` `128 GB RAM`), Stage `19` (`snap_facade_entities_res12`, `core/mixins/overture_build_morphology_store/mixin_overture_morphology_audit.py` & `core/sql/overture_build_morphology_store/02_ov_snapping_3d_and_nuisances.sql`) applies a five-part disk-spill architecture:
1. **Spillable Aggregates & Bounded Micro-Batches**: Ordered non-spillable `FIRST(... ORDER BY ...)` aggregates are replaced by `ARG_MIN`/`ANY_VALUE`/`MIN` in chunk assembly and final tables; LPT micro-batch size is capped at `step = min(64, max(r8_batch_sz, ceil(N / (max_w * 4))))`; `tmp_road_magnets` is bound as a `TEMP VIEW` with targeted `snap_r8_chunks*` cleanup after phase `19.2`.
2. **Thread Throttling (`PRAGMA threads = min(orig_threads, 4)`)**: In `engine.mode = "disk"`, final materialization throttles DuckDB to at most `4` threads (always restored in `finally`), limiting concurrent sort/hash buffers.
3. **Branch-by-Branch `UNION ALL` Spill & 8-Quantile Pre-Sorting**: Each `UNION ALL` branch of `out_super_magnet_features` is spilled individually to `_u_branches/u_<i>.parquet`, then partitioned via `QUANTILE_DISC(h3_res12, [0.125..0.875])` isolating unsnapped rows (`h3_res12 = 0`) in `part_00.parquet` and pre-sorting `part_01..part_0K.parquet` by `(h3_res12 ASC, entity_role ASC, entity_id ASC)`.
4. **Zero-RAM Streaming Merge (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`)**: Final tables are exposed as `VIEW`s and registered in `proc._presorted_export_dirs`, consumed row-group by row-group in $O(1)$ RAM by `ExportAndAuditMixin._stream_merge_presorted_chunks()` (`executors/mixins/base_executor/mixin_export_audit.py`, ZSTD `pq.ParquetWriter`), followed by automatic `snap_final_spill*` workspace purge on `managed_processor` exit.

### Observed Cross-Border Telemetry (`benelux_fr_de` on `tuxedo2`, `128 GB RAM`)
| Run ID | Stage | Duration | Output Volume & ZSTD Size | Peak Container RAM & DuckDB Spill |
| :--- | :---: | :---: | :--- | :--- |
| `ISO_20261130T155749` | `19` (`snap_facade_entities_res12`) | `1,378.79 s` | `61,593,299` rows (`2,479.112 MB`, `1,226` RG) | `geo-etl` peak `32,340.6 MB`, spill `9,282.46 MB` (`17,129` files) |
| `ISO_20261130T155749` | `33` (`prep_targets_2d_single_street`) | — | — | `geo-etl` peak `50,875.8 MB` |
| `ISO_20261130T163649` | `35` (`route_valhalla_sparse_res11`) | `6,346.12 s` | `470,141,955` rows (`1,728.674 MB`, `9,373` RG) | Combined peak `~84.3 GB` (`geo-etl 17,101.2 MB` + `v1 33,389.9 MB` + `v2 33,828.1 MB`), spill `1,904.71 MB` |
| `ISO_20261130T163649` | `36` (`probe_regional_macro_routes`) | `932.47 s` | `20,633,539` rows (`101.969 MB`, `207` RG) | **Combined peak `~91.4 GB`** (`geo-etl 52,082.5 MB` + `v1 18,636.8 MB` + `v2 20,657.1 MB`), spill `10,699.31 MB` |
| **`ISO_20261130T194253`** (`P3_A1`, 19/19 Warm) | **`00..52` Total** (`stages="0-100"`) | **`5,205.11 s`** (`1.45 h`) | `19/19` stages, `0` fallback, `30,442.5 MB` ZSTD total | Global `geo-etl` peak `58,642.5 MB` (Stage `38`), max spill `10,805.16 MB` (Stage `36`) |
| `ISO_20261130T194253` | `18` (`build_road_magnets_res12`) | `665.85 s` | `37,930,905` rows (`839.224 MB`, `380` RG) | `geo-etl 33,121.1 MB` + `v1 18,299.9 MB` + `v2 20,145.9 MB` (`~71.6 GB`), spill `0.0 MB` |
| `ISO_20261130T194253` | `19` (`snap_facade_entities_res12`) | `1,379.01 s` | `61,593,299` rows (`2,479.142 MB`, `1,227` RG) | `geo-etl 33,691.1 MB` + `v1 18,299.1 MB` + `v2 20,145.6 MB` (`~72.1 GB`), spill `9,508.17 MB` (`17,130` files) |
| `ISO_20261130T194253` | `35` (`route_valhalla_sparse_res11`, Warm) | `511.88 s` | `470,147,948` rows (`1,728.701 MB`, `9,370` RG) | `geo-etl 18,263.8 MB` + `v1 21,450.7 MB` + `v2 23,403.9 MB` (`~63.1 GB`), spill `1,884.48 MB` (`48` files) |
| `ISO_20261130T194253` | `36` (`probe_regional_macro_routes`, Warm) | `214.76 s` | `20,633,542` rows (`101.989 MB`, `207` RG) | `geo-etl 50,920.5 MB` + `v1 18,676.4 MB` + `v2 20,558.2 MB` (`~90.2 GB`), spill `10,805.16 MB` (`12` files) |
| `ISO_20261130T194253` | `37` (`backprop_tt_edges_res12`) | `422.58 s` | **`1,451,635,644` rows** (`4,920.994 MB`, `28,951` RG) | **`geo-etl 9,913.9 MB`** + `v1 18,175.4 MB` + `v2 20,532.8 MB` (`~48.6 GB`), spill `5,144.99 MB` (`366` files) |
| `ISO_20261130T194253` | `38` (`compute_tt_matrix_res12`) | `742.53 s` | `17,206,262` rows (`978.976 MB`, `172` RG) | **Combined peak `~97.4 GB`** (`geo-etl 58,642.5 MB` + `v1 18,176.6 MB` + `v2 20,533.3 MB`), spill `0.0 MB` |
| `ISO_20261130T194253` | `52` (`build_wide_feature_table_res12`) | `214.91 s` | `34,415,742` rows (`2 × 17,207,871`, `348.210 MB`, `346` RG) | `geo-etl 41,180.5 MB` + `v1 18,175.4 MB` + `v2 20,532.2 MB` (`~79.9 GB`), spill `370.31 MB` (`70` files) |

---

## 7. 3-Container cgroup v2 Telemetry (`anon` vs `file` Cache, PIDs) & `tmp/` Footprint (`[GLOBAL-ARC-46]`, `[TOOL-DEVEX-06]`)

To distinguish non-reclaimable anonymous heap/stack allocations (`anon`) from reclaimable Linux Page Cache (`file` / `mmap` tiles in Valhalla) and detect process or scratch-disk leaks in real time, `core/telemetry_docker.py` delegates cgroup v2 parsing and directory scanning to `core/utils/logging/docker_cgroup_stats.py` and persists **29-column** ZSTD heartbeats in `logs/telemetry_heartbeats.parquet` (3-way SSOT parity across `meta_prompt.yaml`, `config/contracts/contract_telemetry.yaml`, and `_HEARTBEAT_SCHEMA`):

1. **Per-Container Memory Breakdown (`geo-etl`, `valhalla`, `valhalla-2`)**:
   - **Working Set (`*_ram_mb`)**: `max(0, usage - inactive_file)` (fallback `cache` on cgroup v1), matching `docker stats` memory accounting.
   - **Anonymous Heap (`*_ram_anon_mb`)**: cgroup v2 `memory_stats.stats.anon` (fallback `rss` on cgroup v1) — isolates true DuckDB/Python/Valhalla heap pressure from `mmap` tile cache.
   - **File Page Cache (`*_ram_cache_mb`)**: cgroup v2 `memory_stats.stats.file` (`active_file + inactive_file`, fallback `cache` on cgroup v1).
   - **Process/Thread Count (`*_pids`)**: `pids_stats.current` for detecting zombie workers or thread leaks.
2. **Scratch Disk Separation (`data/temp_spill/` vs `tmp/`)**:
   - `temp_spill_files` / `temp_spill_mb` track DuckDB temporary spill (`config['engine.temp_dir']`) and trigger a blocking **`[FAIL-TEMP-SPILL-LEAK]`** (`exit_code = 1`) if `temp_spill_files > 0` on `STAGE_END`.
   - `tmp_dir_files` / `tmp_dir_mb` track `/app/tmp/` via iterative `os.scandir` (`scan_dir_footprint()`) and emit a non-blocking **`[WARN-TMP-DIR-GROWTH]`** when `STAGE_END - STAGE_START` grows by `> 5.0 MB` or `> 0` files.
3. **Forensic Inspection & Inter-Run Comparison (`make capsule-inspect [compare=...]`)**:
   - The `R1` stage summary table exposes **26 columns** (`ETL_Anon`, `ETL_Cache`, `V1_Anon`, `V2_Anon`, `3C_RAM_MB`, `ETL_PIDs`, `V1_PIDs`, `V2_PIDs`, `Tmp_F`, `Tmp_MB`) via `build_heartbeat_r1_query()`, with automatic schema introspection ensuring seamless backward compatibility with legacy 18-column capsules.
   - `compare=<ref_run_id>` displays **15 columns**, preserving `Delta_Rows` at index `9` while appending `Delta_V1`, `Delta_V2`, `Delta_3C`, `Delta_Spill`, and `Delta_Tmp` at indices `10..14`.
