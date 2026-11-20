# docs/missions/12_audit_suite_tests_couverture_et_rapidite.md
# VERSION ID: 01
# Demande Récurrente 12 — Audit de la Suite `pytest`, Conformité Anti-Blind Mocks, Qualité des Assertions & Temps d'Exécution

## Contexte & Objectif
Maintenir une suite de tests `tests/{global_arc,reg,tool}/**/*.py` rapide, 100 % déterministe, strictement isolée et hautement discriminante : éliminer tout test superficiel ou tautologique, vérifier le respect absolu du contrat Anti-Blind Mocks (`[GLOBAL-ARC-28]`) et de l'architecture fractale (`1` seule méthode `def test_*` par fichier dans une classe `Test*` héritant de `BaseGeoETLTest` ou `BaseValhallaTest`, `TEST <= 212/250L`), et optimiser le temps d'exécution global de `make check-q`.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et exécuter `make budget` pour vérifier que `tests/conftest.py <= 60L` et que tous les fichiers `tests/**/*.py` restent sous `< 212/250L` (`0 NEAR >= 85%`).
- **`[GLOBAL-ARC-28]` (Anti-Blind Mocks)** : Interdiction formelle d'utiliser `CREATE [TEMP] TABLE` ou `COPY (SELECT ...) TO` en SQL brut dans `tests/**/*.py`. Tous les jeux de données de test doivent être instanciés via `self.given_table(...)`, `self.given_master_table(...)`, `self.given_parquet(...)` ou `ContractMockBuilder.create_table(...)` adossés aux contrats SSOT `ParquetContractValidator`.
- **`[GLOBAL-ARC-30]` & `[GLOBAL-ARC-31]`** : Chaque fichier `tests/<cat>/<subpkg>/test_*.py` doit résider dans un sous-package thématique (zéro `test_*.py` à plat dans `tests/`, `tests/global_arc/`, `tests/reg/` ou `tests/tool/`), contenir exactement `1` `def test_*`, et figurer dans le champ `test_binding` d'au moins une spécification `docs/v${VERSION}/yaml/specs/**/*.yaml`.

## Périmètre d'Inspection & Actions
1. **Audit de Discriminance & Densité d'Assertions (`tests/{global_arc,reg,tool}/**`)** :
   - Inspecter les fichiers `test_*.py` et leurs mixins `mixin_*.py` pour repérer tout test trop permissif (ex. simple vérification qu'une fonction ne lève pas d'exception sans vérifier le contenu, les colonnes, le tri Z-Order ni les valeurs calculées).
   - Renforcer *in-place* les assertions métier via les helpers de `GeoETLAssertionsMixin` (`self.assert_count`, `self.assert_survives`, `self.assert_eliminated`) et des vérifications explicites sur les valeurs numériques, géométriques (`EPSG:3812`) et de rapports d'audit.
2. **Audit d'Isolation & Déterminisme (`tmp_path`, Mocks HTTP Valhalla)** :
   - Vérifier qu'aucun test n'écrit ni ne modifie d'artefact dans `data/`, `config/`, `override/` ou `tmp/` du dépôt réel (utilisation exclusive du `tmp_path` pytest et de `build_test_override_ini`).
   - Vérifier que tous les tests du sous-DAG Valhalla utilisent `BaseValhallaTest` / `ValhallaMockFactory` sans effectuer d'appel réseau réel.
3. **Profilage des Temps d'Exécution & Optimisation de `make check-q`** :
   - Exécuter `pytest -p no:sugar -q --durations=15 tests/` pour identifier les 15 tests les plus lents.
   - Optimiser les fixtures ou tailles d'échantillons synthétiques des tests lents sans réduire leur couverture fonctionnelle ni la rigueur de leurs assertions.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Rédiger le rapport complet (incluant le profilage `--durations=15` avant/après et la liste des tests renforcés) dans `tmp/audit_report_<om_slug>.md`.
