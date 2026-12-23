# docs/missions/001_plan_medium_hygiene_ast_et_fractales.md
# Mission 001 [READ_ONLY_PLAN] — Audit Hygiène AST, Plafonds Fractals & Dette Technique
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : maintenir la conformité AST et fractale `[BUILDER-ARCH-01]` (`PROD<=350L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L`, mixins `1..4 def`, `0 config.get()`, `0 raise` nu, exceptions taguées `[BUILDER-*]`, en-têtes 1 ligne) et l'étanchéité monorepo `[GLOBAL-ARC-31]`.

## Faits & Mesures
- Source de vérité structurelle : `/app/tmp/repo_tree.txt`, `meta_prompt.yaml`, `AGENTS.md`, `config/agent_harness_contract.yaml` et `tests/test_BUILDER_ARCH_01_isolation_and_ast_guards.py`.
- Sécurité & isolation : `0` commande `git`, `0` accès AWS (`0` `aws-cli`, `0` `~/.aws`), lecture `:ro` exclusive du couple amont `(v1.03, b747-lot320.5)`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant les remédiations d'hygiène AST/fractales en sous-lots `WRITE_COMMIT` atomiques (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par sous-lot).
- Invariants de cadrage : respect absolu de `HANDS_OFF_INI` (`config/ini/portal_build.ini`), bilinguisme strict (`100 % EN` pour code/configs/Makefiles/tests), `0` import cross-périmètre (`executors`, `geo_etl`, `modules.*`, `boto3`, `pyarrow`, `duckdb`), `0` mutation `sys.path`.

## Pistes d'Exploration
- Fichiers candidats : `config/**/*.py`, `core/**/*.py`, `tools/**/*.py`, `tests/**/*.py`, `Makefile`, `makefiles/*.mk`, `docs/ssot/yaml/specs/*.yaml`.
- Commandes lecture seule : `make help`, `make check-q`, lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, vérification `make check-q` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
