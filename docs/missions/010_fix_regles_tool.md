# docs/missions/010_fix_regles_tool.md
# Mission 10 [WRITE_COMMIT] — Audit & Remédiation des Règles d'Outillage (`TOOL-*`)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, puis rejeu iso-périmètre conditionnel au code pipeline (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` et comparaison `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) en phase `run` (saut ETL autorisé si seul `tools/`/`tests/`/`docs/` est modifié ; repli `uccle_churchill` si `target_runs` est vide).
<!-- <<< [TARGET_RUNS_END] -->

## Contexte & Objectif
Auditer l'ensemble des spécifications d'outillage CLI, d'audit continu et d'automatisation DevEx (`docs/v${VERSION}/yaml/specs/tool/TOOL_*.yaml` : `TOOL-AUDIT-00`, `TOOL-DEVEX-01` à `TOOL-DEVEX-08`), vérifier leur alignement exact avec `core/audit/*.py`, `tools/*.py`, `tools/mixins/**/*.py`, `makefiles/*.mk` et `tests/tool/**`, et corriger toute divergence fonctionnelle ou documentaire.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et exécuter `make budget` pour maintenir chaque fichier `tools/**/*.py` et `tests/tool/**/*.py` sous `< 212/250L` (`0 NEAR >= 85%`).
- **`MIXIN_AST_ORTHOGONALITY_AND_NESTED_DEF`** : Dans `tools/mixins/**/*.py`, chaque fichier `mixin_*.py` doit contenir exactement `1` classe `*Mixin` avec **`0` classe de base**, **`0` attribut `: Callable`** (utiliser `cls: Any`), `0` fonction libre top-level et `1 <= count(def) <= 4` sans `def` imbriqué.
- **`EXPECTED_MIXIN_SUBDIRS_AND_DAG_ID`** : Tout sous-package de `tools/mixins/<cible>` doit figurer dans `EXPECTED_MIXIN_SUBDIRS` (`tools/mixins/audit_workspace/mixin_stray_scanner.py`) avec un `__init__.py` à en-tête 1 ligne.

## Périmètre d'Inspection & Actions
1. **Audit Continu Dual-File Pure-ASCII (`[TOOL-AUDIT-00]` / `core/audit/utils_audit_*.py`)** :
   - Vérifier que `generate_txt_audit_step()` (`core/audit/utils_audit_txt.py` et `utils_audit_formatting.py`) génère en streaming `O(1)` les paires `audit_schema_<stage_id>.txt` et `audit_samples_<stage_id>.txt`, hydrate correctement les `STRUCT[]` clairsemés (plafond 5 items + ligne de synthèse) et respecte les seuils de `config/ini/00_global.ini`.
2. **Orchestrateurs DevEx, QA Viewer & Data Lake CLI (`[TOOL-DEVEX-01]`, `[TOOL-DEVEX-02]`, `[TOOL-DEVEX-03]`, `[TOOL-DEVEX-05]`)** :
   - Vérifier `tools/toggle_aliases.py` (`make etl-activate stages=...` et garde symétrique d'inclusion spatiale `toi + halo <= dataset + halo` `[TOOL-DEVEX-05]`), `make export-validate` (`ExportValidateTool`), `tools/check_qa.py`, `tools/qa_viewer.py`, `tools/build_datalake.py` (`make datalake-build` / `make datalake-status`), `tools/overture_admin.py` (`make overture-*`), `tools/toi_country_selector.py` (`make toi-select` / `make check-footprint`), `tools/fetch_overture.py`, `tools/audit_overture.py`, ainsi que le retrait de `.PHONY`/`make help` des `7` wrappers dépréciés et `4` cibles à underscore (`OM 120` ; note : `tools/run_patches.py` et `tools/mixins/night_auditor/` ont été purgés dans `LEGACY_FILES_TO_ELIMINATE`).
3. **Automatisation AGY PTY/Batch, Carte AST & Forensique Time Capsule / SQL Probe (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-06]`, `[TOOL-DEVEX-07]`, `[TOOL-DEVEX-08]`)** :
   - Vérifier l'alignement complet de `TOOL_DEVEX_04.yaml`, `TOOL_DEVEX_06.yaml`, `TOOL_DEVEX_07.yaml` et `TOOL_DEVEX_08.yaml` avec `tools/export_codebase.py`, `tools/agy_run.py`, `tools/batch_scheduler.py`, `tools/inspect_capsule.py`, `tools/sql_probe.py`, `tools/impact_graph.py`, `tools/schema_probe.py` et `make audit-fractal` / `make budget` (`AuditFractalTool`).
   - Vérifier que chaque fichier de `tests/tool/{batch_scheduler,continuous_audit,devex_cli,overture_fetch}/test_*.py` est référencé dans le `test_binding` de sa spécification `TOOL_*.yaml` et teste les cas d'erreur `Fail-Fast`.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Rédiger le rapport complet dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
