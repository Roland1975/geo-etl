# docs/missions/270_pipeline_stage40_infra_isochrones_3stage_tiles.md
# Mission 270 [WRITE_COMMIT] — Axe 3 — Pipelining Inter-Tuiles 3-Étages Stage 40 INFRA (valhalla_isochrone_tile_pipeline = 4)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261203_192414_lot148.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261203_192414_lot148.0/01__267_optimize_valhalla_arenas_chunk_bound_and_infra_pipeline/final_report.md`
- **Source** : Mission 267 (lot148.0) Section 3 Axe 3 & Audit lot146.0 (OM 264)
- **SSOT Specs** : `REG-VAL-12`, `GLOBAL-ARC-27`, `GLOBAL-ARC-30`, `GLOBAL-ARC-48`, `GLOBAL-ARC-50`
- **Requires ETL Replay** : `true`

## Objectifs
- Ajouter valhalla_isochrone_tile_pipeline = 4 dans config/ini/global_routing_cube.ini (commentaire ; [REG-VAL-12] sur ligne précédente) et synchroniser docs/ssot/yaml/pipeline/{pre_flight,infra_build_isochrones_res9}.yaml.
- Implémenter la 4e méthode IsoFetcherMixin.run_pipelined_isochrone_tiles(...) dans tools/mixins/build_valhalla_isochrones/mixin_iso_fetcher.py (def=4/4 strict, 0 def imbriqué [GLOBAL-ARC-31], rester <= 212L) : fenêtre bornée de tile_pipeline tuiles concurrentes soumettant cls.fetch_isochrone_wkb_chunk(..., http_pool=http_pool) sur le pool HTTP unique partagé, soumission immédiate du polyfill spawn (borne max_inflight = max(2, polyfill_workers * 2)), réduction DuckDB sérialisée sur ThreadPoolExecutor(max_workers=1) dédié (zéro collision temp_dir context_id='build_valhalla_isochrones'), et Fail-Fast [REG-VAL-12] [GLOBAL-ARC-27] annulant immédiatement tous les pools + close_all sessions.
- Déléguer la boucle 122-180 de tools/build_valhalla_isochrones.py à self.run_pipelined_isochrone_tiles(...) pour réduire le fichier à ~185/250L (0 NEAR).
- Capitaliser dans docs/ssot/yaml/specs/reg/REG_VAL_12.yaml (<= 45L) et enrichir test_REG_VAL_12_h3_res6_incremental_isochrones.py et test_REG_VAL_12_valhalla_isochrones_offline_res9.py (<= 212L chacun) pour valider valhalla_isochrone_tile_pipeline, le pool HTTP unique partagé, la sérialisation du reducer DuckDB, le Fail-Fast multi-tuiles et l'identité Z-Order.

## Fichiers Cibles
- `config/ini/global_routing_cube.ini`
- `tools/mixins/build_valhalla_isochrones/mixin_iso_fetcher.py`
- `tools/build_valhalla_isochrones.py`
- `tests/reg/valhalla/test_REG_VAL_12_h3_res6_incremental_isochrones.py`
- `tests/reg/valhalla/test_REG_VAL_12_valhalla_isochrones_offline_res9.py`
- `docs/ssot/yaml/specs/reg/REG_VAL_12.yaml`
- `docs/ssot/yaml/pipeline/pre_flight.yaml`
- `docs/ssot/yaml/pipeline/infra_build_isochrones_res9.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T184421_2026-10-21.0_brussels_brussels`
