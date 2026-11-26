# docs/missions/001_fix_hygiene_dette_technique_et_fractales.md
# Mission 01 [WRITE_COMMIT] — Audit d'Hygiène, Dette Technique, Fail-Fast INI & Relief Fractal
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, correction directe des écarts en phase `run`, puis rejeu iso-périmètre (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`, `[GLOBAL-ARC-35]`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Contexte & Objectif
Effectuer une passe périodique d'assainissement sur l'ensemble du code source (`main.py`, `config/`, `core/`, `executors/`, `tools/`, `tests/`) afin d'éliminer toute dette technique, valeur de repli silencieuse, code mort, duplication ou approche du seuil d'alerte fractal (`NEAR >= 85%`), sans jamais fusionner de micro-fichiers existants (`ORGANIC_IN_PLACE_GROWTH_NO_MERGE`).

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe complète dès l'ouverture de session et exécuter `make budget` pour localiser immédiatement les compteurs `[NL/MAXL | def=N/MAX]`.
- **`PRIMARY_KEY_ID_NOMENCLATURE`** : Désigner chaque étape du DAG exclusivement par son `stage_id` immuable (interdiction absolue de `idx`, `alias_XX__*` ou `step_X`).
- **`[GLOBAL-ARC-25]` & `[GLOBAL-ARC-27]`** : Interdiction absolue de `config.get('clé', 'defaut')`, des commentaires en ligne dans `config/ini/*.ini` et des exceptions non taguées ou `raise` nus.

## Périmètre d'Inspection & Actions
1. **Zéro Valeur par Défaut Cachée & Conformité INI (`[GLOBAL-ARC-14]` / `[GLOBAL-ARC-25]`)** :
   - Inspecter `main.py`, `config/`, `core/`, `executors/` et `tools/` (en croisant avec `FORBIDDEN_DEFAULT_SIGNATURES` dans `tools/mixins/audit_workspace/mixin_exception_sig_auditor.py`) pour traquer tout contournement de configuration : `if "k" in config else <default>`, `getattr(..., <default>)`, `os.environ.get(...)` non autorisé ou arguments par défaut cachant une clé `.ini` dans les constructeurs et méthodes métier.
   - Rapatrier toute constante ou seuil implicite dans le fichier `config/ini/<stage_id>.ini` ou les INI globaux (`00_global.ini`, `01_global_routing_cube.ini`, `02_crossborder_perimeters.ini`) avec un commentaire descriptif `; [TAG]` sur la ligne précédente (zéro commentaire en ligne), déclarer la clé dans `docs/v${VERSION}/yaml/pipeline/<stage_id>.yaml` (`ini_keys`), imposer l'accès direct `config["<stage_id>.<clé>"]` et vérifier l'hygiène `OM 121` (zéro clé statique `toi_*` dans les `.ini` — SSOT unique `perimeters_toi_cfg.csv`, zéro clé INI morte héritée des dossiers GTFS/OSM purgés au profit de `datalake_base_dir`, convention `<stem>_csv` sur toutes les clés `*_cfg_csv`).
2. **Élimination du Code Mort, des Imports Orphelins & des Fichiers Résiduels (`[GLOBAL-ARC-31]`)** :
   - Croiser la carte symbolique AST `tmp/repo_tree.txt`, `tools/audit_workspace.py` (`collect_ast_unused_imports_issues`, `collect_stray_files`) et `mypy` pour identifier et supprimer les fonctions, méthodes, constantes, imports ou fichiers orphelins jamais appelés.
   - Vérifier que les façades `core/utils/utils_*.py` conservent exactement `0 def` et que chaque micro-module `core/utils/<pkg>/*.py` ou mixin `*/mixins/**/*.py` respecte `1 <= count(def) <= 4` sans `def` imbriqué.
3. **Factorisation In-Place des Poches de Duplication** :
   - Identifier les séquences répétées dans `executors/exec_*.py`, `core/logic_*.py` et `core/mixins/` et les factoriser *in-place* dans `BaseExecutor`, `BaseProcessor`, `BaseMapReduceProcessor` ou les mixins orthogonaux existants (sans fusionner de micro-fichiers ni créer de sous-package hors `EXPECTED_MIXIN_SUBDIRS`).
4. **Relief Fractal Préventif à Iso-Sémantique (`make budget`, `NEAR >= 85%`)** :
   - Exécuter `make audit-fractal all=1` (`AuditFractalTool`) pour lister tous les fichiers en zone `NEAR >= 85%` (ou `delta >= -10`) :
     - `PROD` : maintenir `<= 297/350L` ;
     - `SQL` : maintenir `<= 101/120L` (compaction *in-place* des requêtes `core/sql/<stage_id>/*.sql` à iso-sémantique, **sans jamais renommer ni découper** les fichiers `.sql` existants référencés par les processeurs, les tests ou `tools/sql_probe.py`) ;
     - `TOOL` et `TEST` : maintenir `<= 212/250L` ;
     - `INI` : maintenir `<= 118/140L` ;
     - `YAML_SPEC` : maintenir `<= 38/45L`.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` jusqu'à obtenir **`4/4 OK`** (`1. WORKSPACE`, `2. FRACTAL`, `3. MYPY`, `4. PYTEST`) et **`Total OVER: 0 | NEAR >= 85%: 0`**.
2. Si au moins un fichier `core/sql/**/*.sql` ou `core/udfs/*.py` a été compacté, valider les plans d'exécution via `make sql-probe` (`[META-DRY-BENCHMARK]`).
3. Si le code d'exécution du pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié, rejouer chaque triplet `(release, dataset, toi)` de `target_runs` via `make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` suivi de `make capsule-inspect run=<new_run> compare=<ref_run>` (`Delta_Rows = +0`, ou repli `toi=uccle_churchill dataset=uccle_churchill` si `target_runs` est vide).
4. Rédiger le rapport complet dans `${STEP_DIR}/final_report.md` (avec en-tête 1 ligne `<!-- ${STEP_DIR}/final_report.md -->`).
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
