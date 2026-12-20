# docs/missions/023_plan_medium_guides_devex_batch_et_cockpit.md
# Mission 023 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides DevEx, Harnais Batch, Pins & Cockpit (`docs/guides/devex_batch/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer le guide `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md` et identifier les lacunes documentaires DevEx récentes : Couche 3 auto-resume `1x` (`make batch-resume`), télémétrie `KV%` / `PASSES` / `EST_TOK`, gouvernance des pins `data/pins/`, cockpit HTML (`make cockpit`), reproductibilité E2E (`make reproduce-script`), fabrique OM (`make om-read`/`om-plan`/`om-write`/`om-lint`), file JIT et nettoyage datalake (`make datalake-clean`).
- **Périmètre couvert** : `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md`, confronté à `tools/mixins/batch_scheduler/mixin_batch_resume_recovery.py`, `tools/mixins/batch_scheduler/mixin_batch_kv_telemetry.py`, `tools/mixins/batch_scheduler/mixin_batch_telemetry.py`, `tools/manage_pins.py`, `tools/datalake_cockpit.py`, `tools/reproduce_script.py`, `tools/om_manager.py`, `tools/clean_datalake.py` et `makefiles/05_batch.mk`.
- **Frontières explicites** : Distinct de `007_plan_medium_agy_forensics_et_guardrails.md` (forensique AGY/PTY), de `016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md` (optimisation tokens/CLI), des autres OM guides `019..022` et de `024_read_medium_audit_couverture_et_fraicheur_guides.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make pins && make batch-status`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Croiser `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md` avec `docs/ssot/yaml/specs/tool/TOOL_DEVEX_*.yaml`, `makefiles/05_batch.mk`, `tools/om_manager.py`, `tools/manage_pins.py`, `tools/datalake_cockpit.py` et `tools/reproduce_script.py` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict du layout `docs/guides/{category}/{slug}.md` (`[GLOBAL-ARC-30]`), du contrat Single-Writer et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif).
- **Livrable** : la matrice de couverture DevEx/Batch/Cockpit/Pins et le plan d'enrichissement de `docs/guides/devex_batch/` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Harnais Batch, Self-Healing T1/T2, Auto-Resume `1x` & Télémétrie (`[TOOL-DEVEX-16]`, `[TOOL-DEVEX-07]`, `[TOOL-DEVEX-17]`)** :
   - Auditer `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md` face à `make batch-resume`, `tools/mixins/batch_scheduler/mixin_batch_resume_recovery.py` (`resume_context.md`, `batch.max_auto_resume`, `BATCH_AUTO_RESUME_ACTIVE=1`), `tools/mixins/batch_scheduler/mixin_batch_kv_telemetry.py` (`KV%`) et `tools/mixins/batch_scheduler/mixin_batch_telemetry.py` (`PASSES`/`EST_TOK`).
2. **Gouvernance Pins, Cockpit HTML & Reproductibilité E2E (`[TOOL-DEVEX-12]`, `[TOOL-DEVEX-13]`, `[TOOL-DEVEX-14]`)** :
   - Évaluer la documentation des outils `make pin`, `make pins`, `make pins-backfill` (`tools/manage_pins.py`, `data/pins/`), `make cockpit` (`tools/datalake_cockpit.py`) et `make reproduce-script` (`tools/reproduce_script.py`).
3. **Fabrique OM, File JIT & Nettoyage Datalake (`[TOOL-DEVEX-03]`, `[TOOL-DEVEX-07]`)** :
   - Vérifier la couverture opérateur de `make om-read`, `make om-plan`, `make om-write`, `make om-lint` (`tools/om_manager.py`), de la file JIT et de `make datalake-clean` (`tools/clean_datalake.py`).

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice d'audit DevEx/Batch/Cockpit/Pins, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`, `[TOOL-DEVEX-16]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make pins`, `make batch-status`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
