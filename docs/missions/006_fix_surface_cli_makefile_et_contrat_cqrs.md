# docs/missions/006_fix_surface_cli_makefile_et_contrat_cqrs.md
# Mission 006 [WRITE_COMMIT] — Surface CLI (`Makefile`, `tools/`), Time Capsules & Contrat CQRS
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: final_report.md -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection `make capsule-inspect` en phase `inv`, remédiation directe bornée en phase `run`, puis rejeu iso-périmètre (`make iso-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`, `[GLOBAL-ARC-35]`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) est modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Maintenir de façon homogène, résiliente et rétrocompatible la surface opérationnelle exposée à l'opérateur (`Makefile`, `makefiles/*.mk`, `tools/*.py`), la complétude autonome des Time Capsules (`[GLOBAL-ARC-4]`) et la stabilité du contrat analytique CQRS (`[GLOBAL-ARC-34]`) consommé par `geo-etl-qa`.
- **Frontières explicites** : Distinct de `010_fix_regles_tool.md` (audit normatif exhaustif du répertoire `docs/v${VERSION}/yaml/specs/tool/TOOL_*.yaml` et des `test_binding` `tests/tool/**`).

## Axes d'Exploration Dynamiques (SSOT)
1. **Parité `Makefile` / `makefiles/*.mk` <-> `make help` <-> CLI `tools/*.py` (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`, `[GLOBAL-ARC-35]`, `[TOOL-DEVEX-01]`)** :
   - Auditer la parité entre les cibles canoniques à tirets déclarées dans `Makefile` / `makefiles/*.mk`, `tools/make_help.py` (`make help`) et les interfaces CLI Python (`tools/*.py`), en garantissant la transparence hôte/conteneur et l'échec propre par exception taguée en cas d'argument invalide.
   - Vérifier en conditions réelles les cibles non destructives : `make help`, `make budget`, `make capsule-inspect`, `make sql-probe`, `make check-footprint`, `make infra-sources-status`, `make infra-status` et `make overture-status`.
2. **Complétude Autonome des Time Capsules (`[GLOBAL-ARC-4]`)** :
   - Vérifier la chaîne de gel d'artefacts pure YAML + CSV + Markdown + `lineage_manifest.json` (`schema_version='lineage_v1'`) via `core/utils/time_capsule/capsule_artifact_freezer.py`, `core/utils/time_capsule/capsule_csv_consolidator.py`, `core/utils/time_capsule/capsule_lineage.py` et `tools/generate_docs.py` (`make doc run=<run_dir>`), bien distincte des outils visuels dédiés (`make capsule-audit`, `make capsule-widget`, `make metrics-chart`).
3. **Stabilité du Contrat CQRS (`[GLOBAL-ARC-34]`)** :
   - Vérifier la rétrocompatibilité de l'arborescence Parquet, du tri Z-Order et de la surface publique de `core/logic_wide_query.py` (`WideTableQueryEngine`) avec `geo-etl-qa`.

## Règles de Découpage & Livrable
- **Remédiation directe bornée (`MODE: WRITE_COMMIT`)** : Corriger directement in-place les écarts détectés dans le périmètre ci-dessus en respectant les plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`, `0 OVER`, `0 NEAR`, `1 <= count(def) <= 4` par mixin).
- **Tollgate & Rapport** : Valider `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `0 OVER`, `0 NEAR`), exécuter les cibles CLI non destructives et le rejeu iso-périmètre conditionnel au code pipeline (`Delta_Rows = +0`), puis persister le rapport structuré dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).
