# docs/missions/005_plan_medium_hygiene_ast_et_fractales.md
# Mission 005 [READ_ONLY_PLAN] — Audit Hygiène AST, Plafonds Fractals & Dette Technique
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : maintenir la conformité AST et fractale `[BUILDER-ARCH-01]` (`PROD<=350L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L`, mixins `1..4 def`, `0 config.get()`, `0 raise` nu, exceptions taguées `[BUILDER-*]`, en-têtes 1 ligne), la bijection `5` specs `docs/ssot/yaml/specs/BUILDER_*.yaml` / `6` suites `tests/test_BUILDER_*.py` / `11` cibles `Makefile`, et l'étanchéité monorepo `[GLOBAL-ARC-31]`.

## Faits & Mesures
- Source de vérité structurelle : `/app/tmp/repo_tree.txt` (objectif explicite `near=0, over=0`, en complément de la vigilance `!NEAR >= 85 %` et `0 OVER`), `meta_prompt.yaml`, `AGENTS.md`, `config/agent_harness_contract.yaml`, `tests/test_BUILDER_ARCH_01_isolation_and_ast_guards.py` et les `3` helpers non-test (`tests/ast_guard_helpers.py`, `tests/devex_contract_helpers.py`, `tests/site_audit_helpers.py`).
- Sécurité & isolation : `0` commande `git`, `0` accès AWS (`0` `aws-cli`, `0` `~/.aws`), lecture `:ro` exclusive du couple amont `(v1.03.01, b775-lot327.2)`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant les remédiations d'hygiène AST/fractales en missions atomiques `WRITE_COMMIT` (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `near=0, over=0` dans `/app/tmp/repo_tree.txt`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par mission atomique).
- Invariants de cadrage : respect absolu de `HANDS_OFF_INI` (`config/ini/portal_build.ini`), bilinguisme strict (`100 % EN` pour code/configs/Makefiles/tests), `0` import cross-périmètre ou interdit (`executors`, `geo_etl`, `modules.*`, `boto3`, `botocore`, `awscli`, `pyarrow`, `fastparquet`, `duckdb`, `git`, `gitpython`), `0` mutation `sys.path`, `0` fichier `.parquet`/`.geoparquet` hors `data/`, `0` cible/sortie legacy hors périmètre, contrôle des `3` helpers non-test (`tests/ast_guard_helpers.py`, `tests/devex_contract_helpers.py`, `tests/site_audit_helpers.py`), bijection `5` specs `docs/ssot/yaml/specs/BUILDER_*.yaml` / `6` suites `tests/test_BUILDER_*.py` / `11` cibles `Makefile`, et vigilance explicite sur les fichiers `!NEAR` (`>= 85 %` du plafond fractal dans `/app/tmp/repo_tree.txt`, cible `near=0, over=0`).

## Pistes d'Exploration
- Fichiers candidats : `config/**/*.py`, `core/**/*.py`, `tools/**/*.py`, `tests/**/*.py` (dont `tests/ast_guard_helpers.py`, `tests/devex_contract_helpers.py`, `tests/site_audit_helpers.py`), `Makefile`, `makefiles/*.mk`, `docs/ssot/yaml/specs/*.yaml`.
- Commandes lecture seule : `make help`, `make check-q`, lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, vérification `make check-q` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
