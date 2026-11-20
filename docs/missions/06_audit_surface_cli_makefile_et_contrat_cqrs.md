# docs/missions/06_audit_surface_cli_makefile_et_contrat_cqrs.md
# VERSION ID: 01
# Demande Récurrente 06 — Audit de la Surface CLI (`Makefile`, `tools/`), des Time Capsules HTML/YAML & du Contrat CQRS (`geo-etl-qa`)

## Contexte & Objectif
Vérifier la cohérence, l'ergonomie, la résilience hors-TTY et la non-régression de toute la surface opérationnelle exposée à l'opérateur et aux systèmes aval : cibles `Makefile` / `makefiles/*.mk`, outils CLI `tools/*.py`, génération autonome de la documentation Time Capsule HTML/YAML (`[GLOBAL-ARC-4]`) et stabilité du contrat de lecture analytique CQRS (`[GLOBAL-ARC-34]`, `core/logic_wide_query.py` / `WideTableQueryEngine`) consommé par le dépôt externe `geo-etl-qa`.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Consulter `tmp/repo_tree.txt` en une seule passe et exécuter `make budget` pour vérifier que chaque fichier `tools/*.py` et `tools/mixins/**/*.py` reste sous `< 212/250L` (`0 NEAR >= 85%`, `1 <= count(def) <= 4` pour les mixins).
- **`[GLOBAL-ARC-25]` & `[GLOBAL-ARC-27]`** : Toute erreur CLI doit lever une exception explicite taguée (`[TOOL-DEVEX-01]` à `[TOOL-DEVEX-06]`, `[GLOBAL-ARC-4]`, `[GLOBAL-ARC-34]`).

## Périmètre d'Inspection & Actions
1. **Audit de Cohérence `Makefile` & `makefiles/{01_pipeline_devex,02_datalake_valhalla,03_qa_release}.mk`** :
   - Vérifier que chaque cible déclarée dans `.PHONY` et documentée dans `make help` (`etl`, `activate`, `view`, `night-audit`, `om-agy`, `agy-inv`, `agy-run`, `agy-tail`, `agy-stop`, `batch-plan`, `batch-run`, `session`, `patch`, `rollback`, `check-q`, `budget`, `capsule-inspect`, `sql-probe`, `test`, `doc`, `export`, `tree`, `export_validate`, `release`, `clean`, `update_paths`) invoque des arguments CLI exactement alignés avec `argparse` dans `tools/*.py`.
   - Vérifier la compatibilité transparente Hôte (`docker exec`) vs Conteneur (`/.dockerenv`) ainsi que le fonctionnement sans TTY (`setsid` / batch détaché).
2. **Audit de la Time Capsule Auto-Portante HTML/YAML (`[GLOBAL-ARC-4]` / `tools/generate_docs.py`)** :
   - Vérifier que `freeze_run_artifacts()` (`core/utils/time_capsule/capsule_artifact_freezer.py`), `consolidate_run_csv_configs()` (`capsule_csv_consolidator.py`) et `GenerateDocsTool` (`tools/generate_docs.py` + `tools/templates/*.html.j2`) figent sans perte les 3 YAML consolidés (`pipeline_consolidated.yaml`, `specs_consolidated.yaml`, `parquet_contracts_consolidated.yaml`), `config_resolved.ini`, les 13 `config_csv/*_cfg.csv`, `dag_routing_audit.txt` et les pages HTML dans `<run_dir>/docs/`.
3. **Audit de Stabilité du Contrat Analytique CQRS (`[GLOBAL-ARC-34]` / `WideTableQueryEngine`)** :
   - Auditer `core/logic_wide_query.py` (`WideTableQueryEngine.query_by_isochrone`, `query_by_polygon`), `core/parquet_contracts.py` et `config/contracts/contract_*.yaml` pour garantir que l'arborescence `<run_dir>/<idx>_<stage_id>/*.parquet`, le tri Z-Order (`h3_res12`, `origin_res12`, `h3_res11`) et les schémas Parquet consommés en lecture seule par `geo-etl-qa` ne subissent aucune rupture de contrat.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Tester en conditions réelles les cibles CLI non destructives (`make help`, `make budget`, `make capsule-inspect`, `make sql-probe`).
3. Rédiger le rapport complet dans `tmp/audit_report_<om_slug>.md`.
