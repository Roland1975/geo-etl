# docs/missions/268_tune_valhalla_malloc_arena_max_and_dood_no_deps.md
# Mission 268 [WRITE_COMMIT] — Axe 1 — Tuning Allocateur Glibc Dual-Valhalla (MALLOC_ARENA_MAX=4) & Sécurisation DooD (--no-deps)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261203_192414_lot148.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261203_192414_lot148.0/01__267_optimize_valhalla_arenas_chunk_bound_and_infra_pipeline/final_report.md`
- **Source** : Mission 267 (lot148.0) Section 3 Axe 1 & Audit lot146.0 (OM 264)
- **SSOT Specs** : `REG-VAL-10`, `GLOBAL-ARC-42`, `GLOBAL-ARC-52`
- **Requires ETL Replay** : `true`

## Objectifs
- Remplacer MALLOC_ARENA_MAX=2 par MALLOC_ARENA_MAX=${VALHALLA_MALLOC_ARENA_MAX:-4} sur valhalla et valhalla-2 dans docker-compose.yml (lignes 87 et 113).
- Ajouter '--no-deps' dans InfraAtomicSwapMixin.run_docker_compose_recreate() (core/mixins/infra_swap_and_healthcheck/mixin_infra_atomic_swap.py:44) pour garantir que make valhalla-restart ne recrée jamais geo-etl (DooD).
- Mettre à jour test_GLOBAL_ARC_42_asymmetric_worker_ram.py (assertion MALLOC_ARENA_MAX contenant 4) et test_REG_VAL_10_valhalla_gtfs_invariants.py (token MALLOC_ARENA_MAX=4 dans REG_VAL_10.yaml et '--no-deps' dans mixin_infra_atomic_swap.py).
- Capitaliser dans docs/ssot/yaml/specs/reg/REG_VAL_10.yaml et docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_42.yaml (<= 45L).
- Exécuter make valhalla-restart après QA 4/4 OK, vérifier docker exec valhalla printenv MALLOC_ARENA_MAX == 4 et docker exec valhalla-2 printenv MALLOC_ARENA_MAX == 4 ainsi que make infra-check, puis rejouer le run ISO brussels et vérifier Delta_Rows = +0.

## Fichiers Cibles
- `docker-compose.yml`
- `core/mixins/infra_swap_and_healthcheck/mixin_infra_atomic_swap.py`
- `tests/global_arc/scale_up/test_GLOBAL_ARC_42_asymmetric_worker_ram.py`
- `tests/reg/valhalla/test_REG_VAL_10_valhalla_gtfs_invariants.py`
- `docs/ssot/yaml/specs/reg/REG_VAL_10.yaml`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_42.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make valhalla-restart && docker exec valhalla printenv MALLOC_ARENA_MAX && docker exec valhalla-2 printenv MALLOC_ARENA_MAX && make infra-check && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T184421_2026-10-21.0_brussels_brussels`
