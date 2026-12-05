# README.md

# GEO ETL & QGIS Unified Environment

High-concurrency geospatial ETL pipeline built on **DuckDB Spatial (C++)**, **PyArrow Zero-Copy IPC**, **Uber H3** multi-resolution indexing (`Res 7..12` & `Res 15`), and **Valhalla 3.5.1** multimodal routing. Uses **Conda-forge** to link GDAL with Apache Arrow for native **GeoParquet (`ZSTD`)** I/O and **QGIS Desktop** inspection. Governed by a strict SSOT under `docs/ssot/` (`meta_prompt.yaml`) with dynamic build naming `b<RANK>-lot<N>.<M>`.

---

## 1. N-DAG Architecture (`33` Stages: `19` `iso` + `7` `infra` + `7` `overture`)

The pipeline is governed by a declarative multi-DAG registry (`config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `[GLOBAL-ARC-52]`) decoupling display order (`idx`) from the immutable primary key (`id`):

### 1.1. Analytical DAG `iso` (`19` stages)

| `idx` | Primary Key (`id`) | `qa_role` | Stage Responsibility |
| :---: | :--- | :--- | :--- |
| `00` | `ingest_overture_transit` | `semantic_mapping` | Data-driven WGS84 ingestion (`overture_release = active` / `overture_v2`, FR/NL/DE/LU labels, divisions & GTFS baseline). |
| `10` | `build_entity_store` | `spatial_indexing` | Master C++ BBOX clip (`TOI + halo`), `metric_crs` (`EPSG:3035`) reprojection, simplification & `spawn` WKB H3 indexing (`[8, 9, 10]`). |
| `11` | `build_entity_clipped_store` | `spatial_clipping` | `spawn` C++ physical H3 cell geometry clipping (`ST_Intersection` + `ST_ExtractMultiParts_UDF`). |
| `12` | `filter_entity_store` | `semantic_filtering` | Bi-level semantic pruning, brand lexical rescue & H3 Res 15 anti-stacking deduplication. |
| `18` | `build_road_magnets_res12` | `road_magnets_res12` | 1:N road topology, 1:1 H3 Res 12 road magnets, 0D division lookup & highway access targets. |
| `19` | `snap_facade_entities_res12` | `snap_facade_entities_res12` | `spawn` Res 8 facade snapping of transit, land use, buildings, BOSA addresses & POIs onto Res 12 magnets. |
| `20` | `compute_local_nuisances_res12` | `compute_local_nuisances_res12` | H3 Res 8 halo metric distances to 10 nuisance/amenity families (`magnet_nuisances_res12`). |
| `21` | `build_daas_index_res12` | `build_daas_index_res12` | 63-column DaaS morphological, road-canopy & socio-economic index (`super_magnet_index`). |
| `30` | `prep_origins_res11` | `prep_origins_res11` | Pure Euclidean `Res 12 -> Origin Res 11` routing anchor compression (`origins_res11`). |
| `25` | `build_pyramid_poles_nms` | `build_pyramid_poles_nms` | Multi-scale Ring-3 ($k=3$) gravity scoring & NMS pole election across Res 11/10/9. |
| `31` | `prep_targets_0d_point` | `prep_targets_0d_point` | 0D point routing targets, sovereign lexical hygiene filter & NMS pole integration. |
| `32` | `prep_targets_1d_line` | `prep_targets_1d_line` | 1D highway on-ramp & arterial intersection routing targets. |
| `33` | `prep_targets_2d_single_street` | `prep_targets_2d_single_street` | Single-street 2D polygon targets driven by `s1_facade_tiers` (`routing_tuples_cfg.csv`). |
| `34` | `prep_targets_2d_multi_street` | `prep_targets_2d_multi_street` | Multi-street 2D polygon targets driven by `sn_perim_tiers` (`routing_tuples_cfg.csv`). |
| `35` | `route_valhalla_sparse_res11` | `route_valhalla_sparse_res11` | Res 7 coalesced sparse Res 11 Valhalla matrix routing with incremental cache & Res 9 isochrone pre-filter. |
| `36` | `probe_regional_macro_routes` | `probe_regional_macro_routes` | Res 9 auto-routable anchor election (`road_magnets_cfg.csv`), macro K-NN matrix & multimodal `/route` probes. |
| `37` | `backprop_tt_edges_res12` | `backprop_tt_edges_res12` | Vectorized `Res 11 / Res 9 -> Res 12` edge backpropagation, `ONEWAY` auto penalty & transit synthesis. |
| `38` | `compute_tt_matrix_res12` | `tt_matrix_res12` | Zero-HTTP 75-column DaaS centrality matrix & 4 ratio families (`wide_daas_kpis_cfg.csv`). |
| `52` | `build_wide_feature_table_res12` | `wide_feature_table_res12` | Dual wide Res 12 boolean/count isochrone tables (`wide_isochrone_tuples_cfg.csv`). |

### 1.2. Infrastructure DAG `infra` (`7` stages)

| `idx` | Primary Key (`id`) | Stage Responsibility |
| :---: | :--- | :--- |
| `00` | `infra_audit_drop` | Read-only pre-flight audit of monthly raw OSM/GTFS drops, active profiles, dry-run `infra_v3` fingerprints & H3 Res 6 Crescendo plan (`make infra-audit`). |
| `05` | `infra_prep_gtfs` | Universal GTFS calendar patching & multi-country operator pruning (`BE`/`LU`/`FR`/`NL`/`DE`: `STIB`, `SNCB`, `TEC`, `De Lijn`, `Mobiliteit_LU`, etc.). |
| `10` | `infra_build_transit_baseline` | Atomic `ZSTD` GeoParquet transit stop/route baselines & SHA-256 manifest. |
| `20` | `infra_build_valhalla_graph` | Deterministic Valhalla 3.5.1 multimodal tile graph build (`tiles_hash`), mono-PBF or multi-PBF `osmium merge` (`osm_sources_cfg.csv`). |
| `30` | `infra_swap_and_healthcheck` | Exclusive POSIX `LOCK_EX` atomic symlink swap, container recreate & multimodal healthcheck. |
| `40` | `infra_build_isochrones_res9` | Offline Res 9 Valhalla isochrone mask generation (`h3_res6` partitioned on `TOI + halo`) & atomic `infra_v3` manifest publication. |
| `50` | `infra_build_routing_pillars` | GTFS stop snapping (`targets_0d_transit_res11`), NMS fusion (`N1_transit` + `N3_core`) & shared H3 Res 6 routing pillars (`edges_res11_cache`, `macro_edges_res9_cache`, P3 + sentinels). |

### 1.3. Bronze Data Lake DAG `overture` (`7` stages)

| `idx` | Primary Key (`id`) | Stage Responsibility |
| :---: | :--- | :--- |
| `00` | `overture_fetch_raw` | Isolated `.staging/` download of Overture Maps Bronze Parquets (`15` schemas or `8` lean, auto `TOI + halo`), $O(1)$ PyArrow audit & atomic move under `overture_swap_lock`. |
| `10` | `overture_validate_contracts` | $O(1)$ physical audit (`8` active / `7` passive schemas), BBOX tolerance check & strict DuckDB SQL `LIMIT 0` dry-probe against Stage 00 contracts. |
| `20` | `overture_diff_and_audit` | Arrow schema diff, volume/BBOX deltas, active null-rate/Top-10 stats vs `active_release` baseline, `INFO`/`WARN`/`BREAKING` severity matrix & `overture_diff_report.json`. |
| `30` | `overture_build_division_store` | Dataset-scoped multi-country 5-level administrative contours (`L1..L5` via `division_levels_cfg.csv`, 5-code `language_zone`), flat H3 Res 9 bridge & `country_envelopes.parquet`. |
| `40` | `overture_profile_territory_rules` | Streaming (`<= 4GB` RAM) multi-country profiling of addresses/units, Top-K residuals, 3D + `building_part` calibration, POI brand chains & Places quality (`derived/profiles/`, `overture_v2`). |
| `50` | `overture_build_morphology_store` | Dataset-scoped Overture-only (0 GTFS) morphology: 1:N road topology, 1:1 Res 12 magnets & BOSA 3D buildings (QGIS WKB `GEOMETRY`), 0D divisions, highway targets, 1-M facade snapping & 7 nuisances (`derived/morphology/`, `overture_morphology_v1`). |
| `60` | `overture_build_routing_targets` | Dataset-scoped Overture-only (0 GTFS) habitable origins (7 classes + H3 Res `10..6`), 0D/1D/2D targets (WKB QGIS `< 5 MB` on 2D), 4 pure Overture NMS strata & pre-aggregated N3 Res 9 cell masses (`derived/routing/`, `overture_routing_v1`). |

### 1.4. Strict 26-CSV SSOT Governance (`config/csv/*_cfg.csv`)

All business rules, cross-border perimeters, OSM bundles, routing quotas, tiers, KPIs, road priorities, brand affluence weights, GTFS profiles, and division hierarchies are externalized across **26 SSOT CSV tables** (`config/csv/*_cfg.csv`) verified by `tools/audit_workspace.py` (`[GLOBAL-ARC-30]`).

---

## 2. Quick Start & Canonical CLI Surface

```bash
# 1. Start background services (ETL & dual Valhalla routing instances)
docker compose up -d geo-etl valhalla valhalla-2

# 2. Activate stages & execute the analytical ISO DAG or INFRA DAG (partitioned capsules under data/runs/{iso,infra,overture}/<RUN_ID>/)
make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels
make iso   # or: make etl (generic active-DAG entrypoint)
make infra

# 3. Fast inner-loop QA (< 4.5s) and full 4/4 tollgate (WORKSPACE, FRACTAL, MYPY, PYTEST)
make check-fast files="core/logic_overture_build_division_store.py" k="REG_DL_01"
make tree && make budget && make check-q

# 4. Forensic telemetry, dry SQL plan benchmarking, AST impact, metrics, upstream discovery & layout migration
make capsule-inspect run=<run_id> [dag=iso|infra|overture] [compare=<ref_run_id>]
make capsule-audit run=<run_id>
make sql-probe stage=probe_regional_macro_routes sample_blocks=5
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

## 3. Technical Guides (`27` guides in `docs/guides/`)

* **Infrastructure, Data Lake, Multi-Country & Glossary**: [01 — Bare-Metal & DooD](docs/guides/01_bare_metal_and_dood.md), [02 — Concurrency & Scale-Up](docs/guides/02_concurrency_and_scale_up.md), [03 — Valhalla & GTFS Baseline](docs/guides/03_valhalla_and_gtfs_baseline.md), [04 — Glossaire](docs/guides/04_glossaire_acronymes.md), [24 — Référentiel Valhalla 3.5 & GTFS](docs/guides/24_referentiel_implementation_valhalla_3_5_et_gtfs.md), [25 — DAG OVERTURE & Promotion Atomique](docs/guides/25_dag_overture_et_promotion_atomique.md), [26 — Activation Multi-Pays Transfrontalière](docs/guides/26_activation_multi_pays_transfrontaliere.md).
* **Mathematical Model & 26-CSV SSOT**: [05 — Hypercube 4 Axes × 6 Modalités](docs/guides/05_hypercube_4_axes_6_modalites.md), [06 — Bijections & Parcimonie](docs/guides/06_bijections_partitions_et_parcimonie.md), [07 — Cartographie des 26 CSV](docs/guides/07_cartographie_globale_des_csv.md), [08](docs/guides/08_csv_routing_tuples_cfg.md), [09](docs/guides/09_csv_wide_isochrone_tuples_cfg.md), [10](docs/guides/10_csv_pyramid_strata_nms_cfg.md), [11](docs/guides/11_csv_wide_daas_kpis_cfg.md), [12](docs/guides/12_csv_road_magnets_et_nuisances.md), [13](docs/guides/13_csv_brands_affluence_et_referentiels.md).
* **Spatial Pipeline, Routing & Governance**: [14 — Grille H3 & 1NF](docs/guides/14_grille_h3_et_parquet_1nf.md), [15 — Scoring Ring-3 & NMS](docs/guides/15_scoring_ring3_et_election_nms.md), [16 — Cibles 0D/1D/2D](docs/guides/16_cibles_0d_1d_2d_et_variante_b.md), [17 — Routage Valhalla](docs/guides/17_mutualisation_et_routage_valhalla.md), [18 — Rétro-Propagation Res 12](docs/guides/18_retropropagation_res12_et_plafonds.md), [19 — Matrice 75 Colonnes](docs/guides/19_matrice_centralite_75_colonnes.md), [20 — Quatre Familles de Ratios](docs/guides/20_quatre_familles_de_ratios.md), [21 — Tables Larges Isochrones](docs/guides/21_tables_larges_isochrones_sql.md), [22 — Garde-Fous QA](docs/guides/22_gardefous_qa_et_audits_ascii.md), [23 — Découplage CQRS](docs/guides/23_decouplage_cqrs_et_scalabilite_be.md), [AGY Batch Debugging & Recovery](docs/guides/AGY_BATCH_DEBUGGING_AND_RECOVERY.md).
