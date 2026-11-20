# docs/missions/07_audit_agy_forensics_et_guardrails.md
# VERSION ID: 03
# Demande Récurrente 07 — Forensique AGY, Économie de Tokens & Durcissement des Guardrails DevEx

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `agy-inv`, puis rejeu iso-périmètre `make activate aliases="0-100" release=<r> dataset=<d> toi=<t> && make etl` et comparaison `make capsule-inspect run=<new_run> compare=<ref_run>` (`Delta_Rows = +0`) en phase `agy-run` (repli `uccle_churchill` uniquement si `target_runs` est vide).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Exploiter les traces d'exécution réelles d'Antigravity (`data/batches/*/*/{inv,run}_{thinking,raw}.log`, `batch_state.parquet`, `tmp/audit_report_*.md`) pour identifier ce qui ralentit les sessions, gonfle inutilement le contexte ou provoque des échecs intermédiaires aux tollgates, et renforcer les garde-fous DevEx (`agy_run.py`, `batch_scheduler.py`, carte AST `tmp/repo_tree.txt`, `meta_prompt.yaml`, auditeurs statiques) afin d'accélérer les runs quel que soit le modèle sélectionné (`model=`).

## Invariants & Critères de Succès
- **Zéro friction récurrente non adressée** : Toute cause fréquente d'exploration redondante (`grep` évitables), d'`AUTO-CONTINUATION` intempestive ou d'échec au premier passage de `make check-q` doit se traduire par un enrichissement préventif de l'outillage ou du guidage SSOT.
- **Étanchéité et lisibilité de l'orchestration batch (`[TOOL-DEVEX-04]`)** : Suivi d'état fiable (`batch-status`, `batch-tail`), isolation complète des journaux vierges par capsule et compatibilité multi-modèles (`--model` / `--effort`).

## Pistes d'Exploration (`agy-inv`)
- Analyser quantitativement les journaux des derniers lots sous `data/batches/` (durées `inv` vs `run`, déclenchements d'`AUTO-CONTINUATION`, erreurs capturées dans `last_error_report.txt`, appels d'outils répétitifs).
- Évaluer si des métadonnées manquantes dans `tmp/repo_tree.txt` ou `meta_prompt.yaml` peuvent supprimer des lectures exploratoires, et vérifier la robustesse du filtrage PTY (`NightPtyFilterMixin`) et des auditeurs rapides (`audit_workspace`, `audit_fractal`).

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`** : Attention particulière aux fichiers déjà proches du seuil `212/250L` (`tools/agy_run.py`, `tools/batch_scheduler.py`) — factoriser proprement dans les mixins autorisés plutôt que dépasser `85 %` (`Total OVER: 0 | NEAR >= 85%: 0`).
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`), puis rapport chiffré dans `tmp/audit_report_<om_slug>.md`.
