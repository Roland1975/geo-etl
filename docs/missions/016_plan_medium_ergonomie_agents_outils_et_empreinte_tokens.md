# docs/missions/016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md
# Mission 016 [READ_ONLY_PLAN] — FinOps Empirique, Ergonomie des Outils Agents (`INV`/`RUN`) & Empreinte Tokens
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Mesurer empiriquement l'efficacité opérationnelle des agents (`INV` vs `RUN`), suivre les colonnes `PASSES` et `EST_TOK` produites par `BatchTelemetryMixin` (`tools/mixins/batch_scheduler/mixin_batch_telemetry.py`, formule gelée pour comparabilité avant/après, zéro effet Goodhart) selon le protocole de comparaison avant/après sur `5` lots comparables, la consommation réelle de tokens / KV-cache / quota `Δ5h` via `/usage` JSON `agy 1.5.30` (`tools/mixins/batch_scheduler/mixin_agy_usage_hygiene.py`, `make batch-agy-clean`), le gain des modes `om-read` et `om-plan` monophases (`[SKIP RUN MONOPHASE]`), le coût du self-healing 2 niveaux (`[TOOL-DEVEX-16]`, `self_heal_events.jsonl`) et le ROI net de chaque outil d'investigation afin de planifier des optimisations FinOps à fort impact.
- **Surfaces bootstrap & outillage DevEx** : Couvre les `6` prompts spécialisés (`docs/prompts/inv_read.txt`, `docs/prompts/run_read.txt`, `docs/prompts/inv_plan.txt`, `docs/prompts/run_plan.txt`, `docs/prompts/inv_write.txt`, `docs/prompts/run_write.txt`), les `2` replis (`docs/prompts/inv.txt`, `docs/prompts/run.txt`), les `3` templates OM (`docs/prompts/om_read.txt`, `docs/prompts/om_plan.txt`, `docs/prompts/om_write.txt`), `docs/ssot/prompt_initio.txt`, `meta_prompt.yaml` (`<= 28 500 B`, cible `<= 28 200 B`), `tmp/repo_tree.txt` (invariance préfixe KV-cache) et la chaîne `TOOL-DEVEX-07`..`TOOL-DEVEX-16`.
- **Frontières explicites** : Distinct de `007_plan_medium_agy_forensics_et_guardrails.md` (fiabilité PTY/batch, isolation des capsules, garde-fous 3 modes) et de `013_plan_medium_regles_tool.md` (audit normatif exhaustif des specs `TOOL_*.yaml`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make batch-status && wc -c meta_prompt.yaml docs/ssot/prompt_initio.txt tmp/repo_tree.txt docs/prompts/*.txt` (budgets *Stop-Loss* `make batch-status` : `<= 4 096 B`, `< 1.0 s`, colonnes `PASSES` & `EST_TOK`).
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L` (+ `meta_prompt.yaml <= 28 500 B`, cible `<= 28 200 B`).
- **Critère d'arrêt fermé & report des cotes** : Borner l'autopsie empirique aux `15` derniers lots `DONE` (`data/batches/batch_queue.parquet`, `batch_state.parquet`, `self_heal_events.jsonl`, `*_thinking.log`, `final_report.md`) et aux fichiers bootstrap mesurés ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds `0 NEAR`, de `meta_prompt.yaml <= 28 500 B` (cible `<= 28 200 B`) et du gel strict de la formule `PASSES`/`EST_TOK` dans `tools/mixins/batch_scheduler/mixin_batch_telemetry.py` (`BatchTelemetryMixin`) pour préserver une comparaison avant/après homogène.
- **Livrable** : le tableau empirique `INV`/`RUN` (`PASSES` & `EST_TOK`), le bilan avant/après sur `5` lots, l'audit bootstrap/KV-cache et la matrice ROI & *Stop-Loss* dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Autopsie Quantitative `INV` vs `RUN`, `PASSES`/`EST_TOK`, `/usage` JSON `agy 1.5.30` & Self-Healing (`data/batches/`)** :
   - Extraire sur les derniers lots `DONE` : colonnes `PASSES` et `EST_TOK` via `make batch-status` (`BatchTelemetryMixin`, `tools/mixins/batch_scheduler/mixin_batch_telemetry.py`, formule gelée), durées murales, temps de réflexion, consommation `Δ5h` via `/usage` JSON `agy 1.5.30` (`tools/mixins/batch_scheduler/mixin_agy_usage_hygiene.py`), impact de `om-read` et `om-plan` monophases (`[SKIP RUN MONOPHASE]`), surcoût du self-healing 2 niveaux (`[TOOL-DEVEX-16]`, `self_heal_events.jsonl`), et vérification de l'absence de relecture inutile de `tmp/repo_tree.txt` en phase `RUN` `om-write` ainsi que du top gaspillages d'outils (cascades `grep`, relances évitables contournant `[SKIP QA STAMP]` / `tmp/.check_qa_stamp.json`).
   - **Protocole de comparaison avant/après sur `5` lots à périmètre comparable (`2` `om-plan` + `3` `om-write`)** : comparer la baseline figée post-`lot256.1` (`2` `om-plan` : `lot255.0` `~4.8k`/`10p`, `lot256.0` `~4.9k`/`10p`, réf. `lot253.0..256.0` moy. `~5.4k`/`11.0p` ; `3` `om-write` : `lot255.1` `~6.4k`/`5p`, `lot255.2` `~6.0k`/`7p`, `lot256.1` `~7.1k`/`10p`, moy. `~6.5k`/`7.3p`, réf. `lot253.1..256.1` moy. `~6.3k`/`7.0p`) aux `5` lots suivants post-`lot257.2` (`2` `om-plan` + `3` `om-write`) avec pour cible `>= 5%` de réduction relative d'`EST_TOK` par strate, baisse moyenne des `PASSES` à périmètre comparable, `make batch-status <= 4 096 B` / `< 1.0 s`, `18/18` `make om-lint OK`, `4/4` `make check-q OK` et `0` régression QA/self-heal (`self_heal_events.jsonl`).
2. **Budget Fixe de Bootstrap, Invariance KV-Cache & Pagination `tmp/repo_tree.txt`** :
   - Mesurer lignes et octets des `6` prompts spécialisés, `2` replis, `3` templates OM, `docs/ssot/prompt_initio.txt`, `meta_prompt.yaml` (`<= 28 500 B`, cible `<= 28 200 B`) et `tmp/repo_tree.txt` (pagination `200` L jusqu'à EOF sans troncature `read_file`).
   - Vérifier l'invariance octet-pour-octet du préfixe KV-cache (variables dynamiques `BUILD_ID`/`OM_SLUG`/`LOG_FILE` en suffixe uniquement, `0` drift `[REPO TREE DRIFT]`).
3. **Matrice ROI & Critère *Stop-Loss* `TOOL-DEVEX-07`..`TOOL-DEVEX-16`** :
   - Évaluer adoption, latence synchrone (`< 5 s`) et densité de sortie sur `make check-fast`, `make impact`, `make schema-probe`, `make capsule-inspect`, `make om-read`/`om-plan`/`om-write`/`om-lint`, `make audit-dead-refs`/`audit-parquet-meta`/`diff-brands-stratum`, `make cockpit`, `make reproduce-script`, `make pins`, `make sandbox-validate`, `make batch-agy-clean` et `[SKIP QA STAMP]`, puis classer chaque outil (`CONSERVER`, `CONDENSER`, `COMPLÉTER`, `SUPPRIMER`).

## Validation
- `git status --short && make budget && make batch-status && wc -c meta_prompt.yaml docs/ssot/prompt_initio.txt tmp/repo_tree.txt docs/prompts/*.txt`
- Vérifier la présence du relevé `PASSES`/`EST_TOK`, du bilan avant/après sur `5` lots comparables, du tableau empirique `INV`/`RUN`, de l'audit bootstrap/KV-cache, de la matrice ROI & *Stop-Loss*, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-08]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : audit empirique en lecture seule sur les derniers lots `DONE` de `data/batches/` (`batch_queue.parquet`, `batch_state.parquet`, `self_heal_events.jsonl`, `*_thinking.log`, `final_report.md`) et les artefacts bootstrap en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
