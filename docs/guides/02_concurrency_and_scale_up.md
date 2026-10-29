# docs/guides/02_concurrency_and_scale_up.md
# VERSION ID: 02

# High-Concurrency Scale-Up Architecture (`v1.28`): Multi-Resolution H3, `spawn` Workers & Z-Ordering

Scaling the 17-stage DAG pipeline to metropolitan and national datasets on `tuxedo2` (32 logical threads / 123.2 GiB RAM) combines[cite: 1]:
1. **Multi-Resolution Upstream & Analytical Storage (`global.h3_resolutions = [8, 9, 10]`, `Res 11` Wide Table)** across `build_entity_store`, `build_entity_clipped_store`, `build_super_entity_store`, `build_feature_store` (`res8`, `res9`, `res10`), `build_isochrone_origins` (Network-Anchored Origins `res8`, `res9`, `res10` snapped via concentric H3 Resolution 12 Ring Search `[REG-VAL-04]`), `build_context_store_res10`, and `build_wide_feature_table_res11` (`[REG-WIDE-01]`)[cite: 1].
2. **Active Business Resolution (`global.active_h3_resolution = 9`)** with resolution-agnostic contracts (`origin_h3_cell`, `isochrone_h3_cell`, `parent_h3_cell`) across `build_division_store`, `build_isochrones`, `polyfill_isochrones`, `smooth_isochrones`, and the unified Map-Reduce `compute_metrics` stage (`[REG-H3-RES-01]`, `[REG-METRICS-01]`)[cite: 1].
3. **Deterministic Mathematical Bounds** on OS processes, Python threads, C++ engine threads, and RAM (`[GLOBAL-ARC-42]`, `[GLOBAL-ARC-48]`)[cite: 1].

---

## 1. Reference Hardware Profile (`very_aggressive` in `config/ini/00_global.ini`)
```ini
very_aggressive = {
    "cpu_max_workers": 28,
    "io_max_workers": 128,
    "spatial_batch_size_cpu": 10000,
    "spatial_batch_size_io": 500,
    "parquet_row_group_size": 100000,
    "max_memory_per_thread": "2GB",
    "max_memory_global": "64GB"
}
```

---

## 2. Taxonomy of a "Worker": Thread vs. Spawned Process vs. C++ Engine Thread
The codebase uses three distinct concurrency primitives through `BaseMapReduceProcessor`[cite: 1]:

1. **Python Thread Worker (`ThreadPoolExecutor`)**:
   - **What it is**: A lightweight POSIX thread created inside the **single parent `MainProcess`** (shares the same OS PID, virtual memory space, and Python GIL)[cite: 1].
   - **Where it is used**:
     - **`build_feature_store` & `build_isochrone_origins`**: 3 concurrent threads building the `[8, 9, 10]` resolution tables in parallel on isolated DuckDB connections[cite: 1].
     - **`build_isochrones` (`valhalla_worker_X`)**: 128 concurrent threads waiting on HTTP network sockets (`requests`)[cite: 1]. Because `requests` (`urllib3` socket wait) and DuckDB's `COPY` release the GIL in C, 128 threads saturate all 32 cores of the `valhalla` container while keeping `geo-etl` at ~3.5 GB RAM[cite: 1].
     - **`compute_metrics` (`metrics_worker_X`)**: 28 concurrent threads executing contiguous Z-Order range EQUI-JOIN queries against `feature_store_res9`, immediately assembled via a Zero-RAM virtual `VIEW` in the same stage (`[REG-METRICS-01]`, `[GLOBAL-ARC-44]`)[cite: 1].

2. **Spawned OS Process Worker (`ProcessPoolExecutor` with `mp_context="spawn"`)**:
   - **What it is**: A completely independent **OS child process** with its own PID, private virtual memory space, and independent Python interpreter (100% immune to the Python GIL)[cite: 1].
   - **Where it is used (`[GLOBAL-ARC-48]`)**:
     - **`build_entity_store` (`idx_worker_<schema>_X`)**: 28 spawned processes executing vectorized PyArrow WKB H3 indexing (`_h3_polygon_wkb_to_cells_arrow_udf`, `ST_Segmentize_UDF`, `ST_DumpPoints_UDF`)[cite: 1].
     - **`build_entity_clipped_store` (`clip_worker_<schema>_X`)**: 28 spawned processes executing physical H3 cell intersection (`ST_Intersection`), `ST_ExtractMultiParts_UDF`, and fragment `h3_res10` re-indexing[cite: 1].
     - **`topology_face_to_face` (`topo_worker_X`)**: 28 spawned processes generating flat-cap lateral parallel offset ray points (`ST_LateralOffsetPoints_UDF`) on reconstituted parent road segments[cite: 1].
     - **`polyfill_isochrones` (`polyfill_worker_X`) & `smooth_isochrones` (`smooth_worker_X`)**: 28 spawned processes executing H3 polyfill at Resolution 9 into 1D PyArrow tables and `shapely` adaptive concave/convex hull wrapping[cite: 1].
   - **Internal Thread Confinement (`BaseMapReduceProcessor.init_worker_connection`)**: Every spawned worker immediately locks its internal C++ engines to **1 thread** (`pa.set_cpu_count(1)`, `pa.set_io_thread_count(1)`, `PRAGMA threads=1`) to prevent thread oversubscription ($28 \times 32 = 896\text{ threads}$)[cite: 1].

3. **Master DuckDB C++ Threads (`PRAGMA threads=28` in `MainProcess`)**:
   - **What it is**: Native C++ threads managed internally by a single DuckDB connection in `MainProcess` when `context_id` does **not** contain `"worker"`[cite: 1].

---

## 3. Asymmetric Thread & RAM Calculation Formula (`core/engine.py` — `[GLOBAL-ARC-42]`)
- **Isolated Worker Connection (`"worker" in context_id.lower()`)**:
  $$\text{safe\_gb} = \max\left(1, \min\left(\text{max\_memory\_per\_thread}, \left\lfloor \frac{\text{max\_memory\_global}}{\text{cpu\_max\_workers}} \right\rfloor\right)\right)$$
  With `very_aggressive` (`max_memory_global = 64GB`, `cpu_max_workers = 28`, `max_memory_per_thread = 2GB`), `PRAGMA memory_limit` is capped at $\mathbf{2\text{ GB}}$ per worker (`PRAGMA threads=1`), bounding worst-case aggregate worker RAM to $28 \times 2\text{ GB} = \mathbf{56\text{ GB}}$ with automatic Spill-to-Disk cleanup on `close()` (`[GLOBAL-ARC-23]`)[cite: 1].
- **Master / Reducer / Audit Connection (`"worker" not in context_id.lower()`)**:
  `PRAGMA memory_limit = '64GB'` and `PRAGMA threads = 28`[cite: 1].

---

## 4. Complete 17-Stage DAG Concurrency & Resource Matrix (`very_aggressive` Profile)

| `idx` | Stage `id` | Concurrency Model (`Executor`) | Spawned Processes | Python Threads | C++ Threads / Unit | DuckDB RAM Cap | Max RAM Ceiling |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `00` | `ingest_overture_transit` | Sequential Master (`MainProcess`)[cite: 1] | `0`[cite: 1] | `1`[cite: 1] | `28` (Master DDB)[cite: 1] | `64 GB`[cite: 1] | `64 GB`[cite: 1] |
| `10` | `build_entity_store` | **Clip/Reproj**: Master C++<br>**H3 Index**: `ProcessPoolExecutor` (`spawn`)[cite: 1] | `0`<br>**`28`**[cite: 1] | `1`<br>`1`[cite: 1] | `28` (Master DDB)<br>`1` DDB + `1` Arrow[cite: 1] | `64 GB` master<br>`2 GB` / process[cite: 1] | `64 GB`<br>**`56 GB`**[cite: 1] |
| `11` | `build_entity_clipped_store` | **Map**: `ProcessPoolExecutor` (`spawn`)<br>**Reduce**: Master `VIEW` + `COPY`[cite: 1] | **`28`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`28` (Master DDB) | `2 GB` / process<br>`64 GB` master | **`56 GB`**<br>`64 GB` |
| `12` | `filter_entity_store` | Sequential Master C++ + Vectorized Dedup[cite: 1] | `0`[cite: 1] | `1`[cite: 1] | `28` (Master DDB)[cite: 1] | `64 GB`[cite: 1] | `64 GB`[cite: 1] |
| `15` | `build_division_store` | Master C++ + PyArrow Flat H3 Res 9 Bridge[cite: 1] | `0` | `1` | `28` (Master DDB) | `64 GB` | `64 GB` |
| `16` | `topology_face_to_face` | **Table A**: `ProcessPoolExecutor` (`spawn`)<br>**Table B**: Master C++ Bitwise H3 Join[cite: 1] | **`28`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`28` (Master DDB) | `2 GB` / process<br>`64 GB` master | **`56 GB`**<br>`64 GB` |
| `18` | `build_super_entity_store` | Master C++ 8-Theme Multi-Pass + `topo_flags`[cite: 1] | `0` | `1` | `28` (Master DDB) | `64 GB` | `64 GB` |
| `20` | `build_feature_store` | `ThreadPoolExecutor` (`3` res `[8, 9, 10]`)[cite: 1] | `0`[cite: 1] | **`3`**[cite: 1] | `1` DDB / thread[cite: 1] | `2 GB` / worker[cite: 1] | `6 GB`[cite: 1] |
| `30` | `build_isochrone_origins` | **Ref Set**: Master C++ (Res 12)<br>**Ring Search**: `ThreadPoolExecutor` (`[8, 9, 10]`)[cite: 1] | `0`<br>`0`[cite: 1] | `1`<br>**`3`**[cite: 1] | `28` (Master DDB)<br>`1` DDB / thread[cite: 1] | `64 GB` master<br>`2 GB` / worker[cite: 1] | `64 GB`<br>`6 GB`[cite: 1] |
| `31` | `build_isochrones` | **Map**: `ThreadPoolExecutor` (`128` I/O)<br>**Reduce**: Master `VIEW` + Z-Order `COPY`[cite: 1] | `0`<br>`0`[cite: 1] | `128`<br>`1`[cite: 1] | `1` DDB / thread<br>`28` (Master DDB)[cite: 1] | `2 GB` / worker<br>`64 GB` master[cite: 1] | `56 GB`<br>`64 GB`[cite: 1] |
| `32` | `polyfill_isochrones` | **Map**: `ProcessPoolExecutor` (`28` `spawn`, Res 9)<br>**Reduce**: Master `VIEW` + Z-Order `COPY`[cite: 1] | **`28`**<br>`0`[cite: 1] | `1`<br>`1`[cite: 1] | `1` DDB + `1` Arrow<br>`28` (Master DDB)[cite: 1] | `2 GB` / process<br>`64 GB` master[cite: 1] | **`56 GB`**<br>`64 GB`[cite: 1] |
| `33` | `smooth_isochrones` | **Map**: `ProcessPoolExecutor` (`28` `spawn`)<br>**Reduce**: Master `VIEW` + Z-Order `COPY`[cite: 1] | **`28`**<br>`0`[cite: 1] | `1`<br>`1`[cite: 1] | `1` DDB + `1` Arrow<br>`28` (Master DDB)[cite: 1] | `2 GB` / process<br>`64 GB` master[cite: 1] | **`56 GB`**<br>`64 GB`[cite: 1] |
| `40` | `compute_metrics` | **Map**: `ThreadPoolExecutor` (`28` CPU SQL)<br>**Reduce**: Master `VIEW` + Z-Order `COPY`[cite: 1] | `0`<br>`0` | **`28`**<br>`1` | `1` DDB / thread<br>`28` (Master DDB) | `2 GB` / worker<br>`64 GB` master | **`56 GB`**<br>`64 GB` |
| `51` | `build_context_store_res10` | Master C++ (`STRUCT` & `MAP` + `topo_flags`)[cite: 1] | `0` | `1` | `28` (Master DDB) | `64 GB` | `64 GB` |
| `52` | `build_wide_feature_table_res11` | Master C++ Res 11 Clipping + Flat Boolean[cite: 1] | `0` | `1` | `28` (Master DDB) | `64 GB` | `64 GB` |
| `98` | `map_res8_cube` | Master C++ Multi-Resolution (`8..11`) Sparse Cube[cite: 1] | `0` | `1` | `28` (Master DDB) | `64 GB` | `64 GB` |
| `99` | `reduce_res8_reports` | Per-Report Parquet Chunks + Master `VIEW`[cite: 1] | `0` | `1` | `28` (Master DDB) | `64 GB` | `64 GB` |

---

## 5. Contiguous Z-Order Range Partitioning (`origin_h3_cell` — `[GLOBAL-ARC-50]`)
In `valhalla_flat_h3` (`polyfill_isochrones` output), `parent_h3_cell` is the parent of the *reached cell* (`isochrone_h3_cell`), whereas the Parquet file is physically sorted on disk by `(origin_h3_cell, isochrone_h3_cell)`[cite: 1].
Both `smooth_isochrones` (`logic_smooth_isochrones.py`) and `compute_metrics` (`logic_compute_metrics.py`) extract the sorted list of distinct `origin_h3_cell` and assign contiguous, non-overlapping slices (`WHERE origin_h3_cell >= min_orig AND origin_h3_cell <= max_orig`) to each worker[cite: 1]. This guarantees **100% Parquet Zone Map data skipping**, **zero cross-worker origin duplication**, and **100% exact `COUNT(DISTINCT entity_id)` scalar metrics** consolidated via a Zero-RAM virtual `VIEW`[cite: 1].