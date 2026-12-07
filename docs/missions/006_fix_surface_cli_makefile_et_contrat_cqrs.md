# docs/missions/006_fix_surface_cli_makefile_et_contrat_cqrs.md
# Mission 006 [WRITE_COMMIT] — Surface CLI (`Makefile`, `tools/`), Time Capsules & Contrat CQRS
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_write -->

## Contexte
- **Finalité** : Maintenir de façon homogène, résiliente et rétrocompatible la surface opérationnelle exposée à l'opérateur (`Makefile`, les `5` modules `makefiles/00_helpers.mk`, `makefiles/01_dag_overture.mk`, `makefiles/02_dag_infra.mk`, `makefiles/03_dag_iso.mk`, `makefiles/05_batch.mk`, et `tools/*.py`), la complétude autonome des Time Capsules (`[GLOBAL-ARC-4]`) et la stabilité du contrat analytique CQRS (`[GLOBAL-ARC-34]`) consommé par `geo-etl-qa`.
- **Frontières explicites** : Distinct de `010_fix_regles_tool.md` (audit normatif exhaustif du répertoire `docs/ssot/yaml/specs/tool/TOOL_*.yaml` et des `test_binding` `tests/tool/**`).

## Faits & Mesures
- **Sondes CLI non destructives** : Vérifier en conditions réelles `make help` (`tools/make_help.py`), `make budget`, `make capsule-inspect`, `make sql-probe`, `make check-footprint`, `make infra-sources-status`, `make infra-status`, `make infra-cache-status`, `make overture-status`, `make batch-status`, `make om-lint`, `make audit-dead-refs`, `make audit-parquet-meta` et `make diff-brands-stratum`.
- **Cache QA `[SKIP QA STAMP]`** : Contrôler le fonctionnement atomique de `tools/check_qa.py` et `tmp/.check_qa_stamp.json` (court-circuit après `4/4 OK` sans modification suivie Git).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Remédiation directe bornée (`MODE: WRITE_COMMIT`)** : Corriger directement *in-place* les écarts détectés dans le périmètre CLI/Makefile/Time Capsule/CQRS en respectant strictement les plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`, `0 OVER`, `0 NEAR`, `1 <= count(def) <= 4` par mixin).
- **Invariants de parité & rapport** : Garantir la parité complète `Makefile` / `makefiles/*.mk` / `tools/make_help.py` / `tools/*.py`, l'intégrité `lineage_v1`, la rétrocompatibilité CQRS, le tollgate `4/4 OK` et persister le bilan structuré dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Pistes d'Exploration
1. **Parité `Makefile` / `5` Modules `makefiles/*.mk` / `make help` / CLI `tools/*.py` (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`, `[GLOBAL-ARC-35]`, `[TOOL-DEVEX-01]`, `[TOOL-DEVEX-11]`)** :
   - Auditer la parité entre `Makefile`, `makefiles/00_helpers.mk`, `makefiles/01_dag_overture.mk`, `makefiles/02_dag_infra.mk`, `makefiles/03_dag_iso.mk`, `makefiles/05_batch.mk`, `tools/make_help.py` (`make help`) et les outils CLI `tools/*.py` (transparence hôte/conteneur, exceptions taguées sur argument invalide).
   - Contrôler explicitement les cibles opérationnelles V3 & DevEx : `make om-read`, `make om-plan`, `make om-write`, `make om-lint` (`tools/om_manager.py`), `make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`, `make valhalla-restart`, `make valhalla-stop`, `make valhalla-start`, `make infra-cache-status`, `make batch-status` et le court-circuit `[SKIP QA STAMP]` (`tools/check_qa.py`, `tmp/.check_qa_stamp.json`).
2. **Complétude Autonome des Time Capsules (`[GLOBAL-ARC-4]`)** :
   - Vérifier la chaîne de gel d'artefacts pure YAML + CSV + Markdown + `lineage_manifest.json` (`schema_version='lineage_v1'`) via `core/utils/time_capsule/capsule_artifact_freezer.py`, `core/utils/time_capsule/capsule_csv_consolidator.py`, `core/utils/time_capsule/capsule_lineage.py` et `tools/generate_docs.py` (`make doc run=<RUN_ID>`), bien distincte des outils visuels dédiés (`make capsule-audit`, `make capsule-widget`, `make metrics-chart`).
3. **Stabilité du Contrat CQRS (`[GLOBAL-ARC-34]`)** :
   - Vérifier la rétrocompatibilité de l'arborescence Parquet, du tri Z-Order et de la surface publique de `core/logic_wide_query.py` (`WideTableQueryEngine`) avec `geo-etl-qa`.

## Validation
- `python tools/sync_headers.py && make tree && make budget && make audit-dead-refs && make check-q`
- Rejeu iso-périmètre conditionnel au code pipeline (`Delta_Rows = +0` via `make capsule-inspect run=<new_run_id> compare=<ref_run_id>`) et persistance du rapport dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection `make capsule-inspect` en phase `inv`, remédiation directe bornée en phase `run`, puis rejeu iso-périmètre (`make iso-activate stages="0-100" release=RELEASE dataset=DATASET toi=TOI && make etl` + `make capsule-inspect run=<new_run_id> compare=<ref_run_id>`, `Delta_Rows = +0`, `[GLOBAL-ARC-35]`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) est modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->
