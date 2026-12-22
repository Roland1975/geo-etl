# docs/missions/013_plan_medium_regles_tool.md
# Mission 013 [READ_ONLY_PLAN] — Audit Normatif des Règles d'Outillage (`TOOL-*`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer exhaustivement les `18` spécifications d'outillage de `docs/ssot/yaml/specs/tool/TOOL_*.yaml` (`TOOL-AUDIT-00` et `TOOL-DEVEX-01`..`TOOL-DEVEX-17`, plus toute future spec) en bijection avec `core/audit/*.py`, `tools/*.py`, `tools/mixins/**/*.py`, `config/audit_rules.yaml`, `config/agent_harness_contract.yaml`, les `6` modules `makefiles/*.mk` (`04_dag_exports.mk` et `05_batch.mk` inclus) et `tests/tool/**`.
- **Socle DevEx étendu** : Couvre explicitement `TOOL-DEVEX-11` (`make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`), `TOOL-DEVEX-12` (`make cockpit`, `tools/datalake_cockpit.py`), `TOOL-DEVEX-13` (`make reproduce-script`, `tools/reproduce_script.py`), `TOOL-DEVEX-14` (`make pins`, `tools/manage_pins.py`, `data/pins/`), `TOOL-DEVEX-15` (`make sandbox-validate`, `tools/sandbox_validator.py`, `dag=exports`, `docs/guides/qa_and_exports/geo_sandbox_test_guide.md`), `TOOL-DEVEX-16` (self-healing 2 niveaux `tools/mixins/batch_scheduler/mixin_batch_exit_classifier.py`, `tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py`, `self_heal_events.jsonl`), `TOOL-DEVEX-17` (`AGENTS.md <= 8 000 B`, `meta_prompt.yaml <= 135 L / <= 14 000 B` (garde dur `20 000 B`), `config/agent_harness_contract.yaml`, `YAML_SPEC <= 24 KB`), les cliquets `config/audit_rules.yaml`, `om-read` et `om-plan` monophases (`[SKIP RUN MONOPHASE]`) et `make batch-agy-clean`.
- **Frontières explicites** : Distinct de `006_write_medium_surface_cli_makefile_et_contrat_cqrs.md` (maintenance directe surface CLI / Time Capsules `[GLOBAL-ARC-4]` / CQRS `[GLOBAL-ARC-34]`), de `007_plan_medium_agy_forensics_et_guardrails.md` (forensique PTY/batch) et de `016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md` (FinOps tokens/ROI).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make audit-dead-refs exclude_tests_only=1 && make om-lint`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L` (`<= 24 KB`), `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Confronter les `18` specs `docs/ssot/yaml/specs/tool/TOOL_*.yaml` à `tmp/repo_tree.txt` et à la sonde CLI, et n'ouvrir un outil/mixin que sur dérive `perimeters`/`implementation`/`test_binding` ou alerte fractale ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals `0 OVER` (`TOOL<=250L`, `TEST<=300L`, `YAML_SPEC<=45L`, `NEAR >= 85%` informatif).
- **Livrable** : la matrice normative `tool/` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Recensement Exhaustif des `18` Specs `TOOL_*.yaml` (`TOOL-AUDIT-00`, `TOOL-DEVEX-01`..`TOOL-DEVEX-17`)** :
   - Vérifier pour chaque spec l'alignement exact entre `description`, `perimeters`, `implementation`, `test_binding` et les modules actifs : diagnostics V3 (`TOOL-DEVEX-11` : `tools/audit_dead_refs.py`, `tools/audit_parquet_meta.py`, `tools/diff_brands_stratum.py`), cockpit (`TOOL-DEVEX-12` : `tools/datalake_cockpit.py`), reproductibilité (`TOOL-DEVEX-13` : `tools/reproduce_script.py`), pins (`TOOL-DEVEX-14` : `tools/manage_pins.py`, `data/pins/`), sandbox exports (`TOOL-DEVEX-15` : `tools/sandbox_validator.py`, `docs/guides/qa_and_exports/geo_sandbox_test_guide.md`), self-healing 2 niveaux (`TOOL-DEVEX-16` : `tools/mixins/batch_scheduler/mixin_batch_exit_classifier.py`, `tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py`, `self_heal_events.jsonl`), et gouvernance agentique/bootstrap (`TOOL-DEVEX-17` : `AGENTS.md <= 8 000 B`, `meta_prompt.yaml <= 135 L / <= 14 000 B` (garde dur `20 000 B`), `config/agent_harness_contract.yaml`, `YAML_SPEC <= 24 KB`, cliquets `config/audit_rules.yaml`).
   - Contrôler `[TOOL-DEVEX-07]` sur `tools/om_manager.py` (`make om-read`, `make om-plan`, `make om-write`, `make om-lint`), le court-circuit `om-read` et `om-plan` monophases (`[SKIP RUN MONOPHASE]`), `make batch-agy-clean` et la cohérence des `6` modules `makefiles/*.mk` (`04_dag_exports.mk`, `05_batch.mk` inclus).
2. **Orthogonalité AST & Gouvernance des Mixins (`[GLOBAL-ARC-31]`)** :
   - Contrôler que chaque fichier `tools/mixins/**/*.py` respecte `1` classe `*Mixin`, `0` classe de base, `0` attribut `: Callable` (usage de `cls: Any`), `0` fonction libre top-level, `1 <= count(def) <= 4` sans `def` imbriqué, et que chaque sous-package figure dans `EXPECTED_MIXIN_SUBDIRS` (`tools/mixins/audit_workspace/mixin_stray_scanner.py`).
3. **Couverture `tests/tool/**` & Cas Fail-Fast (`[GLOBAL-ARC-27]`, `[GLOBAL-ARC-30]`)** :
   - Vérifier que chaque fichier `tests/tool/**/test_*.py` est référencé dans le `test_binding` de sa spec `TOOL_*.yaml`, valide les cas Fail-Fast tagués et respecte les seuils `0 OVER` (`TOOL<=250L`, `TEST<=300L`, `YAML_SPEC<=45L`, `NEAR >= 85%` informatif).

## Validation
- `git status --short && make budget && make audit-workspace && make audit-dead-refs exclude_tests_only=1 && make om-lint`
- Vérifier la présence de la matrice normative `tool/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make impact`, `make budget`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
