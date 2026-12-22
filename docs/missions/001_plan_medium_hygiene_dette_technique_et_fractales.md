# docs/missions/001_plan_medium_hygiene_dette_technique_et_fractales.md
# Mission 001 [READ_ONLY_PLAN] — Hygiène, Dette Technique, Fail-Fast INI & Relief Fractal
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Passe **hebdomadaire de soustraction à bilan net négatif** (`delta_lines < 0` ou `delta_symbols < 0` à iso-périmètre ; si `0` cible légitime, constat chiffré de stabilité sans refactoring cosmétique) diagnostiquant sur l'ensemble du code (`main.py`, `config/`, `core/`, `executors/`, `tools/`, `tests/`) la dette technique, les valeurs par défaut cachées, la non-conformité INI, le code mort/dupliqué, les ré-exports morts et les fichiers en zone d'alerte fractale (`NEAR >= 85%`), afin de planifier des sous-lots atomiques de remédiation *in-place* sans fusion de micro-fichiers (`ORGANIC_IN_PLACE_GROWTH_NO_MERGE`).
- **Socle Multi-DAG vérifié** : `4` DAGs / `29` étapes actives (`7` `iso` dans `config/ini/global_dags.ini`, `9` `infra` dont `40/45/50/55` dans `config/ini/infra_dag.ini`, `9` `overture` dont `48/50/58/60` dans `config/ini/overture_dag.ini`, `4` `exports` `10/20/30/40` dans `config/ini/exports_dag.ini`), `28` CSV SSOT, `29` contrats Parquet, `6` modules `makefiles/*.mk` et `91` specs (`REG-EXP-01..04`, `TOOL-DEVEX-12..17`).
- **Frontières explicites** : Distinct de `003_plan_medium_alignement_ssot_ast_et_cfg.md` (bijection 7 couches SSOT, schémas/FK CSV et fidélité `tmp/repo_tree.txt`) et de `015_plan_medium_suite_tests_couverture_et_rapidite.md` (hermétisme, discriminance et vélocité de la suite `pytest`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-fractal all=1 && make audit-workspace && make audit-dead-refs && wc -c AGENTS.md meta_prompt.yaml config/agent_harness_contract.yaml tmp/repo_tree.txt` (`tools/audit_dead_refs.py` complet : `DEAD_PY_DEF`, `DEAD_INI_KEY`, `DEAD_CSV_ROW`, `DEAD_SQL_REL`, `[DEAD_REEXPORT]`).
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative, ex. `TEST>=255L`) ; façades `core/utils/utils_*.py` à `def=0/0` et mixins / sous-modules `core/utils/` à `1 <= count(def) <= 4` sans `def` imbriqué.
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir un fichier source que s'il est `OVER`, `NEAR`, `>= 82%` du plafond ou signalé par `make audit-workspace` / `strict_dead > 0` (résolution d'impact via `make impact` multi-cibles) ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, désignation exclusive des étapes par leur `stage_id` (`PRIMARY_KEY_ID_NOMENCLATURE`).
- **Livrable** : le diagnostic chiffré (bilan net négatif `delta_lines < 0` ou `delta_symbols < 0`, ou constat chiffré de stabilité) dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le sous-lot s'il touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Zéro Valeur par Défaut Cachée & Conformité INI (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`)** :
   - Croiser `main.py`, `config/`, `core/`, `executors/` et `tools/` avec `FORBIDDEN_DEFAULT_SIGNATURES` (`tools/mixins/audit_workspace/mixin_exception_sig_auditor.py`) pour détecter tout `config.get(..., default)`, `if "k" in config else ...`, `getattr(..., default)`, `os.environ.get(...)` non autorisé, argument par défaut masquant une clé `.ini`, commentaire inline INI ou exception non taguée.
   - Auditer les fichiers INI canoniques (`config/ini/global_dags.ini`, `config/ini/global_routing_cube.ini`, `config/ini/global_crossborder_perimeters.ini`, `config/ini/perimeters_toi.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `config/ini/exports_dag.ini`, `config/ini/<dag>_<stage_id>.ini`) : zéro clé statique `toi_*` (SSOT `config/csv/perimeters_toi_cfg.csv`), convention `*_csv`, accès strict `config["<stage_id>.key"]`, alignement `ini_keys` dans `docs/ssot/yaml/pipeline/*.yaml` et contrôle systématique `0` Run ID horodaté figé (`collect_ini_hygiene_issues()` / `_HARDCODED_RUN_ID_RE`, `pin:baseline_benelux_fr_de`, sous contrainte stricte `HANDS_OFF_INI`).
2. **Code Mort, Références Mortes (`[TOOL-DEVEX-11]`) & Hygiène Structurelle (`[GLOBAL-ARC-31]`)** :
   - Exploiter `make audit-dead-refs` (mode complet), `tmp/repo_tree.txt`, `make impact`, `tools/audit_workspace.py` (`collect_ast_unused_imports_issues`, `collect_stray_files`) et `mypy` sur les `4` DAGs / `29` étapes pour recenser symboles, clés, imports, ré-exports `__all__` / façades `core/utils/utils_*.py` (`[DEAD_REEXPORT]`) ou fichiers orphelins.
   - Contrôler les `10` allowlists `GLOBAL-ARC-31` vides (`frozenset()`), `_MAX_TOOLS_IN_CORE_SCC == 0`, la partition exhaustive `tools/*.py`, les cliquets `config/audit_rules.yaml` (`deprecated_wrappers <= 7`, `tests_only_contract_defs <= 5`), les façades `core/utils/utils_*.py` (`def=0/0`), les mixins (`1 <= count(def) <= 4` sans `def` imbriqué) et `EXPECTED_MIXIN_SUBDIRS`.
3. **Factorisation In-Place & Relief Fractal Préventif (`[META-BUDGET-PREFLIGHT]`)** :
   - Repérer les duplications factorisables *in-place* dans `BaseExecutor`, `BaseProcessor`, `BaseMapReduceProcessor` ou les mixins orthogonaux existants (sans fusion de micro-fichiers).
   - Exploiter `make audit-fractal all=1` et `make budget` pour planifier la compaction *in-place* des fichiers `OVER`, `NEAR` ou `>= 82%` (sans renommage ni découpage des `.sql`, cible `0 OVER`, `NEAR >= 85%` vigie informative).
4. **Anti-Doublons Bootstrap, `tmp/repo_tree.txt` & Vigie `YAML_SPEC` (`[TOOL-DEVEX-17]`)** :
   - Auditer l'absence de doublons entre `AGENTS.md` (`<= 8 000 B`), `meta_prompt.yaml` (`<= 135 L` / `<= 14 000 B`, garde dur `20 000 B`), `config/agent_harness_contract.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_17.yaml` et `make help`.
   - Vérifier la marge de `tmp/repo_tree.txt` (`<= 1 380 L` / `<= 192 000 B`, `< 36 KB`/tranche `200 L`) et la vigie `YAML_SPEC <= 24 KB` sur les `91` specs (`TOOL-DEVEX-12..17`).

## Validation
- `git status --short && make budget && make audit-dead-refs && wc -c AGENTS.md meta_prompt.yaml config/agent_harness_contract.yaml tmp/repo_tree.txt`
- Vérifier la présence du diagnostic chiffré, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
