# docs/missions/269_bound_valhalla_eff_src_step_and_raise_timeout_45s.md
# Mission 269 [WRITE_COMMIT] — Axe 2 — Bornage Anti-Timeout eff_src_step (<= 80) & valhalla_timeout_sec = 45 sur Stages 35 & 36
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261203_192414_lot148.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261203_192414_lot148.0/01__267_optimize_valhalla_arenas_chunk_bound_and_infra_pipeline/final_report.md`
- **Source** : Mission 267 (lot148.0) Section 3 Axe 2 & Audit lot146.0 (OM 264)
- **SSOT Specs** : `REG-VAL-05`, `REG-VAL-09`, `GLOBAL-ARC-25`, `GLOBAL-ARC-30`
- **Requires ETL Replay** : `true`

## Objectifs
- Ajouter max_eff_src_step: Optional[int] = None dans call_valhalla_matrix_batch() (core/utils/execution/exec_batch_runner.py, def=4/4, 0 nouveau def) avec validation Fail-Fast [REG-VAL-09] [GLOBAL-ARC-25] si < 1, plancher >= src_step, défaut max(src_step, src_step * 2) si None, et bornage eff_src_step = min(eff_cap, ...).
- Ajouter max_eff_src_step: Optional[int] = None dans coalesce_valhalla_r7_tasks() (core/utils/execution/exec_valhalla_cache_sql.py, rester <= 295L pour 0 NEAR) et borner (len(cur_srcs) + len(s_list)) <= eff_cap.
- Configurer valhalla_timeout_sec = 45 et valhalla_max_eff_src_step = 80 (commentaire ; [REG-VAL-09] sur ligne précédente, 0 commentaire en ligne [GLOBAL-ARC-25]) dans config/ini/iso_route_valhalla_sparse_res11.ini et config/ini/iso_probe_regional_macro_routes.ini.
- Propager max_eff_src en accès strict c[...] dans core/logic_route_valhalla_sparse_res11.py (<= 295L), core/logic_probe_regional_macro_routes.py (<= 296L) et core/mixins/probe_regional_macro_routes/mixin_macro_routes_audit.py:50 (chemin use_cache=False).
- Synchroniser docs/ssot/yaml/pipeline/{route_valhalla_sparse_res11,probe_regional_macro_routes}.yaml et docs/ssot/yaml/specs/reg/{REG_VAL_05,REG_VAL_09}.yaml (<= 45L), et enrichir tests/reg/valhalla/test_REG_VAL_09_modal_bounds_and_coalescing.py (compacter pour rester <= 212L, 0 NEAR) pour tester timeout=45, max_eff_src_step=80, découpage 250x8 en 4 requêtes <= 80 sources et plafonnement dans coalesce_valhalla_r7_tasks().

## Fichiers Cibles
- `core/utils/execution/exec_batch_runner.py`
- `core/utils/execution/exec_valhalla_cache_sql.py`
- `config/ini/iso_route_valhalla_sparse_res11.ini`
- `config/ini/iso_probe_regional_macro_routes.ini`
- `core/logic_route_valhalla_sparse_res11.py`
- `core/logic_probe_regional_macro_routes.py`
- `core/mixins/probe_regional_macro_routes/mixin_macro_routes_audit.py`
- `tests/reg/valhalla/test_REG_VAL_09_modal_bounds_and_coalescing.py`
- `docs/ssot/yaml/specs/reg/REG_VAL_05.yaml`
- `docs/ssot/yaml/specs/reg/REG_VAL_09.yaml`
- `docs/ssot/yaml/pipeline/route_valhalla_sparse_res11.yaml`
- `docs/ssot/yaml/pipeline/probe_regional_macro_routes.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T184421_2026-10-21.0_brussels_brussels`
