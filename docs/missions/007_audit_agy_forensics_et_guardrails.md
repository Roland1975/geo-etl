# docs/missions/007_audit_agy_forensics_et_guardrails.md
# Mission 07 [READ_ONLY] — Forensique AGY, Économie de Tokens & Durcissement des Guardrails DevEx
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection en **lecture seule** (`make capsule-inspect run=<ref_run>`, `make schema-probe`, `make impact`) en phases `inv` et `run` (`0` mutation de fichier suivi dans Git, rejeu `make etl` sauté légitimement).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Exploiter les traces d'exécution réelles d'Antigravity (`data/batches/*/*/{inv,run}_{thinking,raw}.log`, `batch_state.parquet`, `data/batches/*/*/final_report.md`) pour identifier ce qui ralentit les sessions, gonfle inutilement le contexte ou provoque des échecs intermédiaires aux tollgates, et renforcer les garde-fous DevEx (`agy_run.py`, `batch_scheduler.py`, carte AST `tmp/repo_tree.txt`, `meta_prompt.yaml`, auditeurs statiques) afin d'accélérer les runs quel que soit le modèle sélectionné par phase (`inv_model=`, `run_model=`, `model=`, `effort=`).

## Invariants & Critères de Succès
- **Zéro friction récurrente non adressée** : Toute cause fréquente d'exploration redondante (`grep` évitables), d'`AUTO-CONTINUATION` intempestive ou d'échec au premier passage de `make check-q` doit se traduire par un enrichissement préventif de l'outillage ou du guidage SSOT.
- **Étanchéité et lisibilité de l'orchestration batch (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)** : Argument `lot=` unifié sur `batch-*` (`batch-status`, `batch-tail`, `batch-export-reports`), isolation stricte du template `docs/v${VERSION}/prompt_initio.txt` vs copie mutable `${STEP_DIR}/prompt_initio.txt`, journaux vierges par capsule et compatibilité multi-modèles (`inv_model=`, `run_model=`, `model=`, `effort=`).

## Pistes d'Exploration (phase `inv`)
- Analyser quantitativement les journaux des derniers lots sous `data/batches/` (durées `inv` vs `run`, déclenchements d'`AUTO-CONTINUATION`, erreurs capturées dans `last_error_report.txt`, appels d'outils répétitifs).
- Évaluer si des métadonnées manquantes dans `tmp/repo_tree.txt` ou `meta_prompt.yaml` peuvent supprimer des lectures exploratoires, suivre la pagination `tmp/repo_tree.txt` (`< 46 080 B/tranche`) et l'adoption de `make check-fast`, `make impact` et `make schema-probe` (`[TOOL-DEVEX-08]`), et vérifier la robustesse du filtrage PTY (`AgyPtyFilterMixin`) et des auditeurs rapides (`make audit-workspace`, `make audit-fractal` / `make budget`, `AuditWorkspaceTool`, `AuditFractalTool`).

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`** : Attention particulière aux fichiers déjà proches du seuil `212/250L` (`tools/agy_run.py`, `tools/batch_scheduler.py`) — factoriser proprement dans les mixins autorisés plutôt que dépasser `85 %` (`Total OVER: 0 | NEAR >= 85%: 0`).
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`), puis rapport chiffré dans `${STEP_DIR}/final_report.md`.
- **`MODE: READ_ONLY` (Audit pur en lecture seule)** : Ne modifier, créer ou supprimer aucun fichier suivi dans Git ni aucune donnée sous `data/` (`0` commit attendu) ; sauter le rejeu `make etl` et formuler les corrections proposées sous forme de spécifications d'OM atomiques (`050`–`999`, `[TOOL-DEVEX-04]`) dans `${STEP_DIR}/final_report.md` (en-tête 1 ligne `<!-- ${STEP_DIR}/final_report.md -->`).
