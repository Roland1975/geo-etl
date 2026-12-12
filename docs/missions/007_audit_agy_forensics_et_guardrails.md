# docs/missions/007_audit_agy_forensics_et_guardrails.md
# Mission 007 [READ_ONLY_PLAN] — Forensique AGY, Robustesse PTY/Batch & Garde-Fous d'Orchestration
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la fiabilité opérationnelle, l'isolation des capsules et les garde-fous de l'orchestration AGY/batch (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`) à partir des traces réelles (`data/batches/`, `LOT_CONTEXT.md`, `batch_queue.parquet`, `batch_state.parquet`, `*_thinking.log`, `*_raw.log`, `tmp/last_error_report.txt`, `tmp/.check_qa_stamp.json`) afin de planifier le durcissement des mécanismes PTY, de pré-vol OM, de contrôle et d'auto-spawn.
- **Frontières explicites** : Distinct de `013_audit_ergonomie_agents_outils_et_empreinte_tokens.md` (FinOps empirique, `Δ5h`, budget bootstrap, matrice ROI & Stop-Loss) et de `010_fix_regles_tool.md` (audit normatif exhaustif des specs `TOOL_*.yaml`).

## Faits & Mesures
- **Traces & état de la file** : Inspecter en lecture seule `make batch-status`, `make budget`, `LOT_CONTEXT.md`, `data/batches/batch_queue.parquet`, les journaux `*_thinking.log` / `tmp/last_error_report.txt` et le guide opérationnel `docs/guides/AGY_BATCH_DEBUGGING_AND_RECOVERY.md`.
- **Surfaces critiques sous vigilance fractale** : Contrôler les marges (`config/ini/global_dags.ini` `[fractal_limits]`) de `tools/agy_run.py`, `tools/batch_scheduler.py`, `tools/om_manager.py` et `tools/check_qa.py` dans `tmp/repo_tree.txt`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict du contrat Single-Writer sur `run_thinking.log` et des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le diagnostic forensique dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`, et interdiction absolue de tout placeholder entre chevrons dans `title`/`objectives` — utiliser `{stage}`, `{slug}` ou des noms explicites sous peine de rejet Fail-Fast pré-spawn `[TOOL-DEVEX-07]`).

## Pistes d'Exploration
1. **Robustesse PTY, *Self-Healing* & Diagnostic de Stall (`tools/agy_run.py`, `tools/mixins/batch_scheduler/`)** :
   - Analyser les incidents réels d'`AUTO-CONTINUATION`, de blocage TUI, de timeouts ou d'échecs au premier passage de `make check-q` (`tmp/last_error_report.txt`), et auditer `tools/mixins/batch_scheduler/mixin_agy_pty_filter.py`, `tools/mixins/batch_scheduler/mixin_batch_pty_healing.py`, le court-circuit `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`) et la procédure de récupération `docs/guides/AGY_BATCH_DEBUGGING_AND_RECOVERY.md`.
2. **Pré-Vol OM, Isolation des Capsules & Routage des `6` Prompts Spécialisés (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)** :
   - Auditer `tools/om_manager.py` (`tools/mixins/om_manager/mixin_om_scaffold.py`, `tools/mixins/om_manager/mixin_om_linter.py`) et le pré-vol `make om-lint` dans `BatchSchedulerTool.plan_batch()`, ainsi que les `3` templates `docs/prompts/om_read.txt`, `docs/prompts/om_plan.txt`, `docs/prompts/om_write.txt`.
   - Contrôler l'étanchéité entre `docs/ssot/prompt_initio.txt` et `${STEP_DIR}/prompt_initio.txt`, le contrat Single-Writer sur `run_thinking.log`, l'auto-découverte `LOT_CONTEXT.md`, le routage des `6` prompts spécialisés (`docs/prompts/inv_read.txt`, `docs/prompts/run_read.txt`, `docs/prompts/inv_plan.txt`, `docs/prompts/run_plan.txt`, `docs/prompts/inv_write.txt`, `docs/prompts/run_write.txt`) et la cohérence des cibles de `makefiles/05_batch.mk` (`make batch-plan`, `make batch-cancel`, `make batch-stop`, `make batch-update`, `make batch-delete`, `make batch-archive`, `make batch-status`, `make batch-export-reports`, `make batch-tail`).
3. **Chaîne d'Auto-Spawn & File Hiérarchique (`tools/batch_spawn_plan.py`, `tools/batch_scheduler.py`)** :
   - Auditer l'extraction et la validation Fail-Fast d'`AUTO_PLAN_MANIFEST` (`tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py`, `tools/mixins/batch_scheduler/mixin_batch_spawn_guards.py`), dont la garde Fail-Fast pré-spawn anti-placeholders chevrons alignée sur `tools/mixins/om_manager/mixin_om_linter.py` avant création de sous-lot ou fichier mission, la réconciliation d'état et l'ordonnancement Depth-First des sous-lots.
4. **Cycle de Vie Binaire AGY CLI, Relevé `/usage` JSON & Hygiène Disque** :
   - Planifier la migration contrôlée `agy 1.4.7` vers `1.5.30` : pinning déterministe tarball + `sha512sum` dans `Dockerfile` après `pip install`, validation des regex TUI dans `tools/mixins/batch_scheduler/mixin_agy_pty_filter.py` et ajout des variables `AGY_CLI_DISABLE_LATEX=1`, `AGY_CLI_HIDE_ACCOUNT_INFO=1`, `AGY_CLI_DISABLE_AUTO_UPDATE=1` dans `docker-compose.yml`.
   - Intégrer la routine obligatoire d'hygiène disque `agy conversations clean --keep-recent 100` (avec `compact` optionnel) compensant la suppression de la purge auto à `500` conversations depuis `1.5.15`.
   - Remplacer le relevé PTY `/usage` par `agy -p "/usage" --output-format json` (puis `agy usage --output-format json` en `1.5.22+`) dans `tools/mixins/batch_scheduler/mixin_agy_settings.py` (`0` PII `Account:`, fallback PTY conservé si `agy_cmd is not None`, marqueurs `--- [USAGE DÉBUT/FIN] ---` préservés).

## Validation
- `git status --short && make budget && make batch-status`
- Vérifier la présence du diagnostic forensique et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) et forensique des lots `data/batches/` en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
