# docs/missions/275_fix_fail_fast_ini_ring_and_sources_defaults.md
# Mission 275 [WRITE_COMMIT] — Durcir Fail-Fast INI (perimeters_toi, output_base_dir, AST NotIn) et purger User-Agent 1.62
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261204_072445_lot150.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261204_072445_lot150.0/01__001_fix_hygiene_dette_technique_et_fractales/final_report.md`
- **Source** : Mission 001 (lot150.0) — Axe 1 (Config Fail-Fast, Gardes AST GLOBAL-ARC-25 & User-Agent TOOL-DEVEX-10)
- **SSOT Specs** : `GLOBAL-ARC-25`, `GLOBAL-ARC-15`, `GLOBAL-DEF-TOI`, `TOOL-DEVEX-10`
- **Requires ETL Replay** : `true`

## Objectifs
- Supprimer les replis silencieux sur perimeters_toi.* dans core/utils/config/toi_ring_resolver.py lorsque config est fourni (distinguer config is None pour validation syntaxique pure vs accès strict Fail-Fast config['perimeters_toi.*'] dans parse_toi_ring_slug et compute_ring_res6_tiles_and_bbox).
- Supprimer le triple repli silencieux vers Path('data/runs') dans core/utils/dag/dag_run_paths.py (get_dag_run_dir, iter_dag_run_dirs, resolve_run_dir) au profit de config['global.output_base_dir'] lorsque runs_base_dir is None (en conservant def=4/4).
- Étendre tests/global_arc/config/test_GLOBAL_ARC_25_no_permissive_get.py aux préfixes perimeters_toi./batch., à l'opérateur ast.NotIn et aux clés perimeters_toi.ring_*/global.output_base_dir ; aligner core/utils/config/ssot_footprint_resolver.py:273 (global.gtfs_sources_cfg_csv) et ajouter le tag [GLOBAL-ARC-15] au warning de core/mixins/base_processor/mixin_category_paths.py:29.
- Purger la chaîne obsolète 1.62 dans config/sources_catalog.yaml et les 3 mixins tools/mixins/discover_sources/ (User-Agent SSOT sans version figée, suppression des replis silencieux sur catalog['http'] et enregistrement dans FORBIDDEN_DEFAULT_SIGNATURES si pertinent).
- Capitaliser dans docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_25.yaml et compacter in-place docs/ssot/yaml/specs/tool/TOOL_DEVEX_10.yaml (<= 36/45L).

## Fichiers Cibles
- `core/utils/config/toi_ring_resolver.py`
- `core/utils/config/ssot_footprint_resolver.py`
- `core/utils/dag/dag_run_paths.py`
- `core/mixins/base_processor/mixin_category_paths.py`
- `config/sources_catalog.yaml`
- `tools/mixins/discover_sources/mixin_gtfs_discovery.py`
- `tools/mixins/discover_sources/mixin_osm_geofabrik_discovery.py`
- `tools/mixins/discover_sources/mixin_sources_fetch.py`
- `tools/mixins/audit_workspace/mixin_exception_sig_auditor.py`
- `tests/global_arc/config/test_GLOBAL_ARC_25_no_permissive_get.py`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_25.yaml`
- `docs/ssot/yaml/specs/tool/TOOL_DEVEX_10.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261204T010644_2026-10-21.0_brussels_brussels`
