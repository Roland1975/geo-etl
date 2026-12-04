# docs/missions/274_benchmark_cold_warm_brussels_ring2_and_ssot_capitalization.md
# Mission 274 [WRITE_COMMIT] — Campagne empirique cold/warm-cache brussels & brussels_ring2_res6 et capitalisation SSOT
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261204_000915_lot149.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261204_000915_lot149.0/01__272_calibrate_very_aggressive_profile_and_valhalla_cache/final_report.md`
- **Source** : Mission 272 (ISO_20261204_000915_lot149.0) — Axe D & Section 3
- **SSOT Specs** : `GLOBAL-ARC-42`, `REG-VAL-10`, `REG-VAL-12`, `TOOL-DEVEX-06`, `TOOL-DEVEX-07`
- **Requires ETL Replay** : `true`

## Objectifs
- Executer le protocole securise backup selectif -> purge ciblee brussels -> Run 1 INFRA S40 cold-cache (28 tuiles, tile_pipeline=6, cache 2 GiB) -> Run 2 ISO cold-cache brussels -> Run 3 ISO warm-cache brussels (Delta_Rows = +0 vs ISO_20261203T204925_2026-10-21.0_brussels_brussels).
- Executer Run 4 ISO warm-cache brussels_ring2_res6 (82 tuiles, dataset=benelux_border_corridor, 1 vague sous h3_res6_wave_size=128) et verifier make infra-check && make infra-cache-status toi=brussels && make infra-cache-status toi=brussels_ring2_res6 avant suppression du backup temporaire.
- Produire dans final_report.md le tableau comparatif complet Avant (lot148.4) vs Apres (S40, S35/S36 cold/warm, brussels_ring2_res6, 3C_RAM_MB, V1_Anon/V2_Anon, V1+V2 CPU).
- Capitaliser les nouveaux parametres et metriques empiriques dans meta_prompt.yaml, GLOBAL_ARC_42.yaml, REG_VAL_10.yaml, REG_VAL_12.yaml (<= 45L) et les 4 YAML pipeline (pre_flight, route_valhalla_sparse_res11, infra_build_isochrones_res9, backprop_tt_edges_res12).

## Fichiers Cibles
- `meta_prompt.yaml`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_42.yaml`
- `docs/ssot/yaml/specs/reg/REG_VAL_10.yaml`
- `docs/ssot/yaml/specs/reg/REG_VAL_12.yaml`
- `docs/ssot/yaml/pipeline/pre_flight.yaml`
- `docs/ssot/yaml/pipeline/route_valhalla_sparse_res11.yaml`
- `docs/ssot/yaml/pipeline/infra_build_isochrones_res9.yaml`
- `docs/ssot/yaml/pipeline/backprop_tt_edges_res12.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T204925_2026-10-21.0_brussels_brussels`
