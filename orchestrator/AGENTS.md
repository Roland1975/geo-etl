# AGENTS.md

Complète `meta_prompt.yaml` (Strangler Fig, confinement, AWS, exploitation autonome dans `/app/orchestrator`, `orchestrator/`).

## [Strangler Fig & Étanchéité AST ([GLOBAL-ARC-31]/[ORCH-ARC-01])]
- **3 périmètres (`0` code partagé/`common-tooling`)** : `geo-etl` (`/app`, ETL `OVERTURE`/`INFRA`/`ISO`/`EXPORTS`, délègue batch/OM à `orchestrator/`, `docs/CUTOVER_RUNBOOK.md`) ; `modules/isfyou-builder` (Jinja2 conteneur, `build-public`/`build-datarade`) ; `orchestrator/` (`/app/orchestrator`, `config/`/`tools/`/`tests/`/`docs/`, `0` dép. runtime externe).
- **AST** : `config/`, `tools/`, `tests/` — `0` import des 7 racines bannies (`meta_prompt.yaml`), `0` mutation/réassignation `sys.path` (`insert`/`append`/`extend`/`pop`/`remove`/`clear`), `0` import relatif sortant ; homonymes (`config`/`tools`/`core`/`main`) ssi locaux sous `orchestrator/`.

## [Visibilité :ro & Confinement ([ORCH-ARC-01]/[ORCH-BATCH-01])]
- **Synoptique `:ro`** : lecture seule 3 `repo_tree.txt` (`meta_prompt.yaml`), `git -C /app status -sb` et `log --oneline -n 20` (`0` Git mutant).
- **Confinement `1 lot = 1 cible`** : `config/agent_harness_contract.yaml` (`target: orchestrator`), `0` mutation externe (`check-scope --target orchestrator` ; `0` `geo-etl`, `modules/*`, `docs/ssot/prompt_initio.txt` racine), `MODULE_ONLY` (`requires_etl_replay: false`, `0` pipeline/`Valhalla`).

## [Sécurité AWS, Single-Writer, Self-Healing & FinOps]
- **AWS (`[TOOL-DEVEX-07]`/`[ORCH-AGY-01]`)** : interdit (lire/afficher/copier/exfiltrer/logger) `~/.aws/credentials`, `~/.aws/config`, `*accessKeys*.csv`, `*credentials*.csv`, `*.pem`, `*.key`, `AWS_*` ; `0` mutation AWS/S3 (`cp`/`sync`/`mv`/`rm`/`rb`/`mb`/`put-*`/`delete-*`).
- **PTY & hygiène (`tools/agy_run.py`, `tools/agy_run_helpers.py`, `tools/agy_hygiene_helpers.py`)** : `build_isolated_agy_env()` purge `AWS_*`, fixe `AWS_SHARED_CREDENTIALS_FILE=/dev/null`, `AWS_CONFIG_FILE=/dev/null`, `AWS_EC2_METADATA_DISABLED=true` (`0` mutation `os.environ`) ; `orch_py()` (`python3 -P`) ; `redact_aws_secrets()` (logs/PTY) ; pre-flight `verify_workspace_trusted()` (`~/.gemini/antigravity-cli/settings.json` `trustedWorkspaces`) + garde PTY Fail-Fast sur modale interactive de confiance workspace ; `brain/` & `keep_recent` (`prune_orphans=1`, `min_age_hours=`, garde worker actif).
- **Single-Writer (`LOG_FILE`)** : `tools/agy_run.py` = unique écrivain PTY (`0` `>`, `>>`, `tee`).
- **Self-Healing T1/T2 & Auto-Resume 1× (`[TOOL-DEVEX-16]`/`[ORCH-BATCH-01]`)** : `config/ini/orchestrator.ini` `[batch]` (`max_self_heal_attempts = 2`, `self_heal_timeout_sec = 900.0`, `max_auto_resume = 1`), confinement `READ_ONLY`/`READ_ONLY_PLAN`, anti-récursion, `0` heal/resume si workspace sale.
- **KV-Cache (`> 85 %`, `[TOOL-DEVEX-17]`/`[ORCH-AGY-01]`)** : préfixe statique (`0` var avant `\n- BUILD=`) sur `docs/prompts/{inv,run}_{read,plan,write}.txt` et stabilité `tmp/repo_tree.txt`.

## [Matrice SSOT, Surface CLI & Cutover]
- **SSOT (`docs/ssot/yaml/specs/`)** : `00_document.yaml` + 3 specs actives en bijection avec les `12` suites hermétiques — `ORCH_ARC_01.yaml` (`3` suites), `ORCH_BATCH_01.yaml` (`7` suites), `ORCH_AGY_01.yaml` (`2` suites), `<= 45 L` / `<= 24 576 B`.
- **OM (`docs/missions/001..007_*.md`)** : 7 OM pérennes (`001` pre-flight `om_targets="002,004|all"`, `001..005`/`007` `READ_ONLY_PLAN`/`om_plan`, `006` `READ_ONLY`/`om_read`), 4L/6 sections, `make om-lint == 0` (`config/agent_harness_contract.yaml`).
- **`Makefile` (20 cibles, `0` snippet inline)** : 8 QA, 4 OM (`tools/om_manager.py`), 8 Batch (`tools/batch_scheduler.py`, `om_targets="002,004|all"`, `prune_orphans=1`) ; détail `meta_prompt.yaml`.
- **Cutover & rollback** : `docs/CUTOVER_RUNBOOK.md` (post-cutover, `trustedWorkspaces`, certification Strangler Fig, bascule Makefiles/worker, verrous QA racine, `(v1.03, b747-lot320.5)`, rollback).
- **Tollgate QA** (`/app/orchestrator`) : `python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q` — invariants fractals, en-têtes 1L, `StrictConfig`, `0` bare `raise`, tags `[ORCH-*]` (`meta_prompt.yaml`, `mypy`/`pytest` `EXIT 0`).
