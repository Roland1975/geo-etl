# AGENTS.md

Complète `meta_prompt.yaml` (ingénierie, fractales, CLI) : règles métier transversales dans `/app`.

## [DAG: exports — Règles Métier & Portails]
1. **Baseline `benelux_fr_de` vs `TEST_ONLY`** : release `Datarade` (`Snowflake`/`Databricks`/`CARTO` réserve `enabled=false`) issue d'un `ISO` certifié `benelux_fr_de` ; runs réduits (`uccle_churchill`, `brussels`) = `TEST_ONLY` (promotion interdite).
2. **Cloud unique (AWS S3)** : `s3://isfyou-geo-etl-commercial-eu-central-1` (`eu-central-1`, UE `eu-west-1`/`eu-central-1`) ; R2 écarté si egress `< 1 TB/mois`.
3. **Routage déclaratif Datarade (`0` en dur)** : `config/csv/commercial_portal_routing_cfg.csv` (`13` actives/`8` territoires + `16` réserve) ; tarifs **`EUR ... / yr`** (`0` `/ purchase`, `Verticale < PRO_FULL < ENTERPRISE`).
4. **Typage `INT32`/`INT64` & `OGC:CRS84`** : `{BIGINT, INTEGER, FLOAT, DOUBLE, BOOLEAN, VARCHAR}` (`0` `UINT*`/`INT8`/`INT16`/`SMALLINT`), `OGC:CRS84` strict (`0` CRS banni, `0` WKB `h3_res12`, `0` col. interne).
5. **Territoires `territory={slug}`** : `10` dans `config/csv/commercial_territories_cfg.csv` (`0` pack `NL`/`DE`) ; caveats frontaliers `49.30N`/`6.95E`/`51.80N`, GTFS `6.75E`.
6. **Livrables & portail (`make exp-docs`)** : `PUBLISH_PLAYBOOK_DATARADE.md`, `DATA_DICTIONARY.csv`, `BUSINESS_USE_CASES_AND_SQL.md`, `MASTER_CATALOG_AND_PRICING_MATRIX.md`, `PORTAL_OFFERS_AND_PRICING_MATRIX.md`, `docs/portal/index.html` (`docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`).
7. **Kit plat `01..06`, `.txt` & `geo-sandbox`** : hardlinks `0`-copie `release_v1.0/datarade/data/...`, `.txt` 1:1 dans `s3_upload_manifest.json`, SVG/PNG `0 %` violet, Stage 40 (`docs/guides/qa_and_exports/geo_sandbox_test_guide.md`).
8. **Symétrie `EXP_*`, E2E & pins** : héritage parent ISO (défaut `pin:latest/iso`), `reproduce_e2e.sh`, pins exclusifs `data/pins/v*/exports` & `data/pins/latest/exports` (`release.json` `5` DAGs, `sentinels/`, `0` symlink legacy/`_meta/` ; `tools/clean_datalake.py`).

## [Harnais Batch — Self-Healing & Auto-Resume 1× ([TOOL-DEVEX-16])]
- **Récupération bornée (`Tier-1` déterministe -> `Tier-2` LLM headless -> `Couche 3` Auto-Resume `1×`)** : sur exit prématuré (`run`/`qa`/`spawn`/`om_lint`), `run_batch.sh` lance `orchestrator/tools/batch_scheduler.py heal` (`BatchExitClassifierMixin` + `BatchSelfHealRunnerMixin`), puis `BatchWorkerMixin` applique `BatchResumeRecoveryMixin` (`make batch-resume` = `make batch-plan resume=1`), Fail-Fast via `config/ini/global_dags.ini` `[batch]` (`max_self_heal_attempts = 2`, `self_heal_timeout_sec = 900.0` / `AGY_SELF_HEAL_TIMEOUT`, `max_auto_resume = 1` / `AGY_MAX_AUTO_RESUME`).
- **Garde-fous (`0` exception)** : anti-récursion `BATCH_SELF_HEAL_ACTIVE=1` & `BATCH_AUTO_RESUME_ACTIVE=1`, SHA-256 `SAME_ERROR_STOP`, `<STEP_DIR>/resume_context.md` KV-safe (`<= 2 500` car., suffixe `BATCH_RESUME=1`, `0` impact nominal, avant lots `QUEUED` suivants), confinement `READ_ONLY`/`READ_ONLY_PLAN` (`git status --porcelain` vide avant/après ; `0` heal/resume si dirty), Single-Writer (`heal_attempt<k>.log`, jamais `run_thinking.log`/`inv_thinking.log`).
- **Observabilité (`0` dérive schéma)** : JSONL atomique `fcntl.flock` `<BATCH_DIR>/self_heal_events.jsonl` (`tier=1|2|3`), résumé `make batch-status` (`🔧 [SELF-HEAL] lot<N>.<M>: T1=... T2=... [AR=ok/tot]`), `BATCH_QUEUE_SCHEMA` (`29` c.) & `BATCH_STATE_SCHEMA` (`13` c.) invariants.

## [Sécurité AWS & Isolation Agents ([TOOL-DEVEX-07])]
- **Secrets AWS** : interdit (lire/afficher/copier/exfiltrer/journaliser) : `/home/ubuntu/.aws/credentials`, `~/.aws/config`, `*accessKeys*.csv`, `*credentials*.csv`, `*.pem`, `*.key`, toute var `AWS_*`.
- **0 mutation AWS/S3 autonome** : `cp`/`sync`/`mv`/`rm`/`rb`/`mb`/`put-*`/`delete-*` interdits sans accord humain ; uploads commerciaux humains après `--dryrun`, `--exclude "*.txt"`, sans `--delete`.
- **Isolation headless (`orchestrator/tools/agy_run.py`)** : `build_isolated_agy_env()` purge `AWS_*` enfant + `AWS_SHARED_CREDENTIALS_FILE=/dev/null`, `AWS_CONFIG_FILE=/dev/null`, `AWS_EC2_METADATA_DISABLED=true` (`0` mutation `os.environ`, shells intacts) ; `redact_aws_secrets()` masque `AKIA`/`ASIA` (`[REDACTED_AWS_ACCESS_KEY_ID]`) et `aws_secret_access_key`/`aws_session_token` (`[REDACTED_AWS_SECRET]`) dans `_emit_dual()` (`log_f`/`raw_f`/`stdout`) et `raw_handle` (`_read_until_prompt_ready()`).

## [Isolation Monorepo — geo-etl / orchestrator/ / modules/* ([GLOBAL-ARC-31])]
- **AST 3 blocs** : `0` import `modules.*`/`orchestrator.*` (`geo-etl`), `0` import cross-périmètre (`executors`/`geo_etl`/`modules`/`orchestrator`) ni évasion/réflexion `sys.path`/`site.addsitedir` (alias suivis, homonymes locaux OK ; `tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py` & `tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py`).
- **QA & Makefiles** : `modules/` & `orchestrator/` exclus des outils racine (`export_codebase`/`sync_headers`/`audit_fractal`/`audit_workspace`/`audit_dead_refs`/`impact_graph`/`check_qa`), délégation `makefiles/00_helpers.mk` (`om-*`) & `makefiles/05_batch.mk` (`batch-*`) en `python3 -P`, `make clean` confiné (`config core executors tests tools`), `0` `--profile module`, AST `--root-dir`.
- **DevEx & Confinement** : `config/agent_harness_contract.yaml` (`workspace_targets` 3 blocs, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, `.gitignore`, `.dockerignore` AWS, `mypy.ini`, `docker_compose_scope: module_service_only`, `0` `valhalla`/`valhalla-2`).

## Références Normatives SSOT
- Guide : `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md`
- Specs : `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_31.yaml`, `docs/ssot/yaml/specs/reg/REG_EXP_01.yaml`, `REG_EXP_03.yaml`, `REG_EXP_04.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml`, `TOOL_DEVEX_16.yaml`, `TOOL_DEVEX_17.yaml`
- Catalogue : `core/utils/config/exports_catalog_loader.py`, `config/csv/commercial_columns_cfg.csv`, `config/templates/exports/datarade_business_sql_templates.yaml`
