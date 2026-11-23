# docs/missions/12_audit_suite_tests_couverture_et_rapidite.md
# Mission 12 [READ_ONLY] — Audit de la Suite `pytest`, Isolation Hermétique, Anti-Blind Mocks & Vélocité
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection en **lecture seule** (`make capsule-inspect run=<ref_run>`, `make schema-probe`, `make impact`) en phases `inv` et `run` (`0` mutation de fichier suivi dans Git, rejeu `make etl` sauté légitimement).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Garantir que la suite de tests (`tests/{global_arc,reg,tool}/**`) soit simultanément **hermétique** (chaque test passe aussi bien exécuté seul qu'en suite complète), **hautement discriminante** (aucun test superficiel ou mock aveugle), **conforme à l'architecture fractale** et **rapide** lors des tollgates `make check-q`.

## Invariants & Critères de Succès
- **Hermétisme & déterminisme absolus** : Aucune dépendance à l'ordre d'exécution entre fichiers de test, zéro écriture dans les répertoires réels du dépôt (`data/`, `config/`, `override/`, `tmp/` — usage exclusif de `tmp_path`), et zéro appel réseau réel.
- **Anti-Blind Mocks & Architecture Fractale (`[GLOBAL-ARC-28]`, `[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`)** : Zéro `CREATE TABLE` ou `COPY` SQL brut dans `tests/**/*.py` (usage exclusif des builders adossés aux contrats SSOT), exactement `1` `def test_*` par fichier dans un sous-package thématique, `tests/conftest.py <= 60L` et chaque fichier de test `<= 212/250L` (`0 NEAR >= 85%`).
- **Discriminance & rapidité** : Chaque test valide des invariants métier/structurels précis (valeurs, géométries `EPSG:3812`, tris, exceptions taguées) sans ralentir inutilement `make check-q`.

## Pistes d'Exploration (phase `inv`)
- **Piste prioritaire confirmée** : Investiguer et corriger la dépendance d'ordre préexistante observée sur `test_TOOL_DEVEX_06` (qui échoue avec `len(events) == 0` lorsqu'il est lancé isolément mais passe dans la suite complète `make check-q`), et vérifier s'il existe d'autres tests sensibles à l'ordre d'exécution.
- Profiler la suite via `pytest -p no:sugar -q --durations=15 tests/` pour optimiser les fixtures les plus lentes et renforcer *in-place* les tests aux assertions trop permissives.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), complété par une exécution isolée des tests corrigés (dont `test_TOOL_DEVEX_06`) et le rapport avec profilage `--durations=15` avant/après dans `${STEP_DIR}/final_report.md`.
- **`MODE: READ_ONLY` (Audit pur en lecture seule)** : Ne modifier, créer ou supprimer aucun fichier suivi dans Git ni aucune donnée sous `data/` (`0` commit attendu) ; sauter le rejeu `make etl` et formuler les corrections proposées sous forme de spécifications d'OM atomiques (`50`–`99`) dans `${STEP_DIR}/final_report.md` (en-tête 1 ligne `<!-- ${STEP_DIR}/final_report.md -->`).
