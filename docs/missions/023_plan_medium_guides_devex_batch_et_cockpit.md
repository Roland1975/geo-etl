# docs/missions/023_plan_medium_guides_devex_batch_et_cockpit.md
# Mission 023 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides DevEx, Harnais Batch, Pins & Cockpit (`docs/guides/devex_batch/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md` et planifier le comblement des lacunes documentaires DevEx sur `HEAD` : architecture `3` blocs `[GLOBAL-ARC-31]` (`workspace_targets`, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, renvoi vers `orchestrator/docs/CUTOVER_RUNBOOK.md`), statut live découplé AST (`make status`, `tools/live_status.py` `[TOOL-DEVEX-09]`), publication SSOT (`make ssot-publish`, `data/ssot/` `[TOOL-DEVEX-17]`), `dag_replay_matrix`, Couche 3 auto-resume `1x` (`make batch-resume`), télémétrie `KV%`/`PASSES`/`EST_TOK`, patch releases `vX.XX.YY` & `make common-export` (`[TOOL-DEVEX-14]`), cockpit HTML (`make cockpit`), reproductibilité E2E (`make reproduce-script`), fabrique OM (`make om-read`/`om-plan`/`om-write`/`om-lint`), file JIT et nettoyage datalake (`make datalake-clean`).
- **Périmètre couvert** : `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md`, confronté à `config/agent_harness_contract.yaml`, `tools/live_status.py`, `tools/publish_ssot.py`, `tools/mixins/batch_scheduler/mixin_batch_ssot_publish.py`, `tools/mixins/batch_scheduler/mixin_batch_resume_recovery.py`, `tools/mixins/batch_scheduler/mixin_batch_kv_telemetry.py`, `tools/mixins/batch_scheduler/mixin_batch_telemetry.py`, `tools/export_common_release.py`, `tools/manage_pins.py`, `core/utils/dag/pin_resolver.py`, `tools/datalake_cockpit.py`, `tools/reproduce_script.py`, `tools/om_manager.py`, `tools/clean_datalake.py` et `makefiles/05_batch.mk`.
- **Frontières explicites** : Distinct de `007_plan_medium_agy_forensics_et_guardrails.md` (forensique AGY/PTY), de `016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md` (optimisation tokens/CLI), des autres OM guides `019..022` et de `024_read_medium_audit_couverture_et_fraicheur_guides.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make pins && make batch-status && make status`.
- **Verrou CI fractal strict (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini` & `tests/tool/devex_cli/test_TOOL_DEVEX_06_capsule_forensics_and_sql_probe.py`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` ; exigence CI `all(r[6] == "OK")` imposant un statut `OK` sur `100 %` des fichiers audités (aucun fichier `OVER` ni en zone `NEAR >= 85%`).
- **Critère d'arrêt fermé & report des cotes** : Croiser `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md` avec `docs/ssot/yaml/specs/tool/TOOL_DEVEX_*.yaml`, `config/agent_harness_contract.yaml`, `makefiles/05_batch.mk`, `tools/live_status.py`, `tools/publish_ssot.py`, `tools/export_common_release.py`, `tools/om_manager.py`, `tools/manage_pins.py`, `tools/datalake_cockpit.py` et `tools/reproduce_script.py` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict du layout `docs/guides/{category}/{slug}.md` (`[GLOBAL-ARC-30]`), de la frontière `3` blocs `[GLOBAL-ARC-31]` (`workspace_targets` dans `config/agent_harness_contract.yaml`, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, renvoi vers `orchestrator/docs/CUTOVER_RUNBOOK.md`), du contrat Single-Writer et du verrou CI fractal strict `all(r[6] == "OK")` (statut `OK` sur `100 %` des fichiers audités, aucun fichier `OVER` ni en zone `NEAR >= 85%`).
- **Livrable** : la matrice de couverture DevEx/Batch/Cockpit/Pins et le plan d'enrichissement de `docs/guides/devex_batch/` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Harnais Batch, `3` Blocs, Statut Live Découplé, Publication SSOT & Self-Heal (`[GLOBAL-ARC-31]`, `[TOOL-DEVEX-09]`, `[TOOL-DEVEX-16]`, `[TOOL-DEVEX-17]`)** :
   - Auditer `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md` (§10 inclus) face à l'architecture `3` blocs `[GLOBAL-ARC-31]` (`workspace_targets` dans `config/agent_harness_contract.yaml`, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, cible `orchestrator`, renvoi vers `orchestrator/docs/CUTOVER_RUNBOOK.md`), au découplage AST de `tools/live_status.py` (`make status`, `tools/mixins/live_status/`, `0` import `batch_scheduler` `[TOOL-DEVEX-09]`), à `make ssot-publish` (`tools/publish_ssot.py`, `data/ssot/`, `ssot_publication_contract`, `tools/mixins/batch_scheduler/mixin_batch_ssot_publish.py` `[TOOL-DEVEX-17]`), à la matrice `dag_replay_matrix` (`brussels_ring2_res6` + `westhoek_rural_ring1_res6`), à `make om-read`, à la télémétrie `KV%`/`PASSES`/`EST_TOK` (`tools/mixins/batch_scheduler/mixin_batch_kv_telemetry.py`, `tools/mixins/batch_scheduler/mixin_batch_telemetry.py`) et au Self-Heal T1/T2 + Couche 3 Auto-Resume `1x` (`make batch-resume`, `tools/mixins/batch_scheduler/mixin_batch_resume_recovery.py`).
2. **Couverture Dédiée Patch Releases `vX.XX.YY`, Pins, Cockpit HTML & Reproductibilité E2E (`[TOOL-DEVEX-12]`, `[TOOL-DEVEX-13]`, `[TOOL-DEVEX-14]`)** :
   - Planifier sous `docs/guides/devex_batch/` une couverture dédiée aux patch releases `vX.XX.YY` (`origin_dag`, `change_reason`, `PATCH_{EXPORTS,ISO,INFRA,OVERTURE}`, `data/pins/v*/release.json`, `data/pins/latest`, `make pin`, `make unpin`, `make pins`, `make common-export`, `tools/export_common_release.py`, `tools/manage_pins.py`, `core/utils/dag/pin_resolver.py` `[TOOL-DEVEX-14]`), `make cockpit` (`tools/datalake_cockpit.py` `[TOOL-DEVEX-12]`), `make reproduce-script` (`tools/reproduce_script.py` `[TOOL-DEVEX-13]`) et `make datalake-clean` (`tools/clean_datalake.py` `[TOOL-DEVEX-03]`).
3. **Fabrique OM & File JIT (`[TOOL-DEVEX-07]`)** :
   - Vérifier la couverture opérateur de `make om-read`, `make om-plan`, `make om-write`, `make om-lint` (`tools/om_manager.py`) et de la file JIT (`batch_queue.parquet`).

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice d'audit DevEx/Batch/Cockpit/Pins, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`, `[TOOL-DEVEX-16]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make pins`, `make batch-status`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
