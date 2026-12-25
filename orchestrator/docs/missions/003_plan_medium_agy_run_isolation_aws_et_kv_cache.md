# docs/missions/003_plan_medium_agy_run_isolation_aws_et_kv_cache.md
# Mission 003 [READ_ONLY_PLAN] — Durcissement Runner PTY agy_run, Isolation AWS & KV-Cache
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `docker_container: null`, `0` mutation disque hors `final_report.md`).
- **Enjeu d'architecture** : auditer et durcir `[ORCH-AGY-01]` / `[TOOL-DEVEX-07]` / `[TOOL-DEVEX-17]` sur `tools/agy_run.py`, `tools/agy_run_helpers.py`, `tools/agy_hygiene_helpers.py` et ses 7 mixins AGY/PTY/KV/Hygiene (isolation AWS stricte, garde `trustedWorkspaces`, Single-Writer PTY, masquage PII `/usage` et FinOps KV-cache `> 85 %`).

## Faits & Mesures
- Périmètre audité : `tools/agy_run.py`, `tools/agy_run_helpers.py`, `tools/agy_hygiene_helpers.py`, `tools/batch_runs_script_renderer.py` (`orch_py()` / `python3 -P`), les 7 mixins `mixin_{agy_docker_exec,agy_prompt_contract,agy_pty_filter,agy_settings,agy_usage_hygiene,batch_kv_telemetry,batch_pty_healing}.py`, `config/ini/orchestrator.ini` (`[batch]` : timeouts `43200.0`/`1800.0`, seuils `brain/` `250`/`200`/`24.0h`), `docs/ssot/prompt_initio.txt`, `docs/prompts/*.txt`, `tests/test_ORCH_AGY_01_pty_aws_and_trust_guards.py`, `tests/test_ORCH_AGY_01_usage_and_brain_hygiene.py` et `tests/test_ORCH_BATCH_01_materializer_om_targets_and_5a.py`.
- Sécurité & visibilité synoptique `:ro` : lecture seule sur les 3 `repo_tree.txt` et `git -C /app status -sb` / `log` (`0` commande Git mutante, `0` lecture/exfiltration `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3).

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant le durcissement de `agy_run`, de l'isolation AWS et du KV-cache en sous-lots `WRITE_COMMIT` atomiques (`target: orchestrator`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q`, 1 axe technique par sous-lot, ou `status: NO_OP_CLEAN`).
- Invariants de cadrage : `build_isolated_agy_env()` purgeant `AWS_*` et fixant `AWS_SHARED_CREDENTIALS_FILE=/dev/null`, `AWS_CONFIG_FILE=/dev/null` et `AWS_EC2_METADATA_DISABLED=true` sans muter `os.environ`, isolation `orch_py()` (`python3 -P` via `tools/batch_runs_script_renderer.py`), `redact_aws_secrets()` sur tous flux logs/PTY, sonde pre-flight `verify_workspace_trusted()` (`trustedWorkspaces`), garde PTY Fail-Fast `"Do you trust"`, contrat Single-Writer absolu sur `LOG_FILE`, isolation `AWS_*` / `DOCKER_EXEC_BASE_ENV` et nettoyage de session `AGY_DOCKER_SESSION_ID` (`AgyDockerExecMixin`), masquage PII `/usage` (`AgyUsageHygieneMixin.format_usage_summary()`, `0` ligne `Account:` ni email, `AGY_CLI_HIDE_ACCOUNT_INFO=1`), budgets Fail-Fast `[batch]` dans `config/ini/orchestrator.ini` (`max_timeout_sec = 43200.0`, `idle_timeout_sec = 1800.0`, `brain_conversations_warn_threshold = 250`, `brain_orphan_warn_threshold = 200`, `brain_orphan_min_age_hours = 24.0`), FinOps KV-cache (préfixe statique invariant `> 85 %` avant `\n- BUILD=`, `< 2 500 B`, stabilité `pfx_hash` `6/6` avec/sans `om_targets` et `BATCH_RESUME=1`, `kv_telemetry.json`), hygiène `brain/` & `keep_recent` (`tools/agy_hygiene_helpers.py`, `prune_orphans=1`, `min_age_hours=`, garde worker actif) et intégrité des prompts `docs/prompts/` + `docs/ssot/prompt_initio.txt`.

## Pistes d'Exploration
- Fichiers candidats : `tools/agy_run.py`, `tools/agy_run_helpers.py`, `tools/agy_hygiene_helpers.py`, `tools/batch_runs_script_renderer.py`, `tools/mixins/batch_scheduler/mixin_{agy_docker_exec,agy_prompt_contract,agy_pty_filter,agy_settings,agy_usage_hygiene,batch_kv_telemetry,batch_pty_healing}.py`, `config/ini/orchestrator.ini`, `docs/ssot/prompt_initio.txt`, `docs/prompts/*.txt`, `tests/test_ORCH_AGY_01_pty_aws_and_trust_guards.py`, `tests/test_ORCH_AGY_01_usage_and_brain_hygiene.py`, `tests/test_ORCH_BATCH_01_materializer_om_targets_and_5a.py`.
- Commandes lecture seule : `make help`, `make budget`, `make check-q`, `git -C /app status -sb`, lecture `tmp/repo_tree.txt`.

## Validation
- `make help`, `make budget`, `make check-q`, `git -C /app status -sb` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
