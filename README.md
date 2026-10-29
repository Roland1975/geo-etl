# README.md
# VERSION ID: 09

# GEO ETL & QGIS Unified Environment (`v1.28`)

High-concurrency geospatial ETL pipeline built on **DuckDB Spatial (C++)**, **PyArrow Zero-Copy IPC**, **Uber H3** multi-resolution indexing (`[8, 9, 10, 11]`), and **Valhalla** multimodal routing[cite: 1]. Uses **Conda-forge** to link GDAL with Apache Arrow for native **GeoParquet** I/O and **QGIS Desktop** inspection[cite: 1].

---

## 1. Architecture & Canonical 17-Stage DAG (`idx` / `id`)

The pipeline is orchestrated as a Directed Acyclic Graph (`config/ini/00_global.ini`) decoupling the base-10 CLI/display order (`idx`) from the immutable primary key (`id`)[cite: 1]:

| `idx` | Primary Key (`id`) | `qa_role` | Stage Responsibility |
| :---: | :--- | :--- | :--- |
| `00` | `ingest_overture_transit` | `semantic_mapping` | Data-driven WGS84 ingestion (Overture 2026-10-21.0, FR/NL labels, divisions & GTFS Baseline)[cite: 1]. |
| `10` | `build_entity_store` | `spatial_indexing` | Master C++ BBOX clip, EPSG:3812 reprojection, simplification & `spawn` WKB H3 indexing (`[8, 9, 10]`)[cite: 1]. |
| `11` | `build_entity_clipped_store` | `spatial_clipping` | `spawn` C++ physical H3 cell geometry clipping (`ST_Intersection` + `ST_ExtractMultiParts_UDF`)[cite: 1]. |
| `12` | `filter_entity_store` | `semantic_filtering` | Bi-level semantic pruning & vectorized H3 Res 15 anti-stacking deduplication[cite: 1]. |
| `15` | `build_division_store` | `division_store` | 5-level administrative contours (`L1..L5` in EPSG:3812) & zero-UNNEST flat H3 Res 9 bridge[cite: 1]. |
| `16` | `topology_face_to_face` | `topology` | Parent road merge, `spawn` flat-cap lateral offset ray-casting & 1-N building occlusion[cite: 1]. |
| `18` | `build_super_entity_store` | `super_entity_store` | Unified 8-theme SuperPOI & site consolidation (`super_entities_atomic` & `super_sites_consolidated`) + `topo_flags`[cite: 1]. |
| `20` | `build_feature_store` | `spatial_feature_store` | Concurrent multi-resolution (`[8, 9, 10]`) flat vertical Node Schema consuming `super_entities_atomic`[cite: 1]. |
| `30` | `build_isochrone_origins` | `routing_origins` | Concentric H3 Res 12 Ring-Search network anchoring across `[8, 9, 10]`[cite: 1]. |
| `31` | `build_isochrones` | `isochrone_raw` | Pure I/O Valhalla WKB extraction (128 HTTP threads) & topological island detection[cite: 1]. |
| `32` | `polyfill_isochrones` | `coverage_matrix` | `spawn` Multi-Process flat H3 Res 9 polyfill & Z-Order sorting[cite: 1]. |
| `33` | `smooth_isochrones` | `isochrone_smoothing` | Optional `spawn` adaptive concave/convex morphological hulls over Z-Order windows[cite: 1]. |
| `40` | `compute_metrics` | `accessibility_metrics` | Unified Map-Reduce Z-Ordered EQUI-JOIN & Zero-RAM `VIEW` 14-counter scalar accessibility engine[cite: 1]. |
| `51` | `build_context_store_res10` | `context_store_res10` | H3 Res 10 `STRUCT` & `MAP` context store consuming `topo_flags`, imputed buildings & 4 diagnostic flags[cite: 1]. |
| `52` | `build_wide_feature_table_res11` | `wide_feature_table_res11` | Targeted H3 Res 10 -> Res 11 C++ clipping, relational inheritance & 100% flat boolean matrix[cite: 1]. |
| `98` | `map_res8_cube` | `datamart_cube_map` | Map Phase: Multi-resolution (`Res 8..11`, `dim_1..dim_5`) sparse INT64 OLAP cube with distinct `h3_res10` counts[cite: 1]. |
| `99` | `reduce_res8_reports` | `stats_cube_reduce` | Reduce Phase: Partitioned Late Cartesian Hydration, `datamart_reduced_reports_resX.parquet` & `2d/3d/4d` ASCII reports[cite: 1]. |

---

## 2. Quick Start & Daily Commands

```bash
# 1. Build and start background services (ETL & Valhalla Routing)
docker compose build geo-etl
docker compose up -d geo-etl valhalla

# 2. Toggle active DAG stages by business idx range, unit idx, or primary key id
make activate aliases="0-99" release=2026-10-21.0 dataset=brussels toi=brussels
make activate aliases="18,20,40,51,52,98,99"

# 3. Execute the ETL DAG pipeline
make etl

# 4. Export consolidated run validation bundle to tmp/validation_<run_id>.txt
make export_validate
make export_validate run="ISO_20261028T224627_2026-10-21.0_brussels_brussels" incl="18,20,40,99"

# 5. Run Static Type Analysis (Mypy) & Unit Tests (Pytest Tollgate)
make test

# 6. Instant H3 or GeoJSON visual debugging on geojson.io
make view h3="88184a56a3fffff"

# 7. Export physical codebase for LLM auditing (Lean by default, yaml=1 or all=1)
make export v=v1.28
```

---

## 3. Technical Guides (`docs/guides/`)

Detailed infrastructure, concurrency, and routing procedures are maintained in dedicated fractal guides[cite: 1]:
* **[01 — Bare-Metal Setup, Storage & Docker-out-of-Docker (`tuxedo1` / `tuxedo2`)](docs/guides/01_bare_metal_and_dood.md)**[cite: 1]
* **[02 — High-Concurrency Scale-Up, Worker Taxonomy & Z-Order Architecture](docs/guides/02_concurrency_and_scale_up.md)**[cite: 1]
* **[03 — Multimodal Valhalla Routing Graph & GTFS Transit Baseline](docs/guides/03_valhalla_and_gtfs_baseline.md)**[cite: 1]

---

## 4. AI Collaboration Workflow: `/PROTO` vs `/PROD`

* **Prototype Mode (`/PROTO`)**: Rapid algorithmic exploration[cite: 1]. Temporarily suspends SSOT YAML updates, `pytest` generation, and `[REG-X]` traceability tags to deliver raw executable SQL/Python snippets[cite: 1].
* **Consolidation Mode (`/PROD`)**: Full industrial governance (`meta_prompt.yaml`)[cite: 1]. Enforces strict Mypy typing, Fail-Fast exception handling (`StrictConfig`), architectural tags, `ContractMockBuilder` unit tests, and SSOT YAML updates[cite: 1].