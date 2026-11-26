# docs/missions/006_fix_surface_cli_makefile_et_contrat_cqrs.md
# Mission 06 [WRITE_COMMIT] — Audit de la Surface CLI (`Makefile`, `tools/`), Time Capsules HTML/YAML & Contrat CQRS
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, correction directe des écarts en phase `run`, puis rejeu iso-périmètre (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Garantir que toutes les interfaces exposées à l'opérateur (cibles `Makefile` / `makefiles/*.mk`, outils CLI `tools/*.py`, mode non-interactif/détaché) et aux consommateurs aval (Time Capsules HTML/YAML `[GLOBAL-ARC-4]` et moteur analytique CQRS `WideTableQueryEngine` `[GLOBAL-ARC-34]` utilisé par `geo-etl-qa`) fonctionnent de manière homogène, résiliente et sans rupture de contrat.

## Invariants & Critères de Succès
- **Parité `Makefile` $\leftrightarrow$ `tools/*.py` (`OM 120`, `[GLOBAL-ARC-35]`, `[TOOL-DEVEX-01]`)** : Cibles canoniques à tirets (`etl-activate`, `infra-activate`, `overture-activate`, `audit-fractal`, `export-validate`, `update-paths`, `datalake-build`, `datalake-status`, `toi-select`, `check-footprint`), paramètres unifiés (`stages=`, `run=` sur `make doc`, `lot=` sur `batch-*`), parité `100 % .PHONY <-> make help <-> argparse`, retrait de `.PHONY`/`make help` des `7` wrappers dépréciés et `4` cibles à underscore, transparence hôte/conteneur et échec propre via une exception taguée (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`) en cas d'argument invalide.
- **Complétude autonome des Time Capsules (`[GLOBAL-ARC-4]`)** : Chaque run fige sans perte ses YAML consolidés, configurations résolues, référentiels CSV, audits de routage et vues HTML autonomes dans `<run_dir>/docs/`.
- **Stabilité stricte du contrat CQRS (`[GLOBAL-ARC-34]`)** : L'arborescence Parquet, le tri Z-Order et les interfaces de `WideTableQueryEngine` demeurent 100 % rétrocompatibles avec `geo-etl-qa`.

## Pistes d'Exploration (phase `inv`)
- Auditer les cibles de `Makefile` et `makefiles/*.mk` face aux CLI Python correspondants, y compris les outils d'inspection et d'administration (`tools/inspect_capsule.py`, `tools/sql_probe.py`, `tools/build_datalake.py`, `tools/overture_admin.py`, `tools/toi_country_selector.py`, `tools/impact_graph.py`, `tools/schema_probe.py`).
- Vérifier le pipeline de gel d'artefacts (`capsule_artifact_freezer.py`, `capsule_csv_consolidator.py`, `tools/generate_docs.py`) et la surface publique de `core/logic_wide_query.py`.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`** : Maintenir `tools/*.py` et `tools/mixins/**/*.py` sous `<= 212/250L` (`0 NEAR >= 85%`, `1 <= count(def) <= 4` par mixin).
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`), test réel des cibles CLI non destructives (`make help`, `make budget`, `make capsule-inspect`, `make sql-probe`, `make check-footprint`, `make datalake-status`, `make infra-status`, `make overture-status`), et rapport dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
