# AGENTS.md

Complète `meta_prompt.yaml` (règles d'ingénierie, budgets fractals, routage CLI) avec les règles métier transversales opposables dans `/app`.

## [DAG: exports — Règles Métier & Portails]

1. **Baseline `benelux_fr_de` vs `TEST_ONLY`** : toute release `Datarade` (`Snowflake`/`Databricks`/`CARTO` en réserve `enabled=false`) provient d'un run `ISO` certifié `benelux_fr_de` ; les runs réduits (`uccle_churchill`, `brussels`) sont **`TEST_ONLY`** (interdits de promotion).
2. **Cloud unique (AWS S3)** : bucket **`s3://isfyou-geo-etl-commercial-eu-central-1`** (`eu-central-1`, régions UE `eu-west-1`/`eu-central-1`) ; R2 écarté tant que l'egress `< 1 TB/mois`.
3. **Routage déclaratif Datarade (`0` règle en dur)** : `config/csv/commercial_portal_routing_cfg.csv` (`13` routes actives sur `8` territoires + `16` en réserve) ; tarifs annuels **`EUR ... / yr`** (`0` `/ purchase`, `Verticale < PRO_FULL < ENTERPRISE`).
4. **Typage `INT32`/`INT64` & `OGC:CRS84`** : `{BIGINT, INTEGER, FLOAT, DOUBLE, BOOLEAN, VARCHAR}` (`0` `UINT*`/`INT8`/`INT16`/`SMALLINT`), `OGC:CRS84` strict (`0` CRS banni, `0` WKB `h3_res12`, `0` colonne interne).
5. **Territoires `territory={slug}`** : `10` territoires dans `config/csv/commercial_territories_cfg.csv` (`0` pack `NL`/`DE`) ; caveats frontaliers (`49.30N`/`6.95E`/`51.80N`, GTFS `6.75E`).
6. **Livrables & portail (`make exp-docs`)** : `PUBLISH_PLAYBOOK_DATARADE.md`, `DATA_DICTIONARY.csv`, `BUSINESS_USE_CASES_AND_SQL.md`, `MASTER_CATALOG_AND_PRICING_MATRIX.md`, `PORTAL_OFFERS_AND_PRICING_MATRIX.md` et `docs/portal/index.html` (détails : `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`).
7. **Kit plat `01..06`, `.txt` & `geo-sandbox`** : hardlinks zéro-copie sous `release_v1.0/datarade/data/...`, `.txt` 1:1 distingués dans `s3_upload_manifest.json`, SVG/PNG `0 %` violet, validation Stage 40 (`docs/guides/qa_and_exports/geo_sandbox_test_guide.md`).
8. **Symétrie `EXP_*`, E2E & pins** : héritage parent ISO (défaut `pin:latest/iso`), `reproduce_e2e.sh` et gouvernance exclusive `data/pins/v*/exports` & `data/pins/latest/exports` (`release.json` `5` DAGs, `sentinels/`, `0` symlink legacy ni `_meta/` ; `tools/clean_datalake.py`).

## [Harnais Batch — Gouvernance Self-Healing & Auto-Resume 1× ([TOOL-DEVEX-16])]

1. **Récupération bornée multi-niveaux (`Tier-1` déterministe -> `Tier-2` LLM headless -> `Couche 3` Auto-Resume `1×`)** :
   - Sur exit prématuré (`run`, `qa`, `spawn`, `om_lint`), `run_batch.sh` invoque `orchestrator/tools/batch_scheduler.py heal` (`BatchExitClassifierMixin` + `BatchSelfHealRunnerMixin`), puis le superviseur `BatchWorkerMixin` applique la Couche 3 `BatchResumeRecoveryMixin` (`make batch-resume` unifié avec `make batch-plan resume=1`), pilotés en Fail-Fast par `config/ini/global_dags.ini` `[batch]` (`max_self_heal_attempts = 2`, `self_heal_timeout_sec = 900.0` surcharge `AGY_SELF_HEAL_TIMEOUT`, `max_auto_resume = 1` surcharge `AGY_MAX_AUTO_RESUME`).
   - **Garde-fous absolus (`0` exception)** : anti-récursion `BATCH_SELF_HEAL_ACTIVE=1` & `BATCH_AUTO_RESUME_ACTIVE=1`, empreinte SHA-256 `SAME_ERROR_STOP`, contexte KV-safe `<STEP_DIR>/resume_context.md` (`<= 2 500` car., suffixe terminal `BATCH_RESUME=1` sans impact nominal, strictement avant les lots `QUEUED` suivants), confinement strict `READ_ONLY` / `READ_ONLY_PLAN` (`git status --porcelain` vide avant/après passe ; `0` auto-heal/auto-resume sur workspace sale), respect absolu du contrat Single-Writer (`heal_attempt<k>.log`, jamais `run_thinking.log`/`inv_thinking.log`).
   - **Observabilité sans dérive de schéma** : persistance atomique JSONL sous `fcntl.flock` dans `<BATCH_DIR>/self_heal_events.jsonl` (`tier=1|2|3`), résumée dans `make batch-status` (`🔧 [SELF-HEAL] lot<N>.<M>: T1=... T2=... [AR=ok/tot] (...)`), tout en préservant intégralement `BATCH_QUEUE_SCHEMA` (`29` col.) et `BATCH_STATE_SCHEMA` (`13` col.).

## [Sécurité AWS & Isolation Agents Autonomes ([TOOL-DEVEX-07])]
- **Non-divulgation secrets AWS** : interdiction absolue pour tout agent autonome de lire, afficher, copier, exfiltrer ou journaliser `/home/ubuntu/.aws/credentials`, `~/.aws/config`, `*accessKeys*.csv`, `*credentials*.csv`, `*.pem`, `*.key` ou toute variable d'environnement `AWS_*`.
- **Interdiction mutation AWS/S3 autonome** : interdiction absolue d'exécuter toute commande AWS/S3 mutante ou destructive (`cp`, `sync`, `mv`, `rm`, `rb`, `mb`, `put-*`, `delete-*`) sans validation humaine explicite préalable ; uploads commerciaux réservés à l'opérateur humain après `--dryrun`, filtre `--exclude "*.txt"` et sans `--delete`.
- **Isolation headless (`orchestrator/tools/agy_run.py`)** : `build_isolated_agy_env()` purge toute variable `AWS_*` de l'enfant et injecte `AWS_SHARED_CREDENTIALS_FILE=/dev/null`, `AWS_CONFIG_FILE=/dev/null` et `AWS_EC2_METADATA_DISABLED=true` sans muter `os.environ` ni casser les shells interactifs ; `redact_aws_secrets()` masque `AKIA`/`ASIA` (`[REDACTED_AWS_ACCESS_KEY_ID]`) et `aws_secret_access_key`/`aws_session_token` (`[REDACTED_AWS_SECRET]`) dans `_emit_dual()` (`log_f`, `raw_f`, `stdout`) et `raw_handle` (`_read_until_prompt_ready()`).

## [Isolation Monorepo — geo-etl/modules/* ([GLOBAL-ARC-31])]
- **AST** : `0` import `modules.*` (`geo-etl`), `0` import cross-périmètre/évasion `sys.path` dans `modules/*` (homonymes OK ; `tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py`).
- **QA** : `modules/` exclu (`export_codebase`/`sync_headers`/`audit_fractal`/`audit_workspace`/`audit_dead_refs`/`impact_graph`), `0` `--profile module`, AST `--root-dir modules/<mod>`.
- **DevEx** : `config/agent_harness_contract.yaml` (`.gitignore`, `mypy.ini`, `docker_compose_scope: module_service_only`, `0` `valhalla`/`valhalla-2`).

## Références Normatives SSOT
- Charte & guides : `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `docs/guides/qa_and_exports/geo_sandbox_test_guide.md`, `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md`
- Contrats IA : `meta_prompt.yaml`, `config/agent_harness_contract.yaml`
- Specs SSOT : `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_31.yaml`, `docs/ssot/yaml/specs/reg/REG_EXP_01.yaml`, `REG_EXP_03.yaml`, `REG_EXP_04.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_07.yaml`, `TOOL_DEVEX_16.yaml`, `TOOL_DEVEX_17.yaml`
- Chargeur & catalogues : `core/utils/config/exports_catalog_loader.py`, `config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`, `config/templates/exports/datarade_business_sql_templates.yaml`
