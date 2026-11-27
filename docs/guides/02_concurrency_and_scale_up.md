# docs/guides/02_concurrency_and_scale_up.md

# High-Concurrency Scale-Up Architecture (`v1.62`): Multi-Resolution H3, `spawn` Workers & Z-Ordering

Scaling the **20-stage canonical DAG pipeline (`00` to `52`)** to metropolitan (`brussels`) and national (`belgium`) datasets on `tuxedo2` (AMD Ryzen 9 9950X, 16 Physical Cores / 32 Threads, 128 GB RAM) combines:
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
    "max_memory_per_thread": "3GB",
    "max_memory_global": "96GB"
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
     - **`snap_facade_entities_res12` (`19`)**: `30` spawned workers processing `h3_res8` spatial blocks sorted in **Longest Processing Time first (`LPT`)** order (`_get_lpt_sorted_r8_cells`) by micro-batches of `r8_micro_batch_size = 4` cells with a `k=1` halo ring, eliminating tail-latency bottlenecks on dense urban cores.

2. **Python I/O Thread Worker (`ThreadPoolExecutor`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-39]`)**:
   - **What it is**: A lightweight POSIX thread inside `MainProcess` releasing the GIL during HTTP socket waits (`urllib3` / `requests`) against the `valhalla` container (`valhalla_io_workers = 16`). Zero SQL is executed inside HTTP callbacks (`[GLOBAL-ARC-39]`).
   - **Where it is used**:
     - **`route_valhalla_sparse_res11` (`35`)**: Concurrent HTTP `/sources_to_targets` matrix requests over `h3_res8` origin blocks (`valhalla_matrix_src_chunk = 50`, `valhalla_matrix_tgt_chunk = 100`), streamed to ZSTD Parquet chunks (`row_group_size = 100000`).
     - **`probe_regional_macro_routes` (`36`)**: Concurrent HTTP `/sources_to_targets` matrix requests from representative `parent_res9` anchors to `is_macro_regional_target = true` targets, plus `/route` (`costing = "multimodal"`) transit hub probes (`transit_hub_probes_res9`).

3. **Master DuckDB C++ Vectorized Engine (`PRAGMA threads = 30`, `PRAGMA memory_limit = '96GB'`)**:
   - **What it is**: Native C++ morsel-driven parallelism inside a single DuckDB connection in `MainProcess` when `context_id` does not contain `"worker"`.
   - **Key vectorization mechanisms (`[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`)**:
     - Pure C++ bitwise macro `h3_to_parent_macro(cell, parent_res)` computing hierarchical H3 parents in $O(1)$ CPU registers without Python transitions,
     - Bounded $O(N)$ Hash Joins partitioned on `h3_res8` / `h3_res7` parents (`h3_to_parent_macro(..., 7)`) and bounded lat/lon windows,
     - Zero-Copy PyArrow / NumPy matrix assembly (`fetchnumpy()` + `pa.Table.from_arrays()`) in `build_wide_feature_table_res12` (`52`).

---

## 3. Asymmetric Thread & RAM Calculation Formula (`core/engine.py` — `[GLOBAL-ARC-42]`)
- **Isolated Worker Connection (`"worker" in context_id.lower()`)**:
  $$\text{safe\_gb} = \max\left(1, \min\left(\text{max\_memory\_per\_thread}, \left\lfloor \frac{\text{max\_memory\_global}}{\text{cpu\_max\_workers}} \right\rfloor\right)\right)$$
  With `very_aggressive` (`max_memory_global = 96GB`, `cpu_max_workers = 30`, `max_memory_per_thread = 3GB`), `PRAGMA memory_limit` is capped at $\mathbf{3\text{ GB}}$ per worker (`PRAGMA threads=1`), bounding worst-case aggregate worker RAM to $30 \times 3\text{ GB} = \mathbf{90\text{ GB}}$ (leaving $> 33\text{ GB}$ headroom for OS page cache and Valhalla) with automatic `data/temp_spill` cleanup on `close()` (`[GLOBAL-ARC-23]`).
- **Master / Reducer / Audit Connection (`"worker" not in context_id.lower()`)**:
  `PRAGMA memory_limit = '96GB'` and `PRAGMA threads = 30`.

---

## 4. Complete 20-Stage DAG Concurrency & Resource Matrix (`very_aggressive` Profile)

| `idx` | Stage `id` | Concurrency Model (`Executor` / `Processor`) | Spawned Processes | Python Threads | C++ Threads / Unit | DuckDB RAM Cap | Max RAM Ceiling |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `00` | `ingest_overture_transit` | Master C++ + Overture `standard_gauge` rail fallback | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `10` | `build_entity_store` | **Prep**: Master C++<br>**H3 Index**: `ProcessPoolExecutor` (`spawn`) | `0`<br>**`30`** | `1`<br>`1` | `30` (Master DDB)<br>`1` DDB + `1` Arrow | `96 GB` master<br>`3 GB` / worker | `96 GB`<br>**`90 GB`** |
| `11` | `build_entity_clipped_store` | **Map**: `ProcessPoolExecutor` (`spawn`)<br>**Reduce**: Master `VIEW` (`create_chunks_view`) + `COPY` | **`30`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`30` (Master DDB) | `3 GB` / worker<br>`96 GB` master | **`90 GB`**<br>`96 GB` |
| `12` | `filter_entity_store` | Master C++ Bi-Level Filter + `Res 15` Anti-Stacking Dedup | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `15` | `build_division_store` | Master C++ 5-Level Regional Contours + PyArrow Flat `Res 9` Bridge | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `18` | `build_road_magnets_res12` | Master C++ `1:N` Road Topology + `1:1` `Res 12` Magnets + `0D` PiP Divisions | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `19` | `snap_facade_entities_res12` | **Map**: `ProcessPoolExecutor` (`spawn`, LPT `h3_res8` micro-batches of `4`)<br>**Reduce**: Master `VIEW` + BOSA 3D Cascade | **`30`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`30` (Master DDB) | `3 GB` / worker<br>`96 GB` master | **`90 GB`**<br>`96 GB` |
| `20` | `compute_local_nuisances_res12` | Master C++ `h3_res8` Halo (`k=3`) `1D_TRACE` & `2D_POLY_BOUNDARY` Distances | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `21` | `build_daas_index_res12` | Master C++ 3D BOSA Morphology, Brand Scoring & 63-Col `super_magnet_index` | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `30` | `prep_origins_res11` | Master C++ `Res 12 -> Res 11` Anchor Election & ONEWAY Offset Map | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `25` | `build_pyramid_poles_nms` | Master C++ + PyArrow Ring-3 (`k=3`) Expansion & Adaptive NMS (`nms_k=3`) | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `31` | `prep_targets_0d_point` | Master C++ Sovereign Hygiene Filter, NMS Poles & `origin_res11` Colocation | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `32` | `prep_targets_1d_line` | Master C++ Motorway Onramp Junctions vs Primary/Secondary Intersections | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `33` | `prep_targets_2d_single_street` | Master C++ `Res 11` Single-Street Perimeter & `s1_facade_tiers` (`R1/R2/R3`) | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `34` | `prep_targets_2d_multi_street` | Master C++ `Res 11` Multi-Street 3 Entry Strategies & `sn_perim_tiers` | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `35` | `route_valhalla_sparse_res11` | **Prep**: Master C++ `d=0` Short-Circuit + `h3_res8` K-NN Blocks<br>**HTTP**: `ThreadPoolExecutor` (`16` I/O threads) + Master `VIEW` | `0`<br>`0` | `1`<br>**`16`** | `30` (Master DDB)<br>HTTP I/O + PyArrow | `96 GB` master | `96 GB` |
| `36` | `probe_regional_macro_routes` | **Prep**: Master C++ `parent_res9` Anchors<br>**HTTP**: `ThreadPoolExecutor` (`16` I/O threads, `/sources_to_targets` & `/route`) | `0`<br>`0` | `1`<br>**`16`** | `30` (Master DDB)<br>HTTP I/O + PyArrow | `96 GB` master | `96 GB` |
| `37` | `backprop_tt_edges_res12` | Master C++ Vectorized `Res 11/9 -> Res 12` Backpropagation & TC Synthesis | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `38` | `compute_tt_matrix_res12` | Master C++ Zero-HTTP Entity Ranking, Hansen Gravity & 75-Col DaaS Pivot | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |
| `52` | `build_wide_feature_table_res12` | Master C++ Z-Order Windowed Reachability (`25000`) + Zero-Copy PyArrow Dual Tables | `0` | `1` | `30` (Master DDB) | `96 GB` | `96 GB` |

---

## 5. Z-Order Spatial Sorting & Bounded Window Reachability (`[GLOBAL-ARC-50]`)
Every exported GeoParquet file is physically sorted on disk along the 64-bit integer H3 space-filling curve (`Z-Order`) and verified prior to completion by `_verify_z_order_sorting` in `core/audit/utils_contract_validator.py`:
- **`ORDER BY h3_res12 ASC`**: `road_topology_res12.parquet` (`h3_res12, class_prio, segment_id`), `road_magnets_res12.parquet`, `magnet_bosa_stats_res12.parquet`, `building_3d_bosa_res12.parquet` (`h3_res12, h3_res9, entity_id`), `magnet_nuisances_res12.parquet`, `super_magnet_index.parquet`, `magnet_pyramid_scores_res12.parquet`, `res12_tt_matrix.parquet`, `wide_feature_bool_res12.parquet`, `wide_feature_count_res12.parquet`.
- **`ORDER BY COALESCE(h3_res12, 0), entity_role, entity_id`**: `super_magnet_features.parquet` (composite key preserving unsnapped entities `h3_res12 = NULL` first).
- **`ORDER BY origin_res11 ASC` / `target_res11 ASC`**: `origins_res11.parquet`, `elected_nms_poles_res11.parquet`, `targets_0d_point_res11.parquet`, `targets_1d_line_res11.parquet`, `sparse_edges_res11.parquet` (`origin_res11 ASC, target_res11 ASC, mode ASC`).
- **`ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`**: `res12_tt_edges.parquet`.
- **`ORDER BY h3_cell ASC, hierarchy_level ASC, division_id ASC`**: `division_h3_res9_bridge.parquet`.

In Stage `52` (`build_wide_feature_table_res12`), because both `tmp_wide12_spine` (`h3_res12`) and `res12_tt_edges.parquet` (`origin_res12`) are sorted in ascending H3 Z-Order, `WideRes12MatrixMixin._compute_mode_profile_matrices` scans `res12_tt_edges` in contiguous windows of `z_order_window_size = 25000` magnets (`WHERE e.origin_res12 BETWEEN {r12_lo} AND {r12_hi}` in `03_window_reachability.sql`). This activates **100% Parquet Zone Map Data Skipping**, bounds peak intermediate memory, and guarantees exact `COUNT(DISTINCT entity_idx)` (`DISTINCT_ENTITY_ID`) aggregation across all 4 transport modes.
