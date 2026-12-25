# docs/missions/003_plan_medium_synchronisation_ssot_et_specs.md
# Mission 003 [READ_ONLY_PLAN] — Synchronisation Matrice SSOT BUILDER-* & Gouvernance Locale
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : maintenir la synchronisation exacte entre la matrice SSOT interne `docs/ssot/yaml/specs/BUILDER_*.yaml`, les tags `[BUILDER-*]` dans le code/configs/Makefiles, les `test_binding` vers `tests/test_BUILDER_*.py`, les documents de gouvernance (`AGENTS.md`, `meta_prompt.yaml`, `config/agent_harness_contract.yaml`), ainsi que la fraîcheur de `README.md` et des `3` guides opérateur en `snake_case` (`docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`).

## Faits & Mesures
- Matrice SSOT interne : `docs/ssot/yaml/specs/00_document.yaml` et `5` spécifications `docs/ssot/yaml/specs/BUILDER_*.yaml` (`BUILDER_{ARCH_01,SITE_02,BUILD_03,PUB_04,DEVEX_01}.yaml`, `<= 45 L` chacune), en bijection exacte avec les tags `[BUILDER-*]` et les `6` suites `tests/test_BUILDER_*.py`.
- Documentation opérateur & renvois OM : `README.md` et les `3` guides `snake_case` (`docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`), règle `.gitignore` (`!docs/guides/*.md`) et verrou regex `^[a-z][a-z0-9_]*\.md$` (`0` référence résiduelle aux anciens noms de guides en majuscules) ; articulation avec l'OM `001` (synchro pre-flight générique avec `om_targets`) et l'OM `005` (hygiène AST/fractales `near=0, over=0`).
- Couple amont scellé de référence (`:ro`) : `(v1.03.01, b775-lot327.2)` ; `11` cibles Makefile autonomes (`makefiles/{00_helpers,01_build,02_publish}.mk`) alignées avec `meta_prompt.yaml` ; étanchéité : `0` commande `git`, `0` accès AWS, `0` outil `geo-etl`, lecture `/app/tmp/repo_tree.txt`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant les mises à jour SSOT et gouvernance en sous-lots `WRITE_COMMIT` atomiques (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par sous-lot).
- Invariants de cadrage : bijection exacte `5` specs `docs/ssot/yaml/specs/BUILDER_*.yaml` (`<= 45 L`) <-> tags `[BUILDER-*]` <-> `6` suites `tests/test_BUILDER_*.py` (`0` spec orpheline, `0` tag orphelin, `0` test orphelin), parité du couple amont scellé `(v1.03.01, b775-lot327.2)` et alignement des `11` cibles Makefile autonomes (`makefiles/{00_helpers,01_build,02_publish}.mk`) avec `meta_prompt.yaml`, fraîcheur et parité de `README.md` et des `3` guides opérateur en `snake_case` (`docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`, règle `.gitignore` `!docs/guides/*.md`, verrou regex `^[a-z][a-z0-9_]*\.md$`, `0` référence résiduelle aux anciens noms de guides en majuscules), cohérence des renvois vers l'OM `001` (`om_targets`) et l'OM `005` (`near=0, over=0`), budgets `AGENTS.md <= 3 600 B`, `meta_prompt.yaml <= 135 L / <= 2 600 B` et `config/agent_harness_contract.yaml <= 2 400 B`, `0` modification de `docs/ssot/prompt_initio.txt`.

## Pistes d'Exploration
- Fichiers candidats : `docs/ssot/yaml/specs/*.yaml`, `AGENTS.md`, `meta_prompt.yaml`, `config/agent_harness_contract.yaml`, `README.md`, `docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`, `.gitignore`, `Makefile`, `makefiles/*.mk`, `tests/devex_contract_helpers.py`, `tests/test_BUILDER_ARCH_01_isolation_and_ast_guards.py`, `tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py`.
- Commandes lecture seule : `make help`, `make check-q`, lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, vérification `make check-q` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
