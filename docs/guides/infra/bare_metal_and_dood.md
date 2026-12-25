# docs/guides/infra/bare_metal_and_dood.md

# Bare-Metal Setup (`tuxedo1` & `tuxedo2`), Storage & Docker-out-of-Docker Reference

## 1. Distributed Hardware Architecture
- **`tuxedo1` (Workstation / Thin Client)**: Runs VS Code UI (Remote-SSH) and local QGIS Desktop (reading GeoParquet outputs over CIFS/SMB).
- **`tuxedo2` (Headless Compute Server - `192.168.129.20`)**: AMD Ryzen 9 9950X (16 Physical Cores / 32 Threads) / 128 GB RAM (123.2 GiB usable). Runs SSH daemon, Docker Engine, `/datadisk` NVMe storage, and the **`6` services declared in `docker-compose.yml`**: `geo-etl`, `qgis`, `valhalla` (`8002`, `20g`, `2x14`), `valhalla-2` (`8003`, `20g`, `2x14`), **`geo-sandbox`** (`profiles: [sandbox]`, ephemeral offline container `8g` RAM / `8` CPUs / `network_mode: "none"`, `0 MB` idle, Stage `40` commercial validation `[REG-EXP-04]`), and **`isfyou-builder`** (permanent isolated container for `modules/isfyou-builder`, `0` AWS credentials, `0` Docker socket `[GLOBAL-ARC-31]`).
- **3-Block Monorepo Isolation Boundary (`[GLOBAL-ARC-31]`)**: Strictly isolates **`geo-etl`** (root) / **`modules/isfyou-builder`** (`modules/*`, `0` cross-import, excluded from root QA) / **`orchestrator/`** (cutover runbook in `orchestrator/docs/CUTOVER_RUNBOOK.md`, enforced by AST tests `tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py` and `tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py`).

### Step 1: Prepare `tuxedo2` (Headless Server)
1. **System packages & SSH Server**:
   ```bash
   sudo apt update && sudo apt install -y openssh-server git make curl cifs-utils samba
   sudo systemctl enable --now ssh
   ```
2. **Mount High-Capacity Storage (`/datadisk`)**:
   ```bash
   sudo mkdir -p /datadisk/geo-etl-data
   sudo chown -R roland:roland /datadisk
   ```
3. **Install Docker Engine & Configure Socket Group (DooD)**:
   ```bash
   sudo usermod -aG docker roland
   stat -c '%g' /var/run/docker.sock
   # Match this GID (e.g., 984) with 'group_add' in docker-compose.yml
   ```
4. **Disable Buildx Bake (Critical for VS Code Dev Containers)**:
   ```bash
   echo 'export COMPOSE_BAKE=false' >> ~/.bashrc
   echo 'export COMPOSE_BAKE=false' >> ~/.profile
   ```
5. **Expose `/datadisk` via Samba (for `tuxedo1` QGIS access)**:
   Add to `/etc/samba/smb.conf` on `tuxedo2`:
   ```ini
   [datadisk]
      path = /datadisk
      browseable = yes
      read only = no
      valid users = roland
      force user = roland
      force group = roland
   ```
   Set Samba password and restart: `sudo smbpasswd -a roland && sudo systemctl restart smbd`.

### Step 2: Prepare `tuxedo1` (Client Workstation)
1. **SSH Key-Based Authentication**:
   ```bash
   ssh-keygen -t ed25519
   ssh-copy-id roland@192.168.129.20
   ```
   Configure `~/.ssh/config` on `tuxedo1` (matching both the `tuxedo2` alias and the raw IP `192.168.129.20` so VS Code Remote-SSH never bypasses these directives):
   ```sshconfig
   Host tuxedo2 192.168.129.20
       HostName 192.168.129.20
       User roland
       AddressFamily inet
       ControlMaster no
       ForwardAgent yes
       ServerAliveInterval 60
       ServerAliveCountMax 3
       TCPKeepAlive yes
   ```
   Always open the remote workspace in VS Code using the `tuxedo2` host alias rather than the raw IP `192.168.129.20`.
2. **Mount `tuxedo2:/datadisk` via CIFS on `tuxedo1`**:
   Add to `/etc/fstab`:
   ```fstab
   //192.168.129.20/datadisk /datadisk cifs credentials=/home/roland/.smbcredentials,uid=1000,gid=1000,iocharset=utf8,_netdev,noperm 0 0
   ```
3. **VS Code Extensions**: Install **Remote - SSH** (`ms-vscode-remote.remote-ssh`) and **Dev Containers** (`ms-vscode-remote.remote-containers`).

### Step 3: Clone & Initialize Project on `tuxedo2`
```bash
ssh tuxedo2
mkdir -p ~/Projets && cd ~/Projets
git clone <YOUR_GIT_REPO_URL> geo-etl && cd geo-etl
rm -rf data && ln -s /datadisk/geo-etl-data data
mkdir -p data/in data/infra data/out data/runs tmp ~/.gemini ~/.aws
chmod 700 ~/.aws
# Once populated, harden AWS CLI files before mounting ~/.aws:/home/ubuntu/.aws:ro ([TOOL-DEVEX-07]):
# chmod 600 ~/.aws/config ~/.aws/credentials
echo "HOST_PWD=/home/roland/Projets/geo-etl" > .env
```
- **AWS CLI v2 Pinning & Host `~/.aws` Permissions (`[TOOL-DEVEX-07]`)**: Pre-creating `~/.aws` (`chmod 700`) on `tuxedo2` prevents Docker from auto-creating a `root:root` directory when mounting `~/.aws:/home/ubuntu/.aws:ro` in `geo-etl`; keep `~/.aws/config` and `~/.aws/credentials` at `chmod 600`. `Dockerfile` section `4c` installs AWS CLI v2 `2.44.5` from its versioned archive with strict SHA-256 verification (`ARG AWSCLI_VERSION=2.44.5`, `ARG AWSCLI_SHA256`, `sha256sum -c -`).
- **Docker Build Context Hygiene (`.dockerignore`, `[TOOL-DEVEX-07]`, `[REG-EXP-04]`)**: Root `.dockerignore` excludes `.git`, Python/mypy/pytest caches, `tmp`, `data`, `qgis_profile`, `override/*.ini`, `.env`/`.env.*`, `.aws`, and IAM key/CSV material (`*.pem`, `*.key`, `*accessKeys*.csv`, `*credentials*.csv`) across `geo-etl`, `qgis`, and offline `geo-sandbox` builds, while deliberately avoiding a bare `*.csv` rule so `config/csv/*.csv` and `requirements*.txt` remain available inside the build context.

---

## 2. Storage Architecture & `/datadisk` Layout (`4` DAGs / `29`-Stage Multi-DAG V3: `9 OVERTURE + 9 INFRA + 7 ISO + 4 EXPORTS`)
- **Symlink Design**: `./data` points to `/datadisk/geo-etl-data`, protecting root OS disk space while keeping relative paths (`./data/...`) portable across Git and Docker.
- **Directory Layout in `/datadisk/geo-etl-data/`**:
  - `in/` (strict `:ro` immutable raw inputs + `overture_v3` Bronze/Derived Data Lake):
    - `osm/<osm_release>/*.osm.pbf` and `gtfs/<operator>/<release>/` (zero compiled artifacts; `transit_baseline/`, `gtfs_patched/`, `valhalla_tiles/`, and `valhalla_cache/` live under `data/infra/`).
    - `overture/` (`overture_v3` Data Lake `[REG-DL-03]`):
      - `active -> <active_release>` (atomic relative symlink swapped under POSIX `LOCK_EX`),
      - `.overture_swap.lock` (POSIX `fcntl.flock` lock chained after `infra_swap_lock` to prevent deadlocks),
      - `.staging/` (ephemeral atomic download staging area cleaned after commit),
      - `manifests/overture_manifest.json` (active pointer `schema_version = "overture_v3"`, `active_release`, `revision_id`, `previous_revision_id`),
      - `manifests/releases/<release>.json` (release-wide inventory across all indexed datasets),
      - `manifests/revisions/OVERTURE_REV_<TS>_<release>.json` (immutable promotion/bootstrap snapshots for $O(1)$ rollback),
      - `<release>/<dataset>/{dataset_manifest.json (raw Bronze schema_version="overture_v1"), overture_diff_report.json, raw_*.parquet, derived/{divisions,profiles,morphology,routing}/}` (precomputed Overture V3 layers consumed directly by `INFRA` and `ISO`).
  - `runs/`: DAG-partitioned timestamped Time Capsule execution directories (`data/runs/iso/ISO_<datetime>_<release>_<dataset>_<toi>/`, `data/runs/infra/INFRA_<datetime>_<osm>_<gtfs>_<toi>/`, `data/runs/overture/OVERTURE_<datetime>_<release>_<dataset>/`, and `data/runs/exports/EXP_<datetime>_<release>_<dataset>_<toi>_<catalog>/`, resolved via `core/utils/dag/dag_run_paths.py` with dual-read fallback and `make runs-migrate`) across the **`4` DAGs / `29`-stage Multi-DAG V3 (`9 OVERTURE + 9 INFRA + 7 ISO + 4 EXPORTS`, `0` HTTP Valhalla calls in `ISO` & `EXPORTS`)** (`[GLOBAL-ARC-4]`, `[GLOBAL-ARC-52]`, `[REG-GEN-SRC-01]`):
    - `<idx:02d>_<id>/`: Stage output directory (e.g., `ISO`: `15_enrich_gtfs_layer_res12/`, `21_build_daas_index_res12/`, `25_build_pyramid_poles_nms/`, `31_prep_targets_0d_point/`, `37_backprop_tt_edges_res12/`, `38_compute_tt_matrix_res12/`, `52_build_wide_feature_table_res12/`; `OVERTURE`: `00_overture_fetch_raw/` .. `48_overture_build_road_network/`, `50_overture_build_morphology_store/`, `58_overture_build_habitable_origins/`, `60_overture_build_routing_targets/`; `INFRA`: `00_infra_audit_drop/` .. `40_infra_build_isochrones_res9/`, `45_infra_build_transit_isochrones/`, `50_infra_build_routing_pillars/`, `55_infra_build_transit_probes/`; `EXPORTS`: `10_exp_build_canonical_packs/`, `20_exp_build_rollups_and_gis/`, `30_exp_assemble_portal_kits_and_map/`, `40_exp_validate_sandbox_and_publish/`) containing:
      - Stage output GeoParquet / Parquet files sorted in Z-Order (`[GLOBAL-ARC-50]`),
      - `reports/01_report_*.txt` and `reports/audit_*.parquet` (Parquet-First analytical stage reports),
      - `audit/audit_schema_<id>.txt` and `audit/audit_samples_<id>.txt` (continuous streamed pure-ASCII vertical schema and hydrated samples audit `[TOOL-AUDIT-00]`).
    - `yaml/`: Consolidated `pipeline.yaml`, `specs.yaml`, and `parquet_contracts.yaml` frozen at run startup (`[GLOBAL-ARC-4]`).
    - `csv/`: Consolidated `*_cfg.csv` (`28` parametric SSOT tables with non-destructive `<stage>.override.<pk>` rules applied by `consolidate_run_csv_configs`).
    - `md/`: Frozen Markdown documentation (`README.md` and all `30` guides under `docs/guides/{infra,theory,ssot_csv,pipeline_iso,qa_and_exports,devex_batch}/*.md`; zero HTML compilation and zero `html/` directory).
    - `settings.ini`, `dag_routing_audit.txt`, `execution_<run_id>.txt`, and `logs/telemetry_{heartbeats,events}.parquet`: Exact effective INI snapshot, upstream fallback routing table, 9-column 3-container ASCII execution summary transcript (real-time compact stream rewritten atomically at run end), and ZSTD Parquet telemetry tables (`[GLOBAL-ARC-46]`).
  - `batches/`: Unified headless batch execution queues (`batch_queue.parquet`, `ISO_<ts>_lot<N>/`, `[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`).
  - `infra/` (`infra_v3` + `h3_res6_v3` partitioned cache): Compiled infrastructure artifacts (`gtfs_patched/`, `transit_baseline/<gtfs_bundle_hash>/`, `valhalla_tiles/<tiles_hash>/`, `valhalla_cache/.../h3_res6_v3/`, `manifests/infra_manifest.json`, `manifests/revisions/INFRA_REV_*.json`); `data/infra/valhalla_tiles/active` is mounted read-only (`:ro`) to `/custom_files` for Dual-Valhalla.
- **Workspace Metadata & Validation Sanctuary (`./tmp/`)**:
  - `tmp/repo_tree.txt`: AST symbol tree and fractal line-budget map (`make tree`), synchronized and verified against `[REPO TREE DRIFT]` by `tools/audit_workspace.py` (`[GLOBAL-ARC-31]`, `[TOOL-DEVEX-04]`).
  - `tmp/.check_qa_stamp.json`: Atomic Git-tree SHA-256 stamp written by `tools/check_qa.py` upon a full `4/4 OK` run, unlinked immediately on `FAIL`, and purged by `make clean`. Verified in `< 0.2 s` via `python3 tools/check_qa.py --check-stamp` inside `run_batch.sh` (`[SKIP QA STAMP]`) to avoid redundant post-run `make check-q` executions (`[TOOL-DEVEX-01]`, `[TOOL-DEVEX-04]`).
  - Mission closure reports reside exclusively inside each batch capsule (`data/batches/<BATCH_ID>/<seq>__<id>_<slug>/final_report.md`). On-demand manual exports (`make export-validate` -> `tmp/validation_<run_id>.txt`, `make batch-export-reports` -> `tmp/batch_reports_last_<N>.txt`, `make export`) and QA failure diagnostics (`tools/check_qa.py` -> `tmp/last_error_report.txt`) remain unchanged.

---

## 3. Unified Batch Scheduler & Antigravity CLI Workflow (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`)

1. **One-Time Interactive OAuth Login (Google AI Ultra via `agy`)**:
   Ensure `~/.gemini` is a directory on `tuxedo2`, start the container, and complete the interactive `agy` login & color scheme wizard once:
   ```bash
   mkdir -p ~/.gemini
   docker compose up -d --build geo-etl
   docker exec -it geo-etl agy
   # 1. Select "1. Google OAuth" and complete browser authentication.
   # 2. Press Enter on the color scheme onboarding screen until the chat prompt appears, then exit (Ctrl+C).
   ```
   The OAuth credentials and `~/.gemini/antigravity-cli` state (`gemini-4-neon-high` for `inv`, `gemini-4-neon-medium` for `run`) are persisted on `tuxedo2` in `~/.gemini/`.

2. **Mission Drafts & Unified Batch Queue (`docs/missions/` & `orchestrator/tools/batch_scheduler.py`)**:
   Autonomous engineering missions are authored as Markdown drafts under `docs/missions/` — split between Git-tracked generic recurring missions (`001`–`049`: dynamic catalog with `0` generic `WRITE_COMMIT`, majority `READ_ONLY_PLAN` including `001` pre-flight `om_targets=`, `006` CLI/CQRS, `018` hygiene & `025` quasi-E2E + `024` `READ_ONLY`, zero hardcoded/obsolete counters) and gitignored one-shot missions (`050`–`999`, manual or auto-spawned `WRITE_COMMIT` at `spawn_depth=1`) — and orchestrated in FIFO/Depth-First order by `make batch-plan` (`orchestrator/tools/batch_scheduler.py`, `[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`) as the sole canonical entrypoint (including single-mission runs such as `make batch-plan ids="095"`). `orchestrator/tools/agy_run.py` acts strictly as an internal PTY runner invoked by `run_batch.sh` with mandatory capsule paths (`--prompt-file`, `--log-file`, `--raw-log-file`, `--report-file`), enforcing the strict Single-Writer log contract and dynamic EOF pagination over `tmp/repo_tree.txt` across `docs/prompts/{inv,run}.txt` and `docs/ssot/prompt_initio.txt`:
   - Phase `inv` (`gemini-4-neon-high`): Read-only forensic investigation and calibration of an isolated mutable copy of `prompt_initio.txt` inside the batch capsule (`data/batches/<BATCH_ID>/<seq>__<id>_<slug>/prompt_initio.txt`), leaving the Git-tracked static template `docs/ssot/prompt_initio.txt` strictly immutable.
   - Phase `run` (`gemini-4-neon-medium`): Direct in-place disk remediation from the isolated `prompt_initio.txt` copy (for `WRITE_COMMIT`), `4/4 OK` QA validation (`tools/check_qa.py`), iso-perimeter ETL replay, and capsule closure report `data/batches/<BATCH_ID>/<seq>__<id>_<slug>/final_report.md`.
   - Header-driven mission modes & mode-aware `TARGET_RUNS` hydration (`BatchRunsMixin.hydrate_draft_target_runs()`, SSOT in `meta_prompt.yaml` `auto_spawn_read_only_contract`, `[TOOL-DEVEX-07]`):
     - `MODE: READ_ONLY` (`MUTATIONS: FORBIDDEN`): Pure diagnostic audit executed in monophase (`inv_read -> final_report.md`, `[SKIP RUN MONOPHASE]`, `COMMIT_SHA="READ_ONLY"`, clean Git guard, read-only `TARGET_RUNS` inspection without ETL commands, no `AUTO_PLAN_MANIFEST` injection; legacy reports with an inline manifest still auto-spawn).
     - `MODE: READ_ONLY_PLAN` (`MUTATIONS: FORBIDDEN`): Plan-and-Execute audit executed in monophase (`inv_plan -> final_report.md`, `[SKIP RUN MONOPHASE]`, with thin backwards-compatible `run_plan` fallback; `COMMIT_SHA="READ_ONLY_PLAN"`, clean Git guard, `TARGET_RUNS` commands scoped for propagation into child `WRITE_COMMIT` `validation_cmd` only, automatic SSOT injection of `{AUTO_PLAN_BLOCK}` from `meta_prompt.yaml`, Fail-Fast at `EXIT 0` if `AUTO_PLAN_MANIFEST_START` is missing).
     - `MODE: WRITE_COMMIT` (`MUTATIONS: ALLOWED`): Direct in-place remediation without `AUTO_PLAN_MANIFEST` injection (`draft.md` header takes strict precedence, mandatory iso-perimeter replay commands hydrated when pipeline code is impacted).

3. **Native Antigravity CLI & Batch Scheduler Commands**:
   ```bash
   # 1. Deterministic read-only investigation probes (cli_investigation_routing; note: rg is absent from geo-etl)
   make impact target=<path|symbol|TAG> [max_bytes=4096]
   make schema-probe stage=<stage_id> [run=...] [dag=...] [max_bytes=4096]
   make capsule-inspect [run=...] [dag=iso|infra|overture|exports] [compare=...]
   # Pipeline validation replays use the canonical double sentinel ([TOOL-DEVEX-17]):
   # brussels_ring2_res6 (82t) + westhoek_rural_ring1_res6 (60t) = 142 H3 Res 6 tiles (0 overlap, dataset=benelux_border_corridor)
   make capsule-audit [run=...]
   make sql-probe stage=<stage_id> [sample_blocks=5]
   make metrics-summary [backfill=1] [dag=...] && make metrics-forecast [toi=...] [tiles=N]
   make sources-discover [toi=...] && make overture-schema-check [release=...] [dataset=...]

   # 1b. Read-only Git forensics probes (git_forensics_routing; 0 Git mutation)
   git status -sb && git log --oneline -n 20 && git diff --stat && git show --stat <sha>

   # 2. Fast intermediate Fail-Fast QA loop (< 4.5s sync: headers, dirty fractal, targeted mypy, filtered pytest)
   make check-fast [files="..."] [k="..."]

   # 3. Synchronize 1-line path headers, regenerate tmp/repo_tree.txt, run the final 4-stage QA Tollgate
   #    (1. WORKSPACE + [REPO TREE DRIFT], 2. FRACTAL, 3. MYPY, 4. PYTEST) and verify the QA stamp (< 0.2s)
   python tools/sync_headers.py && make tree && make budget && make check-q
   python3 tools/check_qa.py --check-stamp

   # 4. Plan & auto-start/queue single or multi-mission headless batches (sole canonical entrypoint, FIFO auto-queue)
   make batch-plan ids="095"
   make batch-plan ids="001" om_targets="003,015" no_start=1
   make batch-status
   make batch-archive lot="1-55" [dry_run=1]
   make batch-export-reports [lot="..."] # Default: last finished lot -> tmp/batch_reports_last_1.txt
   make batch-cancel id=<batch_id>
   make batch-stop
   ```

4. **Headless Detached Worker Execution (`[TOOL-DEVEX-07]`)**:
   `make batch-plan` spawns a detached background worker inside `geo-etl` (via `nohup` / PTY runner without requiring an attached interactive terminal) that drains queued batches sequentially and persists state atomically to `data/batches/batch_queue.parquet`. Use `make batch-export-reports [lot="..."]` (default: last finished lot, or `lot="48,49,50"` / `out=<path>`) to aggregate the `batch-status` header, per-lot `BATCH DETAIL` tables, and chronological `final_report.md` (with `audit_report.md` fallback) into `tmp/batch_reports_last_1.txt` (or `tmp/batch_reports_lots_*.txt`).

---

## 4. Remote-SSH & Docker-out-of-Docker (DooD) Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `additional privileges requested: pass "--allow=fs.read=/tmp/devcontainercli-..."` | `docker buildx bake` blocks reading the temporary Dockerfile in `/tmp` during Rebuild. | Export `COMPOSE_BAKE=false` in `~/.bashrc` and `~/.profile` on `tuxedo2`, and set `"updateRemoteUserUID": false` in `devcontainer.json`. |
| Valhalla volumes missing or mounted from `/home/roland` | `${PWD}` in Remote-SSH resolves to `$HOME` instead of the project folder. | Set `HOST_PWD=/home/roland/Projets/geo-etl` in `.env` and use `HOST_PWD=${HOST_PWD}` in `docker-compose.yml`. |
| `permission denied at unix:///var/run/docker.sock` | Container lacks permissions on host Docker socket. | Match `group_add` in `docker-compose.yml` with `stat -c '%g' /var/run/docker.sock` on `tuxedo2`, or run `sudo chmod 666 /var/run/docker.sock`. |
| Pipeline freezes at `0.39% CPU` with `450+ PIDs` during `overture_build_morphology_store` or `infra_build_isochrones_res9` | `ProcessPoolExecutor` using default POSIX `fork()` in a multi-threaded DuckDB/PyArrow parent process. | Always pass `mp_context=multiprocessing.get_context("spawn")` to `ProcessPoolExecutor` and set `pa.set_cpu_count(1)`, `pa.set_io_thread_count(1)`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, and `PRAGMA threads=1` inside workers (`[GLOBAL-ARC-48]`). |
| `BrokenProcessPool` (OOM) or memory spike during `overture_build_morphology_store`, `infra_build_isochrones_res9`, or `build_wide_feature_table_res12` | Unbounded worker batch size, unsorted Parquet reads, or unthrottled per-worker `memory_limit` (or Dual-Valhalla left running during `OVERTURE`/`ISO` v3). | Stop Dual-Valhalla before `OVERTURE`/`ISO` v3 (`make valhalla-stop`, `[OPS-VALHALLA-MEM]`), enforce physical Z-Order sorting on `h3_res12` / `origin_res11` (`[GLOBAL-ARC-50]`), use phased `DROP TABLE` + flush (`overture_build_morphology_store`), and let `core/engine.py` cap worker RAM (`[GLOBAL-ARC-42]`). |
| `the input device is not a TTY` during `cron` or headless execution | `docker exec -it` invoked from a non-interactive daemon. | Use `make batch-plan` / `make batch-status` which route through `EXEC_PY_HEADLESS` (`docker exec -i`). |
| `[OfflineError]: Error: OfflineError (No route to host)` / `Remote - SSH: Session Troubleshooting` | Connecting via raw IP `192.168.129.20` (bypassing `Host tuxedo2`), IPv6/dual-stack (`::1`) or secondary route returning `EHOSTUNREACH` before IPv4 fallback, dynamic SOCKS forwarding (`-D`), stale `ControlMaster` socket or `~/.vscode-server/bin/*` builds, or Exec Server error aggregation in `ms-vscode-remote.remote-ssh`. | Apply the hardened `Host tuxedo2 192.168.129.20` stanza (Section 1, Step 2), disable `remote.SSH.enableDynamicForwarding` (and `remote.SSH.useExecServer` if persistent), and clean up stale VS Code Server builds on `tuxedo2` (see dedicated runbook below). |

### Remote - SSH: Session Troubleshooting (`[OfflineError]: Error: OfflineError (No route to host)`)

- **Root-Cause Mechanism**: `[Session Summary]` in `ms-vscode-remote.remote-ssh` flushes any `No route to host` (`EHOSTUNREACH`) stderr event recorded during SSH bootstrap or tunnel setup right after `Exec server ... created and cached`, opening the `Remote - SSH: Session Troubleshooting` tab even when the IPv4 tunnel and Dev Container attachment succeed seconds later.
- **Step 1 — Targeted Diagnostics (`tuxedo1`)**: Temporarily enable `"remote.SSH.logLevel": "trace"` in VS Code User Settings, inspect `Output > Remote - SSH` right before `Remote server is listening on port ...`, and verify routing and the raw SSH handshake:
  ```bash
  ip route get 192.168.129.20 && ip -6 route && ssh -vvv -o ControlMaster=no roland@192.168.129.20 true
  ```
- **Step 2 — Harden `~/.ssh/config` (`tuxedo1`)**: Apply the hardened `Host tuxedo2 192.168.129.20` stanza from Section 1 (`AddressFamily inet`, `ControlMaster no`, `ForwardAgent yes`, `ServerAliveInterval 60`, `ServerAliveCountMax 3`, `TCPKeepAlive yes`) and open the remote workspace via the `tuxedo2` host alias.
- **Step 3 — VS Code User Settings Escalation (`tuxedo1`)**: Configure `"remote.SSH.enableDynamicForwarding": false` and `"remote.SSH.localServerDownload": "auto"` (try `"always"` if needed):
  ```json
  {
    "remote.SSH.enableDynamicForwarding": false,
    "remote.SSH.localServerDownload": "auto"
  }
  ```
  If the troubleshooting tab still opens under Exec Server mode, disable Exec Server (or pin an earlier `ms-vscode-remote.remote-ssh` release):
  ```json
  {
    "remote.SSH.useExecServer": false
  }
  ```
- **Step 4 — Server-Side Cleanup (`tuxedo2`) & Dev Container Hygiene**: Run `Remote-SSH: Kill VS Code Server on Host` from the VS Code Command Palette on `tuxedo1`, verify listening sockets and prune obsolete historical commit directories under `~/.vscode-server/bin/` on `tuxedo2` (keeping only the active commit):
  ```bash
  ss -tlnp
  ls -la ~/.vscode-server/bin/
  ```
  Keep `.devcontainer/devcontainer.json` free of dead `forwardPorts` and reuse the Dev Containers forwarded `SSH_AUTH_SOCK` socket without spawning an orphan `ssh-agent` process.
