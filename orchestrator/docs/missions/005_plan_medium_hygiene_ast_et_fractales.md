# docs/missions/005_plan_medium_hygiene_ast_et_fractales.md
# Mission 005 [READ_ONLY_PLAN] — Audit Hygiène AST, Plafonds Fractals & Isolation Strangler Fig
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `docker_container: null`, `0` mutation disque hors `final_report.md`).
- **Enjeu d'architecture** : maintenir la conformité AST et fractale `[ORCH-ARC-01]` sur les `7` catégories `[fractal_limits]` de `config/ini/orchestrator.ini` (`PYTHON<=400L`, `PROD<=350L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `CONFTEST<=60L`, `YAML_SPEC<=45L`, `0 OVER`, résorption `!NEAR >= 85 %`, mixins `1..4 def`) et l'étanchéité bidirectionnelle Strangler Fig `[GLOBAL-ARC-31]`.

## Faits & Mesures
- Source de vérité structurelle & outillage : `tmp/repo_tree.txt` (incluant la vigilance sur les fichiers `!NEAR >= 85 %` remontés par `make budget`), `config/ini/orchestrator.ini` (`7` catégories `[fractal_limits]` dont `PYTHON<=400L`), `tools/export_codebase.py`, `tools/sync_headers.py`, `AGENTS.md`, `meta_prompt.yaml`, `tests/test_ORCH_ARC_01_isolation_and_fractal_limits.py` et `tests/test_ORCH_ARC_01_contract_and_tooling.py`.
- Sécurité & visibilité synoptique `:ro` : lecture seule autorisée sur `tmp/repo_tree.txt`, `/app/tmp/repo_tree.txt`, `/app/modules/isfyou-builder/tmp/repo_tree.txt` et `git -C /app status -sb` / `log` (`0` commande Git mutante, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3).

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant les remédiations d'hygiène AST, fractales et de résorption des fichiers `!NEAR >= 85 %` en sous-lots `WRITE_COMMIT` atomiques (`target: orchestrator`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q`, 1 axe technique par sous-lot, ou `status: NO_OP_CLEAN`).
- Invariants de cadrage : isolation bidirectionnelle `[GLOBAL-ARC-31]` / `[ORCH-ARC-01]` (`0` import `executors`, `geo_etl`, `modules`, `orchestrator.*`, `boto3`, `botocore`, `awscli` ; `0` import relatif sortant d'`orchestrator/` avec résolution locale stricte des homonymes `core`, `config`, `tools`, `main` ; `0` mutation `sys.path`), importabilité standalone sans cycle de tous les modules `config/` et `tools/` sans `PYTHONPATH` (`>= 40` modules), `StrictConfig` (`0 config.get()`), `0` `except:` nu (`bare except` interdit dans `config/`, `tools/` et `tests/`), `0` `raise` nu, exceptions taguées `[ORCH-ARC-01]` / `[ORCH-BATCH-01]` / `[ORCH-AGY-01]`, en-têtes 1 ligne sans `VERSION ID`, `0` commentaire inline INI, mixins `1..4 def`, bilinguisme strict (`100 % EN` pour code/configs/Makefile/tests) et confinement écriture strict sur `orchestrator/`.

## Pistes d'Exploration
- Fichiers candidats : `config/**/*.py`, `config/ini/orchestrator.ini`, `tools/export_codebase.py`, `tools/sync_headers.py`, `tools/**/*.py`, `tests/**/*.py`, `Makefile`, `docs/ssot/yaml/specs/*.yaml`, `tests/test_ORCH_ARC_01_isolation_and_fractal_limits.py`, `tests/test_ORCH_ARC_01_contract_and_tooling.py`.
- Commandes lecture seule : `make help`, `make budget`, `make check-q`, `git -C /app status -sb`, lecture `tmp/repo_tree.txt`.

## Validation
- `make help`, `make budget`, `make check-q`, `git -C /app status -sb` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
