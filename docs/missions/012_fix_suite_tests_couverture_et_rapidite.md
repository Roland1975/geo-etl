# docs/missions/012_fix_suite_tests_couverture_et_rapidite.md
# Mission 12 [WRITE_COMMIT] — Audit de la Suite `pytest`, Isolation Hermétique, Anti-Blind Mocks & Vélocité
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, correction directe des écarts en phase `run`, puis rejeu iso-périmètre (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Garantir que la suite de tests (`tests/{global_arc,reg,tool}/**`) soit simultanément **hermétique** (chaque test passe aussi bien exécuté seul qu'en suite complète), **hautement discriminante** (aucun test superficiel ou mock aveugle), **conforme à l'architecture fractale** et **rapide** lors des tollgates `make check-q`.

## Invariants & Critères de Succès
- **Hermétisme & déterminisme absolus** : Aucune dépendance à l'ordre d'exécution entre fichiers de test, zéro écriture dans les répertoires réels du dépôt (`data/`, `config/`, `override/`, `tmp/` — usage exclusif de `tmp_path` et isolation hermétique batch `GEO_ETL_BATCH_ROOT` / `_isolated_batch_env`), et zéro appel réseau réel.
- **Anti-Blind Mocks & Architecture Fractale (`[GLOBAL-ARC-28]`, `[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`)** : Zéro `CREATE TABLE` ou `COPY` SQL brut dans `tests/**/*.py` (usage exclusif des builders adossés aux contrats SSOT), exactement `1` `def test_*` par fichier dans un sous-package thématique, `tests/conftest.py <= 60L` et chaque fichier de test `<= 212/250L` (`0 NEAR >= 85%`).
- **Discriminance & rapidité** : Chaque test valide des invariants métier/structurels précis (valeurs, géométries métriques paramétriques `metric_crs` `EPSG:3812` / `EPSG:3035` `[GLOBAL-ARC-10]`, tris, exceptions taguées) sans ralentir inutilement `make check-q` ni la boucle rapide `make check-fast`.

## Pistes d'Exploration (phase `inv`)
- **Audit récurrent d'indépendance d'ordre & d'isolation** : Vérifier l'indépendance stricte vis-à-vis de l'ordre d'exécution sur tous les tests à état partagé (télémétrie et batch : `test_TOOL_DEVEX_06`, `test_TOOL_DEVEX_04_*`, `test_TOOL_DEVEX_07_*`, `reset_telemetry_singletons`, garde-fou `collect_unisolated_batch_make_calls`) et mesurer l'efficacité de `make check-fast`.
- Profiler la suite via `pytest -p no:sugar -q --durations=15 tests/` pour optimiser les fixtures les plus lentes et renforcer *in-place* les tests aux assertions trop permissives.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), complété par une exécution isolée des tests à état partagé (`test_TOOL_DEVEX_06`, `test_TOOL_DEVEX_04_*`, `test_TOOL_DEVEX_07_*`), validation `make check-fast` et rapport avec profilage `--durations=15` avant/après dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
