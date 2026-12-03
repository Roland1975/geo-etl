# docs/missions/271_validate_cold_warm_cache_brussels_and_ssot_telemetry.md
# Mission 271 [WRITE_COMMIT] — Axe 4 — Validation Empirique Cold/Warm-Cache Post-35555702 (brussels, S40 + S35/S36) & Capitalisation SSOT
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Contexte & Filiation
- **Parent Batch** : `ISO_20261203_192414_lot148.0` (depth `1`)
- **Parent Report** : `data/batches/ISO_20261203_192414_lot148.0/01__267_optimize_valhalla_arenas_chunk_bound_and_infra_pipeline/final_report.md`
- **Source** : Mission 267 (lot148.0) Section 3 Axe 4 & Section 4
- **SSOT Specs** : `GLOBAL-ARC-46`, `TOOL-DEVEX-06`, `REG-VAL-10`, `REG-VAL-11`, `REG-VAL-12`
- **Requires ETL Replay** : `true`

## Objectifs
- Vérifier MALLOC_ARENA_MAX=4, VALHALLA_CONCURRENCY=12 et VALHALLA_THOR_CLEAR_MEM=true sur valhalla et valhalla-2 (exécuter make valhalla-restart sinon).
- Sauvegarder hors cache dans tmp/valhalla_cache_brussels_bak/ les 28 partitions H3 Res 6 de brussels (valhalla_isochrones_res9, edges_res11_cache, macro_edges_res9_cache, transit_probes_res9_cache) et les manifests JSON ; ne JAMAIS purger globalement le cache Benelux (préserver les 3,035 autres tuiles).
- Run 1 (INFRA S40 Cold-Cache Pipeliné brussels, 28 tuiles) : make infra-activate stages="40" toi=brussels avec force_rebuild_isochrones = True dans l'override temporaire, exécuter make infra, inspecter via make capsule-inspect run=<infra_run> dag=infra full=1 et telemetry_heartbeats.parquet (Dur_s, V1/V2 CPU AVG/P90/MAX, V1/V2 Anon, 3C_RAM_MB, V_Imb, Corr, ratio transit/pedestrian).
- Run 2 (ISO Cold-Cache Complet brussels, S35 + S36) : purger uniquement les 28 tuiles brussels dans edges_res11_cache, macro_edges_res9_cache et transit_probes_res9_cache via make infra-cache-purge, lancer make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl, mesurer la télémétrie 29c complète (0 timeout dans telemetry_events.parquet) et vérifier Delta_Rows = +0 vs ISO_20261203T184421_2026-10-21.0_brussels_brussels.
- Run 3 (ISO Warm-Cache Post-Cold-Cache brussels) : relancer make etl immédiatement, vérifier 100 % cache hits (0 req HTTP), la redescente de V1_Anon/V2_Anon grâce à thor.clear_reserved_memory=true + MALLOC_ARENA_MAX=4, et Delta_Rows = +0 ; vérifier make infra-check et make infra-cache-status toi=brussels (28/28 covered), supprimer tmp/valhalla_cache_brussels_bak/, et consigner le tableau comparatif avant/après complet dans final_report.md.
- Capitaliser dans meta_prompt.yaml (compacter 1-2 lignes pour rester strictement <= 220L), docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_46.yaml (<= 45L) et docs/ssot/yaml/specs/tool/TOOL_DEVEX_06.yaml (<= 45L).

## Fichiers Cibles
- `meta_prompt.yaml`
- `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_46.yaml`
- `docs/ssot/yaml/specs/tool/TOOL_DEVEX_06.yaml`

## Validation
- `python tools/sync_headers.py && make tree && make budget && make check-q && make iso-activate stages="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl && make capsule-inspect run=<new_run_id> compare=ISO_20261203T184421_2026-10-21.0_brussels_brussels`
