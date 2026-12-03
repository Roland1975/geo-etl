# docs/missions/013_audit_ergonomie_agents_outils_et_empreinte_tokens.md
# Mission 013 [READ_ONLY_PLAN] — FinOps Empirique, Ergonomie des Outils Agents (`INV`/`RUN`) & Empreinte Tokens
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-08]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : audit empirique en lecture seule sur les derniers lots `DONE` de `data/batches/` (`batch_queue.parquet`, `batch_state.parquet`, `*_thinking.log`, `*_raw.log`, `final_report.md`) et les artefacts bootstrap en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Mesurer empiriquement l'efficacité opérationnelle des agents (`INV` vs `RUN`), la consommation réelle de tokens / KV-cache / quota `Δ5h` et le ROI net de chaque outil d'investigation afin de planifier des optimisations FinOps et ergonomiques à fort impact.
- **Frontières explicites** : Distinct de `007_audit_agy_forensics_et_guardrails.md` (fiabilité PTY/batch, isolation des capsules, garde-fous 3 modes) et de `010_fix_regles_tool.md` (audit normatif exhaustif des specs `TOOL_*.yaml`).

## Axes d'Exploration Dynamiques (SSOT)
1. **Autopsie Quantitative `INV` vs `RUN` (`data/batches/`)** :
   - Extraire sur les derniers lots `DONE` : durées murales, temps de réflexion, consommation réelle `Δ5h` via `/usage` (hors fenêtre hebdomadaire), volumes `*_raw.log` / `*_thinking.log`, et top schémas de gaspillage d'appels d'outils (cascades `grep` / `python3 -c`, relectures redondantes, relances évitables de `make check-q`).
2. **Audit du Budget Fixe de Bootstrap & Pagination `tmp/repo_tree.txt`** :
   - Mesurer l'empreinte réelle (lignes et octets) de `docs/v${VERSION}/prompt_initio.txt`, `meta_prompt.yaml`, `docs/prompts/inv.txt`, `docs/prompts/run.txt` et `tmp/repo_tree.txt`.
   - Vérifier la pagination dynamique par tranches de `200` lignes jusqu'à EOF de `tmp/repo_tree.txt` sous le plafond `read_file` (sans troncature, préfixe de numéro de ligne inclus).
3. **Matrice ROI & Critère *Stop-Loss* de l'Outillage Agent** :
   - Évaluer adoption, latence synchrone (`< 5 s`) et densité de sortie sur `make check-fast`, `make impact`, `make schema-probe` et `make capsule-inspect`, puis classer chaque outil (`CONSERVER`, `CONDENSER`, `COMPLÉTER`, `SUPPRIMER`) et vérifier son alignement avec `docs/v${VERSION}/yaml/specs/tool/TOOL_*.yaml`, `make help` et `meta_prompt.yaml`.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`) dans les lots proposés.
- **Rapport & Manifeste** : Persister le tableau empirique `INV`/`RUN`, l'audit bootstrap et la matrice ROI & *Stop-Loss* dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
