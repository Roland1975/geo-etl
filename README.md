# README.md

# GEO ETL & QGIS Unified Environment

High-concurrency geospatial ETL pipeline built on **DuckDB Spatial (C++)**, **PyArrow Zero-Copy IPC**, **Uber H3** multi-resolution indexing (`Res 7..12` & `Res 15`), and **Valhalla 3.5.1** multimodal routing. Uses **Conda-forge** to link GDAL with Apache Arrow for native **GeoParquet (`ZSTD`)** I/O and **QGIS Desktop** inspection. Governed by a strict SSOT under `docs/ssot/` (`meta_prompt.yaml`) with dynamic build naming `b<RANK>-lot<N>.<M>`.

---

## 1. N-DAG Architecture (`29` Stages: `7` `iso` + `9` `infra` + `9` `overture` + `4` `exports`)

The pipeline is governed by a declarative 4-DAG registry (`config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `config/ini/exports_dag.ini`, `[GLOBAL-ARC-52]`) decoupling display order (`idx`) from the immutable primary key (`id`):

### 1.1. Analytical DAG `iso` (`7` stages)

| `idx` | Primary Key (`id`) | `qa_role` | Stage Responsibility |
| :---: | :--- | :--- | :--- |
| `15` | `enrich_gtfs_layer_res12` | `enrich_gtfs_layer_res12` | Lean GTFS Res 12 enrichment (0 Overture raw): snaps INFRA GTFS stops/routes onto OVERTURE v3 magnets (`gtfs_magnet_features` 26c) & computes 3 transit nuisances (`gtfs_magnet_nuisances_res12` 11c, 0 WKB). |
| `21` | `build_daas_index_res12` | `build_daas_index_res12` | 63-column DaaS morphological, road-canopy & socio-economic index (`super_magnet_index` with WKB `GEOMETRY('EPSG:3035')` intact for QGIS, direct OVERTURE v3 + Stage 15 GTFS). |
| `25` | `build_pyramid_poles_nms` | `build_pyramid_poles_nms` | Multi-scale Ring-3 ($k=3$) gravity scoring & NMS pole election across Res 11/10/9 (direct OVERTURE v3 + GTFS Stage 15). |
| `31` | `prep_targets_0d_point` | `prep_targets_0d_point` | 0D point routing targets, sovereign lexical hygiene filter & NMS pole integration (direct OVERTURE v3 + GTFS Stage 15). |
| `37` | `backprop_tt_edges_res12` | `backprop_tt_edges_res12` | Zero-HTTP direct INFRA v3 + OVERTURE v3 read & vectorized `Res 11 / Res 9 -> Res 12` edge backpropagation, `ONEWAY` auto penalty & transit synthesis. |
| `38` | `compute_tt_matrix_res12` | `tt_matrix_res12` | Zero-HTTP 75-column DaaS centrality matrix & 4 ratio families (`wide_daas_kpis_cfg.csv`, direct OVERTURE v3 + GTFS Stage 15). |
| `52` | `build_wide_feature_table_res12` | `wide_feature_table_res12` | Dual wide Res 12 boolean/count isochrone tables (`wide_isochrone_tuples_cfg.csv`, direct OVERTURE v3 `ov_division_lookup`). |

### 1.2. Infrastructure DAG `infra` (`9` stages)

| `idx` | Primary Key (`id`) | Stage Responsibility |
| :---: | :--- | :--- |
| `00` | `infra_audit_drop` | Read-only pre-flight audit of monthly raw OSM/GTFS drops, active profiles, dry-run `infra_v3` fingerprints & H3 Res 6 Crescendo plan (`make infra-audit`). |
| `05` | `infra_prep_gtfs` | Universal GTFS calendar patching & multi-country operator pruning (`BE`/`LU`/`FR`/`NL`/`DE`: `STIB`, `SNCB`, `TEC`, `De Lijn`, `Mobiliteit_LU`, etc.). |
| `10` | `infra_build_transit_baseline` | Atomic `ZSTD` GeoParquet transit stop/route baselines & SHA-256 manifest. |
| `20` | `infra_build_valhalla_graph` | Deterministic Valhalla 3.5.1 multimodal tile graph build (`tiles_hash`), mono-PBF or multi-PBF `osmium merge` (`osm_sources_cfg.csv`). |
| `30` | `infra_swap_and_healthcheck` | Exclusive POSIX `LOCK_EX` atomic symlink swap, container recreate & multimodal healthcheck. |
| `40` | `infra_build_isochrones_res9` | OSM-only shared H3 Res 6 pyramid Valhalla isochrones (`scope_filter='shared'`, `shared_isochrones/`, 0 GTFS dependency; defers manifest if 45/50/55 active). |
| `45` | `infra_build_transit_isochrones` | Profile-scoped GTFS multimodal transit isochrones (`scope_filter='profile'`, `transit_isochrones/`, GTFS/walk coverage guard; defers manifest if 50/55 active). |
| `50` | `infra_build_routing_pillars` | GTFS stop snapping (`targets_0d_transit_res11`), NMS fusion (`N1_transit` + `N3_core`) & shared H3 Res 6 routing pillars (`edges_res11_cache`, `macro_edges_res9_cache`, P3 + sentinels; defers manifest if 55 active). |
| `55` | `infra_build_transit_probes` | Intrinsic profile-scoped transit probes (`transit_probes_res9_cache`, `iso_transit(60m)` short-circuit, `<= 7200s` cap, `0` ratio `> 50x`) & final atomic `infra_v3` manifest publication. |

### 1.3. Bronze Data Lake DAG `overture` (`9` stages)

| `idx` | Primary Key (`id`) | Stage Responsibility |
| :---: | :--- | :--- |
| `00` | `overture_fetch_raw` | Isolated `.staging/` download of Overture Maps Bronze Parquets (`15` schemas or `8` lean, auto `TOI + halo`), $O(1)$ PyArrow audit & atomic move under `overture_swap_lock`. |
| `10` | `overture_validate_contracts` | $O(1)$ physical audit (`8` active / `7` passive schemas), BBOX tolerance check & strict DuckDB SQL `LIMIT 0` dry-probe against Stage 00 contracts. |
| `20` | `overture_diff_and_audit` | Arrow schema diff, volume/BBOX deltas, active null-rate/Top-10 stats vs `active_release` baseline, `INFO`/`WARN`/`BREAKING` severity matrix & `overture_diff_report.json`. |
| `30` | `overture_build_division_store` | Dataset-scoped multi-country 5-level administrative contours (`L1..L5` via `division_levels_cfg.csv`, 5-code `language_zone`), flat H3 Res 9 bridge & `country_envelopes.parquet`. |
| `40` | `overture_profile_territory_rules` | Streaming (`<= 4GB` RAM) multi-country profiling of addresses/units, Top-K residuals, 3D + `building_part` calibration, POI brand catalog/chains & Places quality (`derived/profiles/`, `overture_v3`). |
| `48` | `overture_build_road_network` | Phase-1 Overture-only road network (`derived/morphology/`): 1:N road topology & 1:1 Res 12 road magnets (QGIS WKB `GEOMETRY`), 0D `ov_division_lookup` & `ov_highway_access_targets`. |
| `50` | `overture_build_morphology_store` | Phase-2 fresh-DuckDB Overture-only (0 GTFS) morphology: BOSA 3D buildings (QGIS WKB `GEOMETRY`), 1-M facade snapping (`ov_super_magnet_features` 28c), 7 nuisances & `ov_road_canopy_res9` (9/9 `morphology_manifest.json`, `derived/morphology/`). |
| `58` | `overture_build_habitable_origins` | Dataset-scoped Overture-only (0 GTFS) habitable origins (`ov_origins_res11`, 7 classes + H3 Res `10..6`) & Res 12->11 offset map (`ov_origin_res12_to_res11_map`, `derived/routing/`). |
| `60` | `overture_build_routing_targets` | Fresh-DuckDB Overture-only routing targets (consumes Stage 58 origins): 0D/1D/2D targets (WKB QGIS `< 5 MB` on 2D), 4 pure Overture NMS strata & pre-aggregated N3 Res 9 cell masses (8/8 `routing_manifest.json`, `derived/routing/`). |

### 1.4. Commercial Packaging DAG `exports` (`4` stages)

| `idx` | Primary Key (`id`) | Stage Responsibility |
| :---: | :--- | :--- |
| `10` | `exp_build_canonical_packs` | Commercial Res 12 packs (`INT32`/`INT64`, `OGC:CRS84`, 0 WKB `res12`, `[REG-EXP-01]`). |
| `20` | `exp_build_rollups_and_gis` | Territory H3 Res 9/Res 8 rollups, GeoParquet 1.1, GPKG & CSV.GZ (`[REG-EXP-02]`). |
| `30` | `exp_assemble_portal_kits_and_map` | Datarade flat `01..06` kits, 1:1 `.txt` companions, HTML portal, `50` DuckDB SQLs, playbooks, pricing matrices & SVGs (`[REG-EXP-03]`). |
| `40` | `exp_validate_sandbox_and_publish` | Offline 5-gate `geo-sandbox` certification (PyArrow/DuckDB/PySpark/SVG->PNG/S3 manifest) & release publishing (`[REG-EXP-04]`). |

### 1.5. Strict 28-CSV SSOT Governance (`config/csv/*_cfg.csv`)

All business rules, cross-border perimeters, OSM bundles, routing quotas, tiers, KPIs, road priorities, brand affluence weights, GTFS profiles, commercial catalog packs, and division hierarchies are externalized across **28 SSOT CSV tables** (`25` core + `3` commercial exports tables, `config/csv/*_cfg.csv`) verified by `tools/audit_workspace.py` (`[GLOBAL-ARC-30]`).

---

## 2. Quick Start & Canonical CLI Surface

```bash
# 1. Start background services (ETL & dual Valhalla routing instances)
docker compose up -d geo-etl valhalla valhalla-2

# 2. Activate stages & execute the analytical ISO, INFRA or EXPORTS DAG (partitioned capsules under data/runs/{iso,infra,overture,exports}/<RUN_ID>/)
make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels
make iso   # or: make etl (generic active-DAG entrypoint)
make infra
make exp-activate && make exports   # or: make exp-docs

# 3. Fast inner-loop QA (< 4.5s) and full 4/4 tollgate (WORKSPACE, FRACTAL, MYPY, PYTEST)
make check-fast files="core/logic_overture_build_division_store.py" k="REG_DL_01"
make tree && make budget && make check-q

# 4. Forensic telemetry, dry SQL plan benchmarking, AST impact, metrics, upstream discovery & layout migration
make capsule-inspect run=<run_id> [dag=iso|infra|overture|exports] [compare=<ref_run_id>]
make capsule-audit run=<run_id>
make sql-probe stage=backprop_tt_edges_res12 sample_blocks=5
make impact target=GLOBAL-ARC-30
make schema-probe stage=build_wide_feature_table_res12
make metrics-summary [backfill=1] && make metrics-forecast toi=brussels
make sources-discover toi=benelux_fr_de && make sources-fetch dry_run=1 && make overture-schema-check release=latest dataset=brussels
make runs-migrate dry_run=1

# 5. Read-only Git forensics (meta_prompt.yaml: git_forensics_routing)
git status -sb && git log --oneline -n 20 && git diff --stat

# 6. Autonomous AGY batch orchestration (INV -> RUN)
make batch-plan ids="003" runs="<ref_run_id>"
```

---

## 3. Technical Guides (`30` guides in `docs/guides/`)

* **Infrastructure & Multi-Country (`infra/`)**: [Bare-Metal & DooD](docs/guides/infra/bare_metal_and_dood.md), [Concurrency & Scale-Up](docs/guides/infra/concurrency_and_scale_up.md), [Valhalla & GTFS Baseline](docs/guides/infra/valhalla_and_gtfs_baseline.md), [Référentiel Valhalla 3.5 & GTFS](docs/guides/infra/referentiel_implementation_valhalla_3_5_et_gtfs.md), [DAG OVERTURE & Promotion Atomique](docs/guides/infra/dag_overture_et_promotion_atomique.md), [Activation Multi-Pays Transfrontalière](docs/guides/infra/activation_multi_pays_transfrontaliere.md).
* **Theory & Mathematical Model (`theory/`)**: [Glossaire & Acronymes](docs/guides/theory/glossaire_acronymes.md), [Hypercube 4 Axes × 6 Modalités](docs/guides/theory/hypercube_4_axes_6_modalites.md), [Bijections, Partitions & Parcimonie](docs/guides/theory/bijections_partitions_et_parcimonie.md).
* **28-CSV SSOT Reference (`ssot_csv/`)**: [Cartographie Globale des 28 CSV](docs/guides/ssot_csv/cartographie_globale_des_csv.md), [Routing Tuples](docs/guides/ssot_csv/csv_routing_tuples_cfg.md), [Wide Isochrone Tuples](docs/guides/ssot_csv/csv_wide_isochrone_tuples_cfg.md), [Pyramid Strata NMS](docs/guides/ssot_csv/csv_pyramid_strata_nms_cfg.md), [Wide DaaS KPIs](docs/guides/ssot_csv/csv_wide_daas_kpis_cfg.md), [Road Magnets & Nuisances](docs/guides/ssot_csv/csv_road_magnets_et_nuisances.md), [Brands Affluence & Référentiels](docs/guides/ssot_csv/csv_brands_affluence_et_referentiels.md).
* **ISO Spatial Pipeline (`pipeline_iso/`)**: [Grille H3 & 1NF](docs/guides/pipeline_iso/grille_h3_et_parquet_1nf.md), [Scoring Ring-3 & NMS](docs/guides/pipeline_iso/scoring_ring3_et_election_nms.md), [Cibles 0D/1D/2D & Variante B](docs/guides/pipeline_iso/cibles_0d_1d_2d_et_variante_b.md), [Mutualisation & Routage Valhalla](docs/guides/pipeline_iso/mutualisation_et_routage_valhalla.md), [Rétro-Propagation Res 12](docs/guides/pipeline_iso/retropropagation_res12_et_plafonds.md), [Matrice 75 Colonnes](docs/guides/pipeline_iso/matrice_centralite_75_colonnes.md), [Quatre Familles de Ratios](docs/guides/pipeline_iso/quatre_familles_de_ratios.md), [Tables Larges Isochrones](docs/guides/pipeline_iso/tables_larges_isochrones_sql.md).
* **QA Governance & Commercial Exports (`qa_and_exports/`)**: [Garde-Fous QA & Audits ASCII](docs/guides/qa_and_exports/gardefous_qa_et_audits_ascii.md), [Découplage CQRS & Scalabilité BE](docs/guides/qa_and_exports/decouplage_cqrs_et_scalabilite_be.md), [DAG EXPORTS & Catalogue Datarade](docs/guides/qa_and_exports/dag_exports_et_catalogue_datarade.md), [Geo-Sandbox Test Guide](docs/guides/qa_and_exports/geo_sandbox_test_guide.md).
* **DevEx & Batch Operations (`devex_batch/`)**: [AGY Batch Debugging & Recovery](docs/guides/devex_batch/agy_batch_debugging_and_recovery.md), [Pins, Cockpit & Reproductibilité E2E](docs/guides/devex_batch/pins_cockpit_et_reproductibilite_e2e.md).
