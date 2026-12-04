# docs/missions/276_fix_nested_def_guard_and_overture_div_factorization.md
# Mission 276 [WRITE_COMMIT] — Éliminer def imbriqué AST (StemAstAuditorMixin) et factoriser resolve_overture_derived_divisions_dir
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261204_072445_lot150.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261204_072445_lot150.0/01__001_fix_hygiene_dette_technique_et_fractales/final_report.md`
- **Source** : Mission 001 (lot150.0) — Axe 2 & Axe 3a (Zéro def imbriqué & Factorisation In-Place GLOBAL-ARC-31)
- **SSOT Specs** : `GLOBAL-ARC-31`, `GLOBAL-ARC-46`, `REG-DL-03`
- **Requires ETL Replay** : `true`

## Objectifs
- Extraire _beat() au niveau top-level (_heartbeat_loop) dans core/utils/execution/exec_perf_logger.py en conservant strictement def=4/4 et 0 def imbriqué.
- Durcir tools/mixins/audit_workspace/mixin_stem_ast_auditor.py pour rejeter en Fail-Fast tout def/async def imbriqué dans les mixins (core/mixins/, executors/mixins/, tools/mixins/) et micro-modules core/utils/<pkg>/*.py, avec test négatif dédié dans tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_mixin_mro_integrity.py.
- Ajouter resolve_overture_derived_divisions_dir(config, root_dir) in-place dans core/utils/dag/dag_stage_paths.py (def=3/4 -> 4/4), le ré-exporter via core/utils/dag/__init__.py et core/utils/utils_dag_routing.py (0 def), et factoriser les 5 blocs dupliqués dans exec_build_entity_store.py, exec_build_road_magnets_res12.py, exec_build_wide_feature_table_res12.py, tools/capsule_audit.py et tools/capsule_widget.py.
- Capitaliser dans docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_31.yaml (compaction in-place <= 36/45L) et meta_prompt.yaml (known_pitfalls.MIXIN_AST_ORTHOGONALITY_AND_NESTED_DEF).

## Fichiers Cibles
- `core/utils/execution/exec_perf_logger.py`
- `tools/mixins/audit_workspace/mixin_stem_ast_auditor.py`
- `core/utils/dag/dag_stage_paths.py`
- `core/utils/dag/__init__.py`
- `core/utils/utils_dag_routing.py`
- `executors/exec_build_entity_store.py`
- `executors/exec_build_road_magnets_res12.py`
- `executors/exec_build_wide_feature_table_res12.py`
- `tools/capsule_audit.py`
- `tools/capsule_widget.py`
- `tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_mixin_mro_integrity.py`
- `meta_prompt.yaml`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_31.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261204T010644_2026-10-21.0_brussels_brussels`
