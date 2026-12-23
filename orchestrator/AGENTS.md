# AGENTS.md

Complète `meta_prompt.yaml` avec les règles d'architecture Strangler Fig, de confinement multi-cibles, de sécurité AWS et d'exploitation autonome opposables dans `/app/orchestrator` (`orchestrator/`).

## [Architecture Strangler Fig & Étanchéité AST ([GLOBAL-ARC-31] / [ORCH-ARC-01])]

1. **Trois périmètres autonomes (`0` code partagé, `0` `common-tooling`)** :
   - **`geo-etl` (`/app`)** : usine ETL privée (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS`) et worker historique **gelé jusqu'au cutover** de migration.
   - **`modules/isfyou-builder` (`/app/modules/isfyou-builder`)** : studio statique Jinja2 isolé en conteneur (`build-public`, `build-datarade`).
   - **`orchestrator/` (`/app/orchestrator`)** : harnais autonome d'orchestration multi-cibles (`config/`, `tools/`, `tests/`, `docs/`), sans dépendance runtime sur `geo-etl` ni `modules/*`.
2. **Étanchéité AST bidirectionnelle (`[GLOBAL-ARC-31]` / `[ORCH-ARC-01]`)** :
   - **`0` import banni** dans `config/`, `tools/` et `tests/` : `executors`, `geo_etl`, `modules`, `orchestrator.*`, `boto3`, `botocore`, `awscli`.
   - **`0` évasion `sys.path`** (`insert`/`append`/`extend`/`pop`/`remove`/`clear` ou réassignation `sys.path`) et **`0` import relatif** sortant de `orchestrator/`.
   - Les homonymes locaux (`config`, `tools`, `core`, `main`) ne sont autorisés que s'ils existent localement sous `orchestrator/`.

## [Visibilité Synoptique `:ro` & Confinement `1 lot = 1 cible` ([ORCH-ARC-01] / [ORCH-BATCH-01])]

1. **Visibilité synoptique lecture seule (`:ro`)** :
   - Les agents opérant dans `orchestrator/` peuvent inspecter en lecture seule les `repo_tree.txt` des trois périmètres (`/app/orchestrator/tmp/repo_tree.txt`, `/app/tmp/repo_tree.txt`, `/app/modules/isfyou-builder/tmp/repo_tree.txt`) ainsi que `git -C /app status -sb` et `git -C /app log --oneline -n 20` (lecture seule stricte ; aucune commande Git mutante).
2. **Confinement écriture `1 lot = 1 cible`** :
   - Déclaration contractuelle dans `config/agent_harness_contract.yaml` : `target: orchestrator`, `root_rel: orchestrator`, `allowed_git_prefixes: ["orchestrator/"]`, `docker_container: null`, `supports_etl_replay: false`.
   - **`0` mutation hors `orchestrator/`** : vérifié par `check-scope --target orchestrator` ; aucune modification de `geo-etl`, `modules/*` ni `docs/ssot/prompt_initio.txt` racine.
   - **Zéro rejeu ETL** : périmètre `MODULE_ONLY` (`requires_etl_replay: false`, `0` pipeline `geo-etl`, `0` Valhalla).

## [Sécurité AWS, Single-Writer, Self-Healing & FinOps KV-Cache ([TOOL-DEVEX-07] / [TOOL-DEVEX-16] / [TOOL-DEVEX-17])]

1. **Sécurité AWS stricte (`[TOOL-DEVEX-07]` / `[ORCH-AGY-01]`)** :
   - **Non-divulgation** : interdiction absolue de lire, afficher, copier, exfiltrer ou journaliser `~/.aws/credentials`, `~/.aws/config`, `*accessKeys*.csv`, `*credentials*.csv`, `*.pem`, `*.key` ou toute variable `AWS_*`.
   - **Interdiction mutation AWS/S3** : aucune commande AWS/S3 mutante ou destructive autonome (`cp`, `sync`, `mv`, `rm`, `rb`, `mb`, `put-*`, `delete-*`).
   - **Isolation headless** : le futur runner PTY (`[ORCH-AGY-01]`) applique `build_isolated_agy_env()` (purge `AWS_*`, `AWS_SHARED_CREDENTIALS_FILE=/dev/null`, `AWS_CONFIG_FILE=/dev/null`, `AWS_EC2_METADATA_DISABLED=true`) et `redact_aws_secrets()` sur tous les flux logs/PTY.
2. **Contrat Single-Writer sur `LOG_FILE`** :
   - `tools/agy_run.py` est l'UNIQUE écrivain PTY de `LOG_FILE` ; `0` écriture ou redirection (`>`, `>>`, `tee`) vers `LOG_FILE` par l'agent.
3. **Self-Healing borné T1/T2 & Auto-Resume 1× (`[TOOL-DEVEX-16]` / `[ORCH-BATCH-01]`)** :
   - Budgets Fail-Fast dans `config/ini/orchestrator.ini` `[batch]` : `max_self_heal_attempts = 2`, `self_heal_timeout_sec = 900.0`, `max_auto_resume = 1`, confinement `READ_ONLY`/`READ_ONLY_PLAN`, anti-récursion et `0` heal/resume sur workspace sale.
4. **FinOps KV-Cache (`> 85 %`, `[TOOL-DEVEX-17]` / `[ORCH-AGY-01]`)** :
   - Préfixe statique invariant (`0` variable avant `\n- BUILD=`, ratio `> 85 %`) sur `docs/prompts/{inv,run}_{read,plan,write}.txt` et stabilité de `tmp/repo_tree.txt`.

## [Matrice SSOT Locale & Tollgate QA Autonome ([ORCH-ARC-01])]

- **Matrice SSOT (`docs/ssot/yaml/specs/`)** : `00_document.yaml`, `ORCH_ARC_01.yaml` (`status: active`, lié aux `3` suites `tests/test_ORCH_ARC_01_*.py`), `ORCH_BATCH_01.yaml` (`status: planned`, activation Mission `051`) et `ORCH_AGY_01.yaml` (`status: planned`, activation Mission `051`), chacune `<= 45 L` et `<= 24 576 B`.
- **Tollgate QA bloquant** (exécuté depuis `/app/orchestrator`) :
  ```bash
  python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q
  ```
- **Invariants bloquants** : en-têtes 1 ligne sans `VERSION ID`, `0 OVER` (`PROD<=350L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `CONFTEST<=60L`, `YAML_SPEC<=45L`, mixins `1..4 def`), `0` `config.get()`, `0` bare `raise`, exceptions taguées `[ORCH-*]` et `mypy` + `pytest` à `EXIT 0`.
