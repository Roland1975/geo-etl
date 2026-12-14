# docs/missions/011_plan_medium_regles_reg_valhalla_gtfs_et_wide.md
# Mission 011 [READ_ONLY_PLAN] — Audit des Règles Métier Valhalla, GTFS, Routage & Tables Larges (`REG-*` 2/3)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la fidélité algorithmique, statistique et multimodale des `13` spécifications métier GTFS, routage Valhalla et tables larges Res 12 (`docs/ssot/yaml/specs/reg/*.yaml` : `REG-GEN-DAT-01`, `REG-GEN-SRC-01`, `REG-GTFS-01`, `REG-VAL-05`, `REG-VAL-06`, `REG-VAL-07`, `REG-VAL-08`, `REG-VAL-09`, `REG-VAL-10`, `REG-VAL-11`, `REG-VAL-12`, `REG-WIDE-01`, `REG-WIDE-02`) face aux `7` dossiers SQL dédiés, aux processeurs `infra_v3`/`iso`, aux contrats Parquet et à `tests/reg/{valhalla,wide_tables}/`.
- **Périmètre `infra_v3`, `h3_res6_v3` & `7` Dossiers SQL** : `infra_prepared_v1` & élection de date P90, préfixage GTFS (`13` opérateurs `config/csv/gtfs_sources_cfg.csv`), DAG `infra_v3` (`40/45/50/55`), pyramide `h3_res6_v3` `5` tables (`shared_isochrones`, `transit_isochrones`, `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`) et sentinelles ZSTD 0-ligne, rétropropagation Res 12 (`37/38`), Stage 52 `radial_offset` (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`, `core/utils/execution/exec_wide12_radial_borders.py`), monotonie et Option C `make capsule-audit` sur les `7` dossiers SQL : `infra_build_routing_pillars`, `infra_build_transit_probes`, `enrich_gtfs_layer_res12`, `prep_targets_0d_point`, `backprop_tt_edges_res12`, `compute_tt_matrix_res12`, `build_wide_feature_table_res12`.
- **Frontières explicites** : Distinct de `010_plan_medium_regles_reg_overture_et_entites.md` (`overture_v3`/entités), de `012_plan_medium_regles_reg_exports_commerciaux.md` (`REG-EXP-01..04`) et de `002_plan_medium_performance_run_et_telemetrie.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make capsule-inspect && make capsule-audit && make sql-probe stage=all`.
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : Confronter les `13` specs `reg/` listées et les `7` dossiers SQL aux résultats de la sonde CLI et n'ouvrir un fichier source/SQL/contrat que sur dérive détectée ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `[GLOBAL-ARC-28]` et des plafonds fractals `0 NEAR` (`config/ini/global_dags.ini`).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister la matrice d'écarts des `13` specs dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Socle `infra_prepared_v1`, Calendrier P90, GTFS & Dépendances (`[REG-GEN-DAT-01]`, `[REG-GEN-SRC-01]`, `[REG-GTFS-01]`)** :
   - Auditer l'élection de date P90, le préfixage GTFS multi-opérateurs (`13` opérateurs `config/csv/gtfs_sources_cfg.csv`), la résolution de dépendances amont et l'enrichissement Stage 15 (`enrich_gtfs_layer_res12`).
2. **Routage `infra_v3`, Pyramide `h3_res6_v3` & Rétropropagation Res 12 (`[REG-VAL-05]`..`[REG-VAL-12]`)** :
   - Auditer `infra_v3` (`40/45/50/55`), la pyramide `h3_res6_v3` `5` tables (`shared_isochrones`, `transit_isochrones`, `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`), les sentinelles ZSTD 0-ligne, la sélection K-NN sans shadowing, le clamping de ratios et la rétropropagation Stage 37/38 (`backprop_tt_edges_res12`, `compute_tt_matrix_res12`).
3. **Tables Larges Stage 52, `radial_offset`, Option C & SQL (`[REG-WIDE-01]`, `[REG-WIDE-02]`)** :
   - Vérifier en Stage 52 l'offset radial frontière streamé ZSTD (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`, `core/utils/execution/exec_wide12_radial_borders.py`), la monotonie `np.maximum`, l'exclusion des entités non-snappées, Option C `make capsule-audit`, les plans `EXPLAIN` des `7` dossiers SQL (`make sql-probe stage=all`) et les cas limites dans `tests/reg/{valhalla,wide_tables}/`.

## Validation
- `git status --short && make budget && make capsule-inspect && make capsule-audit && make sql-probe stage=all`
- Vérifier la présence de la matrice d'écarts des `13` specs `reg/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make capsule-audit`, `make sql-probe`, `make schema-probe`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
