# docs/missions/006_write_medium_surface_cli_makefile_et_contrat_cqrs.md
# Mission 006 [WRITE_COMMIT] — Surface CLI (`Makefile`, `tools/`), Time Capsules & Contrat CQRS
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_write -->

## Contexte
- **Finalité** : Maintenir de façon homogène, résiliente et rétrocompatible la surface opérationnelle exposée à l'opérateur (`Makefile`, les `6` modules `makefiles/00_helpers.mk`, `makefiles/01_dag_overture.mk`, `makefiles/02_dag_infra.mk`, `makefiles/03_dag_iso.mk`, `makefiles/04_dag_exports.mk`, `makefiles/05_batch.mk`, et `tools/*.py`) couvrant les `4` DAGs / `29` étapes, `28` CSV SSOT, `29` contrats Parquet et `91` specs (`REG-EXP-01..04`, `TOOL-DEVEX-12..17`), la complétude autonome des Time Capsules (`[GLOBAL-ARC-4]`) et la stabilité du contrat analytique CQRS (`[GLOBAL-ARC-34]`) consommé par `geo-etl-qa`.
- **Frontières explicites** : Distinct de `013_plan_medium_regles_tool.md` (audit normatif exhaustif du répertoire `docs/ssot/yaml/specs/tool/TOOL_*.yaml` et des `test_binding` `tests/tool/**`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make help && make budget && make check-footprint && make infra-sources-status && make infra-status && make infra-cache-status && make overture-status && make batch-status && make pins && make audit-dead-refs exclude_tests_only=1` (+ contrôle atomique `[SKIP QA STAMP]` de `tools/check_qa.py` et `tmp/.check_qa_stamp.json`).
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir un module `makefiles/*.mk` ou `tools/*.py` que sur dérive détectée par les sondes ci-dessus ou écart de parité ; reporter les cotes exactes `[NL/MAXL | def=N/MAX]` dans `prompt_initio.txt` avant remédiation.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Remédiation directe bornée (`MODE: WRITE_COMMIT`, sans manifeste)** : Corriger directement *in-place* les écarts détectés sur une portée bornée strictement à `<= 12` fichiers hors `docs/`, en garantissant `0 OVER` (`PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L`, `NEAR >= 85%` en vigie informative, `1 <= count(def) <= 4` par mixin).
- **Invariants de parité & tollgate `4/4 OK`** : Garantir la parité complète `Makefile` / `6` `makefiles/*.mk` / `tools/make_help.py` / `tools/*.py`, l'intégrité `lineage_v1`, la rétrocompatibilité CQRS, la validation `4/4 OK` et persister le bilan structuré dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Pistes d'Exploration
1. **Parité `Makefile` / `6` Modules `makefiles/*.mk` / `make help` / CLI `tools/*.py` (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`, `[GLOBAL-ARC-35]`, `[TOOL-DEVEX-01]`, `[TOOL-DEVEX-11]`, `[TOOL-DEVEX-12]`, `[TOOL-DEVEX-13]`, `[TOOL-DEVEX-14]`, `[TOOL-DEVEX-15]`, `[TOOL-DEVEX-16]`, `[REG-EXP-04]`)** :
   - Auditer la parité entre `Makefile`, les `6` modules `makefiles/00_helpers.mk`, `makefiles/01_dag_overture.mk`, `makefiles/02_dag_infra.mk`, `makefiles/03_dag_iso.mk`, `makefiles/04_dag_exports.mk`, `makefiles/05_batch.mk`, `tools/make_help.py` (`make help`) et les outils CLI `tools/*.py` (transparence hôte/conteneur, exceptions taguées sur argument invalide).
   - Contrôler explicitement les cibles `TOOL-DEVEX-11..16` & `[REG-EXP-04]` : `make om-read`, `make om-plan`, `make om-write`, `make om-lint` (`tools/om_manager.py`), `make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`, `make cockpit`, `make reproduce-script`, `make pin`, `make unpin`, `make pins`, `make batch-agy-clean`, `make exports`, `make exp-activate`, `make exp-docs`, `make sandbox-build`, `make sandbox-validate` (`5` cibles `makefiles/04_dag_exports.mk`), `make valhalla-restart`, `make valhalla-stop`, `make valhalla-start`, `make infra-cache-status`, `make batch-status` et `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`).
2. **Complétude Autonome des Time Capsules (`[GLOBAL-ARC-4]`)** :
   - Vérifier la chaîne de gel d'artefacts pure YAML + CSV + Markdown + `lineage_manifest.json` (`schema_version='lineage_v1'`) via `core/utils/time_capsule/capsule_artifact_freezer.py`, `core/utils/time_capsule/capsule_csv_consolidator.py`, `core/utils/time_capsule/capsule_lineage.py` et `tools/generate_docs.py` (`make doc run=<RUN_ID>`), bien distincte des outils visuels dédiés (`make capsule-audit`, `make capsule-widget`, `make metrics-chart`).
3. **Stabilité du Contrat CQRS (`[GLOBAL-ARC-34]`)** :
   - Vérifier la rétrocompatibilité de l'arborescence Parquet, du tri Z-Order et de la surface publique de `core/logic_wide_query.py` (`WideTableQueryEngine`) avec `geo-etl-qa`.

## Validation
- `python tools/sync_headers.py && make tree && make budget && make audit-dead-refs exclude_tests_only=1 && make check-q`
- Rejeu iso-périmètre conditionnel au code pipeline (`Delta_Rows = +0` via `make capsule-inspect run=<new_run_id> compare=<ref_run_id>`) et persistance du rapport dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection `make capsule-inspect` en phase `inv`, remédiation directe bornée en phase `run`, puis rejeu iso-périmètre (`make iso-activate stages="0-100" release=RELEASE dataset=DATASET toi=TOI && make etl` + `make capsule-inspect run=<new_run_id> compare=<ref_run_id>`, `Delta_Rows = +0`, `[GLOBAL-ARC-35]`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) est modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->
