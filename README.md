# README.md
# VERSION ID: 08

# GEO ETL & QGIS Unified Environment (`v1.00`)

High-concurrency geospatial ETL pipeline built on **DuckDB Spatial (C++)**, **PyArrow Zero-Copy IPC**, **Uber H3** multi-resolution indexing (`[8, 9, 10]`), and **Valhalla** multimodal routing. Uses **Conda-forge** to link GDAL with Apache Arrow for native **GeoParquet** I/O and **QGIS Desktop** inspection.

---

## 1. Architecture & DAG Primary Key Nomenclature (`idx` / `id`)

The pipeline is orchestrated as a Directed Acyclic Graph (`config/ini/00_global.ini`) decoupling the base-10 CLI/display order (`idx`) from the immutable primary key (`id`):

| `idx` | Primary Key (`id`) | `qa_role` | Stage Responsibility |
| :---: | :--- | :--- | :--- |
| `00` | `ingest_overture_transit` | `semantic_mapping` | Data-driven WGS84 ingestion (Overture Maps + GTFS Baseline). |
| `10` | `build_entity_store` | `spatial_indexing` | C++ BBOX clip, EPSG:3812 reprojection & `spawn` WKB H3 indexing. |
| `11` | `filter_entity_store` | `semantic_filtering` | Bi-level semantic pruning & vectorized H3 Res 15 anti-stacking. |
| `20` | `build_feature_store` | `spatial_feature_store` | Concurrent multi-resolution (`[8, 9, 10]`) vertical Node Schema. |
| `30` | `build_isochrone_origins` | `routing_origins` | Concentric H3 Res 12 Ring-Search network anchoring (`[8, 9, 10]`). |
| `31` | `build_isochrones` | `isochrone_raw` | Pure I/O Valhalla WKB extraction (128 HTTP threads) & island flag. |
| `32` | `polyfill_isochrones` | `coverage_matrix` | `spawn` Multi-Process flat H3 Res 9 polyfill & Z-Order sorting. |
| `33` | `smooth_isochrones` | `isochrone_smoothing` | Optional `spawn` adaptive concave/convex morphological hulls. |
| `40` | `compute_metrics` | `metrics_map` | Map Phase: Z-Ordered contiguous origin range EQUI-JOIN metrics. |
| `41` | `assemble_metrics` | `accessibility_metrics` | Reduce Phase: Zero-RAM virtual `VIEW` scalar consolidation. |
| `50` | `topology_face_to_face` | `topology` | Concentric ray-casting street-to-building 1-N occlusion topology. |
| `60` | `qa` | `qa_portal` | Hybrid MVC + DuckDB Quality Assurance Hub, Spokes & MapLibre lab. |

---

## 2. Quick Start & Daily Commands

```bash
# 1. Build and start background services (ETL & Valhalla Routing)
docker compose build geo-etl
docker compose up -d geo-etl valhalla

# 2. Toggle active DAG stages by business idx range, unit idx, or primary key id
make activate aliases="30-41"
make activate aliases="build_entity_store,filter_entity_store,qa"

# 3. Execute the ETL DAG pipeline
make etl

# 4. Run Static Type Analysis (Mypy) & Unit Tests (Pytest Tollgate)
make test

# 5. Instant H3 or GeoJSON visual debugging on geojson.io
make view h3="88184a56a3fffff"

# 6. Export full physical codebase for LLM auditing
make export v=v1.00
```

---

## 3. Technical Guides (`docs/guides/`)

Detailed infrastructure, concurrency, and routing procedures are maintained in dedicated fractal guides:
* **[01 — Bare-Metal Setup, Storage & Docker-out-of-Docker (`tuxedo1` / `tuxedo2`)](docs/guides/01_bare_metal_and_dood.md)**
* **[02 — High-Concurrency Scale-Up, Worker Taxonomy & Z-Order Architecture](docs/guides/02_concurrency_and_scale_up.md)**
* **[03 — Multimodal Valhalla Routing Graph & GTFS Transit Baseline](docs/guides/03_valhalla_and_gtfs_baseline.md)**

---

## 4. AI Collaboration Workflow: `/PROTO` vs `/PROD`

* **Prototype Mode (`/PROTO`)**: Rapid algorithmic exploration. Temporarily suspends SSOT YAML updates, `pytest` generation, and `[REG-X]` traceability tags to deliver raw executable SQL/Python snippets.
* **Consolidation Mode (`/PROD`)**: Full industrial governance (`meta_prompt.yaml`). Enforces strict Mypy typing, Fail-Fast exception handling (`StrictConfig`), architectural tags, `ContractMockBuilder` unit tests, and SSOT YAML updates.