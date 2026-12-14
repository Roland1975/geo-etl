# docs/missions/007_plan_medium_agy_forensics_et_guardrails.md
# Mission 007 [READ_ONLY_PLAN] — Forensique AGY, Robustesse PTY/Batch & Garde-Fous d'Orchestration
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la fiabilité opérationnelle, l'isolation des capsules et les garde-fous de l'orchestration AGY/batch (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`, `[TOOL-DEVEX-16]`) à partir des traces réelles (`data/batches/`, `LOT_CONTEXT.md`, `data/batches/batch_queue.parquet`, `batch_state.parquet`, `self_heal_events.jsonl`, `*_thinking.log`, `tmp/last_error_report.txt`, `tmp/.check_qa_stamp.json`) sur le socle `4` DAGs / `29` étapes, `28` CSV SSOT, `29` contrats Parquet, `6` `makefiles/*.mk` et `90` specs (`REG-EXP-01..04`, `TOOL-DEVEX-12..16`), afin de planifier le durcissement PTY, self-healing 2 niveaux, pré-vol OM et auto-spawn.
- **Frontières explicites** : Distinct de `016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md` (FinOps empirique, `Δ5h`, budget bootstrap, matrice ROI & Stop-Loss) et de `013_plan_medium_regles_tool.md` (audit normatif exhaustif des specs `TOOL_*.yaml`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make batch-status && make budget && make om-lint` (+ lecture ciblée des `15` derniers lots de `data/batches/batch_queue.parquet`, des `self_heal_events.jsonl` récents et de `tmp/last_error_report.txt`).
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L` ; vigilance particulière sur `tools/agy_run.py`, `tools/batch_scheduler.py`, `tools/om_manager.py` et `tools/check_qa.py`.
- **Critère d'arrêt fermé & report des cotes** : Borner les lectures de code à la liste fermée des `11` modules cibles ci-dessous (et aux traces d'incidents effectifs) ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict du contrat Single-Writer sur `run_thinking.log` et des plafonds fractals `0 NEAR`.
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister le diagnostic forensique dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` chevron hors whitelist CLI (`{stage}`, `{slug}`), et **ne jamais écrire de directive mode lecture seule dans le bloc YAML `AUTO_PLAN_MANIFEST`** (utiliser les termes `om-read` / `om-plan` dans `title`, `context_source` et `objectives`).

## Pistes d'Exploration
1. **PTY & Self-Healing 2 Niveaux (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-16]`)** :
   - Analyser les incidents réels (`AUTO-CONTINUATION`, blocage TUI, timeouts, échecs `make check-q` dans `tmp/last_error_report.txt`, événements `self_heal_events.jsonl`) et auditer la tranche fermée : `tools/agy_run.py`, `tools/mixins/batch_scheduler/mixin_agy_pty_filter.py`, `tools/mixins/batch_scheduler/mixin_batch_pty_healing.py`, `tools/mixins/batch_scheduler/mixin_batch_exit_classifier.py`, `tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py` (+ `tools/check_qa.py`, `tmp/.check_qa_stamp.json`).
2. **Pré-Vol `om-lint`, `om-read` & `om-plan` Monophases (`[SKIP RUN MONOPHASE]`), Routage `6` Prompts & Auto-Spawn (`[TOOL-DEVEX-07]`)** :
   - Auditer la tranche fermée : `tools/om_manager.py`, `tools/mixins/om_manager/mixin_om_linter.py`, `tools/mixins/batch_scheduler/mixin_agy_prompt_contract.py`, `tools/mixins/batch_scheduler/mixin_batch_runs.py`, `tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py`, `tools/mixins/batch_scheduler/mixin_batch_spawn_guards.py` (+ `tools/batch_spawn_plan.py`, `tools/batch_scheduler.py`).
   - Contrôler l'étanchéité entre `docs/ssot/prompt_initio.txt` et la copie isolée par capsule (`om-write`), les court-circuits monophases `om-read` et `om-plan` (`[SKIP RUN MONOPHASE]`), le contrat Single-Writer sur `run_thinking.log`, l'auto-découverte `LOT_CONTEXT.md`, la garde Fail-Fast anti-placeholders chevrons et l'ordonnancement Depth-First.
3. **Hygiène `agy 1.5.30`, `/usage` JSON & Conteneur (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)** :
   - Auditer `tools/mixins/batch_scheduler/mixin_agy_usage_hygiene.py`, `makefiles/05_batch.mk` (`make batch-agy-clean`), `Dockerfile`, `docker-compose.yml` (`AGY_CLI_*`) et `docs/guides/AGY_BATCH_DEBUGGING_AND_RECOVERY.md` : relevé `/usage` JSON `0` PII (repli PTY), purge `keep_recent=100` / `compact`, stabilité regex TUI et récupération de stall.

## Validation
- `git status --short && make budget && make batch-status && make om-lint`
- Vérifier la présence du diagnostic forensique, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) et forensique des lots `data/batches/` en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
