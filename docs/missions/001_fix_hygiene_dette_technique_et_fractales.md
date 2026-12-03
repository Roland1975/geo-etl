# docs/missions/001_fix_hygiene_dette_technique_et_fractales.md
# Mission 001 [READ_ONLY_PLAN] — Hygiène, Dette Technique, Fail-Fast INI & Relief Fractal
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Diagnostiquer périodiquement sur l'ensemble du code (`main.py`, `config/`, `core/`, `executors/`, `tools/`, `tests/`) la dette technique, les valeurs par défaut cachées, la non-conformité INI, le code mort/dupliqué et les fichiers en zone d'alerte fractale (`NEAR >= 85%`), afin de planifier des lots atomiques de remédiation *in-place* sans fusion de micro-fichiers (`ORGANIC_IN_PLACE_GROWTH_NO_MERGE`).
- **Frontières explicites** : Distinct de `003_fix_alignement_ssot_ast_et_cfg.md` (bijection 7 couches SSOT, schémas/FK CSV et fidélité `tmp/repo_tree.txt`) et de `012_fix_suite_tests_couverture_et_rapidite.md` (hermétisme, discriminance et vélocité de la suite `pytest`).

## Axes d'Exploration Dynamiques (SSOT)
1. **Zéro Valeur par Défaut Cachée & Conformité INI (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`)** :
   - Croiser `main.py`, `config/`, `core/`, `executors/` et `tools/` avec `FORBIDDEN_DEFAULT_SIGNATURES` (`tools/mixins/audit_workspace/mixin_exception_sig_auditor.py`) pour détecter tout `config.get(..., default)`, `if "k" in config else ...`, `getattr(..., default)`, `os.environ.get(...)` non autorisé, argument par défaut masquant une clé `.ini`, commentaire en ligne INI ou exception non taguée.
   - Auditer les fichiers INI canoniques (`config/ini/global_dags.ini`, `config/ini/global_routing_cube.ini`, `config/ini/global_crossborder_perimeters.ini`, `config/ini/perimeters_toi.ini`, `config/ini/*_dag.ini`, `config/ini/<dag>_<stage_id>.ini`) : zéro clé statique `toi_*` (SSOT unique `config/csv/perimeters_toi_cfg.csv`), convention `<stem>_csv`, accès direct `config["<stage_id>.<clé>"]` et alignement `ini_keys` dans `docs/v${VERSION}/yaml/pipeline/*.yaml`.
2. **Code Mort, Imports Orphelins & Hygiène Structurelle (`[GLOBAL-ARC-31]`)** :
   - Exploiter `tmp/repo_tree.txt`, `make impact`, `tools/audit_workspace.py` (`collect_ast_unused_imports_issues`, `collect_stray_files`) et `mypy` pour recenser symboles, imports ou fichiers orphelins.
   - Contrôler que les façades `core/utils/utils_*.py` conservent exactement `0 def`, que les mixins et micro-modules `core/utils/<pkg>/*.py` respectent `1 <= count(def) <= 4` sans `def` imbriqué, et que tout sous-package figure dans `EXPECTED_MIXIN_SUBDIRS`.
3. **Factorisation In-Place & Relief Fractal Préventif (`[META-BUDGET-PREFLIGHT]`)** :
   - Repérer les duplications factorisables *in-place* dans `BaseExecutor`, `BaseProcessor`, `BaseMapReduceProcessor` ou les mixins orthogonaux existants (sans fusion de micro-fichiers).
   - Exécuter `make audit-fractal all=1` et `make budget` en résolvant dynamiquement tous les plafonds depuis `config/ini/global_dags.ini` (`[fractal_limits]`) pour planifier la compaction *in-place* des fichiers `OVER` ou `NEAR >= 85%` (notamment `.sql` sans renommage ni découpage, objectif `0 OVER`, `0 NEAR`).

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, désignation exclusive des étapes par leur `stage_id` (`PRIMARY_KEY_ID_NOMENCLATURE`).
- **Rapport & Manifeste** : Persister le diagnostic chiffré dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques (`1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
