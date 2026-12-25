# docs/missions/007_plan_high_isolation_etancheite_orchestrator.md
# Mission 007 [READ_ONLY_PLAN] — Audit Récurrent Isolation Strangler Fig, Confinement Multi-Cibles & Étanchéité AWS
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `supports_etl_replay: false`, `docker_container: null`, `0` mutation disque hors `final_report.md`).
- **Enjeu d'architecture** : auditer de façon récurrente l'étanchéité AST Strangler Fig (`[GLOBAL-ARC-31]` / `[ORCH-ARC-01]`), le confinement multi-cibles `1 lot = 1 cible` (`[ORCH-BATCH-01]`) et l'isolation AWS / Trust PTY (`[TOOL-DEVEX-07]` / `[ORCH-AGY-01]`) sur l'ensemble du harnais autonome `orchestrator/`.

## Faits & Mesures
- **Étanchéité AST & runtime** : `0` import statique ou dynamique (`importlib.import_module`, `__import__`) de `geo_etl`, `modules`, `core`, `executors`, `orchestrator.*`, `boto3`, `botocore`, `awscli` ; `0` mutation `sys.path`, `from sys import path` ou `site.addsitedir` ; résolution locale stricte des homonymes (`core`, `config`, `tools`, `main`) et exécution isolée `python3 -P` / `orch_py()`.
- **Confinement multi-cibles** : `workspace_targets` dans `config/agent_harness_contract.yaml`, `allowed_git_prefixes` (`["orchestrator/"]`), `docker_container: null`, `supports_etl_replay: false` et verrou `python3 tools/batch_scheduler.py check-scope --target orchestrator` (`0` mutation hors `orchestrator/`).
- **Isolation AWS, Trust & visibilité `:ro`** : `build_isolated_agy_env()` (purge `AWS_*`, `AWS_SHARED_CREDENTIALS_FILE=/dev/null`, `AWS_CONFIG_FILE=/dev/null`, `AWS_EC2_METADATA_DISABLED=true` sur runner PTY, worker détaché, `run_batch.sh` et `AgyDockerExecMixin`), `redact_aws_secrets()`, pré-vol `trustedWorkspaces` / `verify_workspace_trusted()`, garde PTY Fail-Fast `"Do you trust"`, lecture `:ro` des 3 `repo_tree.txt` et `git -C /app status -sb` / `log` (`0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3 ni CLI AWS (S3/STS/IAM/EC2)).

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant les remédiations d'étanchéité AST, de confinement multi-cibles et d'isolation AWS/Trust en sous-lots `WRITE_COMMIT` atomiques (`target: orchestrator`, `depth=1`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q`, 1 axe technique par sous-lot, ou `status: NO_OP_CLEAN`).
- Invariants de cadrage : étanchéité AST bidirectionnelle `[GLOBAL-ARC-31]` / `[ORCH-ARC-01]` (`0` import banni statique/dynamique, `0` évasion `sys.path` / `site.addsitedir`, `python3 -P` / `orch_py()`), confinement `workspace_targets` / `allowed_git_prefixes` / `check-scope` (`0` mutation hors `orchestrator/`, `docker_container: null`, `supports_etl_replay: false`), isolation AWS complète (`build_isolated_agy_env()`, `redact_aws_secrets()`, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3), pré-vol `trustedWorkspaces` / `verify_workspace_trusted()` et garde PTY `"Do you trust"`, contrat Single-Writer sur `LOG_FILE` et `0` altération des gabarits immuables.

## Pistes d'Exploration
- Fichiers candidats : `config/agent_harness_contract.yaml`, `tools/agy_run.py`, `tools/agy_run_helpers.py`, `tools/batch_runs_script_renderer.py`, `tools/mixins/batch_scheduler/mixin_{batch_worker,agy_docker_exec,batch_target_scope}.py`, `tests/test_ORCH_ARC_01_isolation_and_fractal_limits.py`, `tests/test_ORCH_BATCH_01_om_manager_and_scope.py`, `tests/test_ORCH_AGY_01_pty_aws_and_trust_guards.py`.
- Commandes lecture seule : `make help`, `make budget`, `make check-q`, `python3 tools/batch_scheduler.py check-scope --target orchestrator`, `git -C /app status -sb`.

## Validation
- `make help`, `make budget`, `make check-q`, `python3 tools/batch_scheduler.py check-scope --target orchestrator`, `git -C /app status -sb` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
