# docs/missions/009_plan_medium_regles_global_arc_ssot_et_gouvernance.md
# Mission 009 [READ_ONLY_PLAN] — Audit des Règles Architecturales SSOT, Configuration & Gouvernance (`GLOBAL-ARC` 2/2)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer exhaustivement les `13` spécifications de gouvernance, configuration, SSOT et observabilité (`docs/ssot/yaml/specs/global_arc/*.yaml` : `GLOBAL-ARC-4`, `24`, `25`, `27`, `28`, `30`, `31`, `32`, `35`, `46`, `GLOBAL-CFG-1`, `GLOBAL-CFG-2`, `GLOBAL-DEF-TOI`) face aux auditeurs AST (`tools/mixins/audit_workspace/*.py`), aux `28` CSV SSOT, aux guides `docs/guides/` et à `tests/global_arc/{config,dag_dispatcher,ssot_sync,time_capsule,utils_and_guardrails}/`.
- **Socle Gouvernance vérifié** : Time Capsules (`[GLOBAL-ARC-4]`), `mypy` strict (`[GLOBAL-ARC-24]`), `StrictConfig` & `0` commentaire inline INI (`[GLOBAL-ARC-25]`), Fail-Fast exceptions taguées (`[GLOBAL-ARC-27]`), Anti-Blind Mocks (`[GLOBAL-ARC-28]`), bijection `7` couches SSOT / `28` CSV / nommage structuré des `25` OM génériques (`001..025`) et layout `docs/guides/` (`[GLOBAL-ARC-30]`), fractales `0 OVER` (`TEST<=300L`, `NEAR >= 85%` informatif), `10` allowlists AST `frozenset()`, `_MAX_TOOLS_IN_CORE_SCC == 0`, partition exhaustive `tools/*.py` et `config/audit_rules.yaml` (`[GLOBAL-ARC-31]`), `infra_prepared_v1` (`[GLOBAL-ARC-32]`), CLI `stages=` (`[GLOBAL-ARC-35]`), télémétrie cgroup (`[GLOBAL-ARC-46]`), chargement dynamique & périmètres TOI (`GLOBAL-CFG-1`, `GLOBAL-CFG-2`, `GLOBAL-DEF-TOI`).
- **Frontières explicites** : Distinct de `008_plan_medium_regles_global_arc_socle_et_dags.md` (`26` specs socle/DAGs), de `003_plan_medium_alignement_ssot_ast_et_cfg.md` (alignement factuel code/CSV/AST) et de `004_plan_high_ssot_angles_morts_et_regles.md` (conception de nouveaux garde-fous).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make check-footprint && make audit-dead-refs exclude_tests_only=1 && make om-lint`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Croiser les `13` specs listées dans `docs/ssot/yaml/specs/global_arc/*.yaml`, `tmp/repo_tree.txt` et `tests/global_arc/**`, et n'ouvrir un fichier source que sur écart `perimeters`/`test_binding` ou alerte CLI ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `TAG_DRIVEN_TRACEABILITY`, `[GLOBAL-ARC-28]` et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif, `config/ini/global_dags.ini`).
- **Livrable** : la matrice de conformité des `13` specs dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche un auditeur ou mixin à marge `< 10 L`.

## Pistes d'Exploration
1. **Configuration Fail-Fast, `mypy` Strict, Exceptions Taguées & Périmètres TOI (`[GLOBAL-ARC-24]`, `[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`, `[GLOBAL-ARC-35]`, `[GLOBAL-CFG-1]`, `[GLOBAL-CFG-2]`, `[GLOBAL-DEF-TOI]`)** :
   - Auditer `StrictConfig` (`config/settings.py`), `0` commentaire inline INI, `FORBIDDEN_DEFAULT_SIGNATURES` & `collect_ini_hygiene_issues()` (`_HARDCODED_RUN_ID_RE`, `0` Run ID horodaté figé dans `config/ini/*.ini` sous contrainte `HANDS_OFF_INI`, `tools/mixins/audit_workspace/mixin_exception_sig_auditor.py`), `mypy.ini`, la CLI `stages=` et la résolution dynamique des périmètres (`config/csv/perimeters_toi_cfg.csv`, `core/utils/config/ssot_footprint_resolver.py`, `core/utils/config/toi_ring_resolver.py`).
2. **Bijection `7` Couches SSOT, `28` CSV, Fractales & Mixins AST (`[GLOBAL-ARC-28]`, `[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`)** :
   - Vérifier la complétude des auditeurs `tools/mixins/audit_workspace/*.py` (`mixin_csv_sovereignty_auditor.py`, `mixin_doc_coherence_auditor.py`, `mixin_stem_ast_auditor.py`, `mixin_stray_scanner.py`), les `10` allowlists AST `frozenset()`, `_MAX_TOOLS_IN_CORE_SCC == 0`, la partition exhaustive `tools/*.py` et `config/audit_rules.yaml` (`tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_workspace_integrity.py`), la cohérence des `25` OM génériques (`001..025`, `make om-lint`) et du layout `docs/guides/` (`6` catégories, `snake_case`), Anti-Blind Mocks (`1` `def test_*`/fichier) et les plafonds fractals `0 OVER` (`NEAR >= 85%` informatif).
3. **Time Capsules, Socle `infra_prepared_v1` & Télémétrie Cgroup (`[GLOBAL-ARC-4]`, `[GLOBAL-ARC-32]`, `[GLOBAL-ARC-46]`)** :
   - Contrôler le gel autonome des Time Capsules (`core/utils/time_capsule/*.py`), la gouvernance `infra_prepared_v1` (`core/utils/config/infra_prepared_resolver.py`), la télémétrie cgroup (`core/telemetry_docker.py`, `core/utils/logging/parquet_telemetry_sink.py`) et la discriminance de `tests/global_arc/{config,dag_dispatcher,ssot_sync,time_capsule,utils_and_guardrails}/`.

## Validation
- `git status --short && make budget && make audit-workspace && make check-footprint && make audit-dead-refs exclude_tests_only=1 && make om-lint`
- Vérifier la présence de la matrice de conformité des `13` specs `global_arc/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
