# docs/missions/06_audit_surface_cli_makefile_et_contrat_cqrs.md
# Mission 06 [READ_ONLY] — Audit de la Surface CLI (`Makefile`, `tools/`), Time Capsules HTML/YAML & Contrat CQRS
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection en **lecture seule** (`make capsule-inspect run=<ref_run>`, `make schema-probe`, `make impact`) en phases `inv` et `run` (`0` mutation de fichier suivi dans Git, rejeu `make etl` sauté légitimement).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Garantir que toutes les interfaces exposées à l'opérateur (cibles `Makefile` / `makefiles/*.mk`, outils CLI `tools/*.py`, mode non-interactif/détaché) et aux consommateurs aval (Time Capsules HTML/YAML `[GLOBAL-ARC-4]` et moteur analytique CQRS `WideTableQueryEngine` `[GLOBAL-ARC-34]` utilisé par `geo-etl-qa`) fonctionnent de manière homogène, résiliente et sans rupture de contrat.

## Invariants & Critères de Succès
- **Parité `Makefile` $\leftrightarrow$ `tools/*.py`** : Toute cible documentée dans `make help` et `.PHONY` invoque des options exactement supportées par `argparse`, fonctionne de manière transparente sur l'hôte comme dans le conteneur et échoue proprement via une exception taguée (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`) en cas d'argument invalide.
- **Complétude autonome des Time Capsules (`[GLOBAL-ARC-4]`)** : Chaque run fige sans perte ses YAML consolidés, configurations résolues, référentiels CSV, audits de routage et vues HTML autonomes dans `<run_dir>/docs/`.
- **Stabilité stricte du contrat CQRS (`[GLOBAL-ARC-34]`)** : L'arborescence Parquet, le tri Z-Order et les interfaces de `WideTableQueryEngine` demeurent 100 % rétrocompatibles avec `geo-etl-qa`.

## Pistes d'Exploration (phase `inv`)
- Auditer les cibles de `Makefile` et `makefiles/*.mk` face aux CLI Python correspondants, y compris les outils d'inspection (`tools/inspect_capsule.py`, `tools/sql_probe.py` — notamment sa capacité d'hydratation sur l'ensemble des étapes SQL comme `compute_tt_matrix_res12`).
- Vérifier le pipeline de gel d'artefacts (`capsule_artifact_freezer.py`, `capsule_csv_consolidator.py`, `tools/generate_docs.py`) et la surface publique de `core/logic_wide_query.py`.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`** : Maintenir `tools/*.py` et `tools/mixins/**/*.py` sous `<= 212/250L` (`0 NEAR >= 85%`, `1 <= count(def) <= 4` par mixin).
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`), test réel des cibles CLI non destructives (`make help`, `make budget`, `make capsule-inspect`, `make sql-probe`), et rapport dans `${STEP_DIR}/final_report.md`.
- **`MODE: READ_ONLY` (Audit pur en lecture seule)** : Ne modifier, créer ou supprimer aucun fichier suivi dans Git ni aucune donnée sous `data/` (`0` commit attendu) ; sauter le rejeu `make etl` et formuler les corrections proposées sous forme de spécifications d'OM atomiques (`50`–`99`) dans `${STEP_DIR}/final_report.md` (en-tête 1 ligne `<!-- ${STEP_DIR}/final_report.md -->`).
