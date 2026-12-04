# docs/missions/277_fix_preventive_fractal_relief_hot_band_84pct.md
# Mission 277 [WRITE_COMMIT] — Relief fractal préventif in-place sur les 10 fichiers critiques bande 84%+ (PROD/SQL/TOOL/YAML)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261204_072445_lot150.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261204_072445_lot150.0/01__001_fix_hygiene_dette_technique_et_fractales/final_report.md`
- **Source** : Mission 001 (lot150.0) — Axe 3b (Relief Fractal Préventif META-BUDGET-PREFLIGHT, 0 OVER, 0 NEAR)
- **SSOT Specs** : `GLOBAL-ARC-31`, `GLOBAL-ARC-32`, `REG-SUPER-01`, `REG-VAL-08`
- **Requires ETL Replay** : `true`

## Objectifs
- Compacter in-place sans altérer la logique métier les 2 modules PROD à 297/350L (exec_valhalla_isochrone_mask.py et mixin_facade_snapping_audit.py) pour redescendre <= 280/350L (<= 80%).
- Compacter in-place à iso-sémantique (Delta_Rows = +0, 0 renommage, 0 découpage) les 4 fichiers SQL en bande haute (01_morpho_and_road_canopy.sql, 02_divisions_and_hw_targets.sql, 02_nms_election_and_origin_attach.sql, 02_buildings_addresses_pois_links.sql) pour redescendre <= 96/120L (<= 80%).
- Compacter in-place les 4 modules TOOL à 212/250L (batch_scheduler.py, sql_probe.py, mixin_infra_cache_admin.py, mixin_overture_preflight_schema.py) pour redescendre <= 200/250L (<= 80%).
- Compacter in-place docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_32.yaml (38/45L -> <= 35/45L) tout en préservant l'exhaustivité normative.

## Fichiers Cibles
- `core/utils/execution/exec_valhalla_isochrone_mask.py`
- `core/mixins/snap_facade_entities_res12/mixin_facade_snapping_audit.py`
- `core/sql/build_daas_index_res12/01_morpho_and_road_canopy.sql`
- `core/sql/build_road_magnets_res12/02_divisions_and_hw_targets.sql`
- `core/sql/build_pyramid_poles_nms/02_nms_election_and_origin_attach.sql`
- `core/sql/snap_facade_entities_res12/02_buildings_addresses_pois_links.sql`
- `tools/batch_scheduler.py`
- `tools/sql_probe.py`
- `tools/mixins/build_transit_baseline/mixin_infra_cache_admin.py`
- `tools/mixins/discover_sources/mixin_overture_preflight_schema.py`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_32.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261204T010644_2026-10-21.0_brussels_brussels`
