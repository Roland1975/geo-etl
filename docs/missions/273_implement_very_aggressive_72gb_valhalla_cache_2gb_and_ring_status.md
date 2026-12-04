# docs/missions/273_implement_very_aggressive_72gb_valhalla_cache_2gb_and_ring_status.md
# Mission 273 [WRITE_COMMIT] — Recalibrage very_aggressive (72GB/3GB/MB worker), cache Valhalla 2 GiB, wave 128, pipeline 6 & fix infra-cache-status ring
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261204_000915_lot149.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261204_000915_lot149.0/01__272_calibrate_very_aggressive_profile_and_valhalla_cache/final_report.md`
- **Source** : Mission 272 (ISO_20261204_000915_lot149.0) — Axes A, B, C & D
- **SSOT Specs** : `GLOBAL-ARC-42`, `GLOBAL-ARC-43`, `REG-VAL-10`, `REG-VAL-11`, `REG-VAL-12`
- **Requires ETL Replay** : `true`

## Objectifs
- Mettre a jour config/ini/global_dags.ini (very_aggressive: max_memory_global='72GB', max_memory_per_thread='3GB', io_max_workers=128 et spatial_batch_size_io=500 inchanges).
- Corriger la troncature entiere worker dans core/engine.py:132 en formatage MB exact (f'{max(256, int(eff_gb * 1024))}MB', soit 2457MB pour 72GB/30) a iso-lignes.
- Relever VALHALLA_MAX_CACHE_SIZE a 2147483648 (2 GiB) dans docker-compose.yml (valhalla & valhalla-2) sans modifier infra_build_valhalla_graph.ini:17 (536870912, tiles_hash preserve).
- Relever h3_res6_wave_size de 64 a 128 dans config/ini/iso_route_valhalla_sparse_res11.ini:62 et valhalla_isochrone_tile_pipeline de 4 a 6 dans config/ini/global_routing_cube.ini:81.
- Corriger tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py:35-38 a iso-lignes (<= 212/250L, 0 NEAR) via resolve_toi_ring_spec() pour supporter make infra-cache-status sur les TOI *_ring{k}_res6.
- Aligner les verrous unitaires (test_GLOBAL_ARC_43_parquet_writer_throttling.py, test_GLOBAL_ARC_42_asymmetric_worker_ram.py, test_REG_VAL_12_valhalla_isochrones_offline_res9.py, test_REG_VAL_11_h3_res6_cache_status_and_purge.py), redemarrer Dual-Valhalla (make valhalla-restart && make infra-check) et valider la parite ISO brussels (Delta_Rows = +0).

## Fichiers Cibles
- `config/ini/global_dags.ini`
- `config/ini/iso_route_valhalla_sparse_res11.ini`
- `config/ini/global_routing_cube.ini`
- `docker-compose.yml`
- `core/engine.py`
- `tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py`
- `tests/global_arc/scale_up/test_GLOBAL_ARC_43_parquet_writer_throttling.py`
- `tests/global_arc/scale_up/test_GLOBAL_ARC_42_asymmetric_worker_ram.py`
- `tests/reg/valhalla/test_REG_VAL_12_valhalla_isochrones_offline_res9.py`
- `tests/reg/valhalla/test_REG_VAL_11_h3_res6_cache_status_and_purge.py`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make valhalla-restart && make infra-check && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T204925_2026-10-21.0_brussels_brussels`
