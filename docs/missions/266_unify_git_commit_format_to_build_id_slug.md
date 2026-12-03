# docs/missions/266_unify_git_commit_format_to_build_id_slug.md
# Mission 266 [WRITE_COMMIT] — Standardiser le format de commit Git et le parseur build_id sur b<RANK>-lot<N>.<M>: <slug>
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261203_190659_lot147.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261203_190659_lot147.0/01__265_align_git_commit_format_to_build_id_slug/final_report.md`
- **Source** : Mission 265 (READ_ONLY_PLAN) — Audit forensique Sections 2 & 3 (lot147.0)
- **SSOT Specs** : `TOOL-DEVEX-07`, `TOOL-DEVEX-04`, `GLOBAL-ARC-31`, `GLOBAL-ARC-4`
- **Requires ETL Replay** : `true`

## Objectifs
- Mettre à jour docs/prompts/run.txt (L14) pour prescrire git add -A && git commit -m "{BUILD_ID}: {OM_SLUG}" (< 5 500 B).
- Simplifier BatchGitCommitMixin.format_lot_commit_message() et commit_parent_plan_missions() dans tools/mixins/batch_scheduler/mixin_batch_git_commit.py (suppression _TYPE_PREFIX_RULES/_SCOPE_TOKEN_RULES, émission stricte f"{build_id}: {clean_slug}", signature commit_type/scope conservée).
- Étendre _GIT_BUILD_ID_RE dans core/utils/logging/cli_doc_consolidator.py (L13) à r"^(?:\[)?(b\d+-lot\d+\.\d+)(?:\])?(?::|\s|$)" pour parser b<RANK>-lot<N>.<M>: <slug> avec rétrocompatibilité [b<RANK>-lot<N>.<M>].
- Aligner les 4 tests unitaires en respectant strictement <= 212L (iso-lignes sur test_TOOL_DEVEX_04_batch_scheduler.py et test_TOOL_DEVEX_07_auto_spawn_read_only.py, +1L max sur test_TOOL_DEVEX_07_read_only_plan_header_and_prompts.py immunisé contre GEO_ETL_BUILD_ID, et extension test_GLOBAL_ARC_04_standalone_docs.py).
- Capitaliser le format unifié dans docs/ssot/yaml/specs/tool/TOOL_DEVEX_04.yaml, TOOL_DEVEX_07.yaml, docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_31.yaml (<= 38L) et GLOBAL_ARC_04.yaml.

## Fichiers Cibles
- `core/utils/logging/cli_doc_consolidator.py`
- `tools/mixins/batch_scheduler/mixin_batch_git_commit.py`
- `tests/global_arc/time_capsule/test_GLOBAL_ARC_04_standalone_docs.py`
- `tests/tool/batch_scheduler/test_TOOL_DEVEX_04_batch_scheduler.py`
- `tests/tool/batch_scheduler/test_TOOL_DEVEX_07_auto_spawn_read_only.py`
- `tests/tool/batch_scheduler/test_TOOL_DEVEX_07_read_only_plan_header_and_prompts.py`
- `docs/prompts/run.txt`
- `docs/ssot/yaml/specs/tool/TOOL_DEVEX_04.yaml`
- `docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_31.yaml`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_04.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T184421_2026-10-21.0_brussels_brussels`
