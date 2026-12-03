# docs/missions/007_audit_agy_forensics_et_guardrails.md
# Mission 007 [READ_ONLY_PLAN] — Forensique AGY, Robustesse PTY/Batch & Garde-Fous d'Orchestration
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) et forensique des lots `data/batches/` en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Auditer la fiabilité opérationnelle, l'isolation des capsules et les garde-fous de l'orchestration AGY/batch (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`) à partir des traces réelles (`data/batches/`, `batch_queue.parquet`, `batch_state.parquet`, `*_thinking.log`, `*_raw.log`, `tmp/last_error_report.txt`) afin de planifier le durcissement des mécanismes PTY, de contrôle et d'auto-spawn.
- **Frontières explicites** : Distinct de `013_audit_ergonomie_agents_outils_et_empreinte_tokens.md` (FinOps empirique, `Δ5h`, budget bootstrap, matrice ROI & Stop-Loss) et de `010_fix_regles_tool.md` (audit normatif exhaustif des specs `TOOL_*.yaml`).

## Axes d'Exploration Dynamiques (SSOT)
1. **Robustesse PTY & *Self-Healing* (`tools/agy_run.py`, `tools/mixins/batch_scheduler/`)** :
   - Analyser les incidents réels d'`AUTO-CONTINUATION`, de blocage TUI, de timeouts ou d'échecs au premier passage de `make check-q` (`tmp/last_error_report.txt`), et auditer `tools/mixins/batch_scheduler/mixin_agy_pty_filter.py` et `tools/mixins/batch_scheduler/mixin_batch_pty_healing.py`.
2. **Isolation des Capsules & Contrat des 3 Modes (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)** :
   - Contrôler l'étanchéité entre le template immuable `docs/v${VERSION}/prompt_initio.txt` et la copie de capsule `${STEP_DIR}/prompt_initio.txt`, le contrat Single-Writer sur `run_thinking.log`, le routage des 3 modes (`READ_ONLY`, `READ_ONLY_PLAN`, `WRITE_COMMIT`) et la cohérence des cibles `make batch-plan`, `make batch-status`, `make batch-tail`, `make batch-export-reports`, `make batch-cancel`, `make batch-stop`.
3. **Chaîne d'Auto-Spawn & File Hiérarchique (`tools/batch_spawn_plan.py`, `tools/batch_scheduler.py`)** :
   - Auditer l'extraction et la validation Fail-Fast d'`AUTO_PLAN_MANIFEST` (`tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py`), la réconciliation d'état et l'ordonnancement Depth-First des sous-lots.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, vigilance particulière sur la marge fractale (`config/ini/global_dags.ini` `[fractal_limits]`) de `tools/agy_run.py` et `tools/batch_scheduler.py` lors du découpage.
- **Rapport & Manifeste** : Persister le diagnostic forensique dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
