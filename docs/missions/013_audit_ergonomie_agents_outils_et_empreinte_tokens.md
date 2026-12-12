# docs/missions/013_audit_ergonomie_agents_outils_et_empreinte_tokens.md
# Mission 013 [READ_ONLY_PLAN] — FinOps Empirique, Ergonomie des Outils Agents (`INV`/`RUN`) & Empreinte Tokens
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Mesurer empiriquement l'efficacité opérationnelle des agents (`INV` vs `RUN`), la consommation réelle de tokens / KV-cache / quota `Δ5h` et le ROI net de chaque outil d'investigation afin de planifier des optimisations FinOps et ergonomiques à fort impact.
- **Surfaces bootstrap & outillage V3/DevEx** : Couvre les `6` prompts spécialisés (`docs/prompts/inv_read.txt`, `docs/prompts/run_read.txt`, `docs/prompts/inv_plan.txt`, `docs/prompts/run_plan.txt`, `docs/prompts/inv_write.txt`, `docs/prompts/run_write.txt`), les replis `docs/prompts/inv.txt` / `docs/prompts/run.txt`, les `3` templates OM (`docs/prompts/om_read.txt`, `docs/prompts/om_plan.txt`, `docs/prompts/om_write.txt`), `docs/ssot/prompt_initio.txt`, `meta_prompt.yaml`, `tmp/repo_tree.txt` (ainsi que les exports filtrés `tools/export_codebase.py`), l'outillage `make om-read` / `make om-plan` / `make om-write` / `make om-lint`, les `3` sondes `[TOOL-DEVEX-11]` et `[SKIP QA STAMP]`.
- **Frontières explicites** : Distinct de `007_audit_agy_forensics_et_guardrails.md` (fiabilité PTY/batch, isolation des capsules, garde-fous 3 modes) et de `010_fix_regles_tool.md` (audit normatif exhaustif des specs `TOOL_*.yaml`).

## Faits & Mesures
- **Autopsie empirique des lots `DONE`** : Extraire via `make batch-status`, `data/batches/batch_queue.parquet`, `batch_state.parquet`, `*_thinking.log`, `*_raw.log` et `final_report.md` les durées murales, temps de réflexion, consommation réelle `Δ5h` (`/usage`) et volumes de logs.
- **Empreinte statique bootstrap & KV-cache** : Mesurer lignes, octets et invariance de préfixe de `docs/ssot/prompt_initio.txt`, `meta_prompt.yaml`, `tmp/repo_tree.txt`, des `6` prompts spécialisés, des `2` prompts de repli et des `3` templates OM.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`) et du plafond `meta_prompt.yaml` (`<= 220` lignes).
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le tableau empirique `INV`/`RUN`, l'audit bootstrap/KV-cache et la matrice ROI & *Stop-Loss* dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Autopsie Quantitative `INV` vs `RUN` (`data/batches/`)** :
   - Extraire sur les derniers lots `DONE` : durées murales, temps de réflexion, consommation réelle `Δ5h` via `/usage` (hors fenêtre hebdomadaire), volumes `*_raw.log` / `*_thinking.log`, et top schémas de gaspillage d'appels d'outils (cascades `grep` / `python3 -c`, relectures redondantes, relances évitables de `make check-q` contournant `[SKIP QA STAMP]` / `tmp/.check_qa_stamp.json`).
2. **Audit du Budget Fixe de Bootstrap, Invariance KV-Cache & Focus par Lot (`tmp/repo_tree.txt`)** :
   - Mesurer l'empreinte réelle (lignes et octets) des `6` prompts spécialisés (`docs/prompts/inv_read.txt`, `docs/prompts/run_read.txt`, `docs/prompts/inv_plan.txt`, `docs/prompts/run_plan.txt`, `docs/prompts/inv_write.txt`, `docs/prompts/run_write.txt`), des replis `docs/prompts/inv.txt` / `docs/prompts/run.txt`, des `3` templates OM (`docs/prompts/om_read.txt`, `docs/prompts/om_plan.txt`, `docs/prompts/om_write.txt`), de `docs/ssot/prompt_initio.txt`, `meta_prompt.yaml` et `tmp/repo_tree.txt`.
   - Vérifier la pagination dynamique par tranches de `200` lignes jusqu'à EOF de `tmp/repo_tree.txt` sous le plafond `read_file` (sans troncature, préfixe de numéro de ligne inclus).
   - Évaluer l'invariance octet-pour-octet du préfixe KV-cache de `tmp/repo_tree.txt` (absence de variables dynamiques par lot comme `BUILD_ID` en en-tête, ordonnancement des sections par stabilité décroissante sans altérer `[REPO TREE DRIFT]`) ainsi que l'injection en **suffixe** de prompt d'une tranche ciblée par périmètre de lot (`incl=` dérivé des `target_files`, `ssot_specs` ou périmètres DAG/SSOT via `tools/export_codebase.py`).
3. **Matrice ROI & Critère *Stop-Loss* de l'Outillage Agent (`[TOOL-DEVEX-07]`, `[TOOL-DEVEX-08]`, `[TOOL-DEVEX-11]`)** :
   - Évaluer adoption, latence synchrone (`< 5 s`) et densité de sortie sur `make check-fast`, `make impact`, `make schema-probe`, `make capsule-inspect`, les `4` cibles OM (`make om-read`, `make om-plan`, `make om-write`, `make om-lint`), les `3` sondes `[TOOL-DEVEX-11]` (`make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`) et `[SKIP QA STAMP]` (`tmp/.check_qa_stamp.json`), puis classer chaque outil (`CONSERVER`, `CONDENSER`, `COMPLÉTER`, `SUPPRIMER`) en vérifiant son alignement avec `docs/ssot/yaml/specs/tool/TOOL_*.yaml`, `make help` et `meta_prompt.yaml`.

## Validation
- `git status --short && make budget && make batch-status`
- Vérifier la présence du tableau empirique `INV`/`RUN`, de l'audit bootstrap/KV-cache, de la matrice ROI & *Stop-Loss* et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-08]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : audit empirique en lecture seule sur les derniers lots `DONE` de `data/batches/` (`batch_queue.parquet`, `batch_state.parquet`, `*_thinking.log`, `*_raw.log`, `final_report.md`) et les artefacts bootstrap en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->