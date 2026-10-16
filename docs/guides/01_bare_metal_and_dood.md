# docs/guides/01_bare_metal_and_dood.md
# VERSION ID: 03

# Bare-Metal Setup (`tuxedo1` & `tuxedo2`), Storage & Docker-out-of-Docker Reference

## 1. Distributed Hardware Architecture
- **`tuxedo1` (Workstation / Thin Client)**: Runs VS Code UI (Remote-SSH) and local QGIS Desktop (reading GeoParquet outputs over CIFS/SMB).
- **`tuxedo2` (Headless Compute Server - `192.168.129.20`)**: AMD Ryzen 9 9950X (16 Physical Cores / 32 Threads) / 128 GB RAM (123.2 GiB usable). Runs SSH daemon, Docker Engine, `/datadisk` NVMe storage, and all containers (`geo-etl`, `valhalla`).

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
   Configure `~/.ssh/config` on `tuxedo1`:
   ```sshconfig
   Host tuxedo2
       HostName 192.168.129.20
       User roland
       ForwardAgent yes
   ```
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
mkdir -p data/in data/out data/runs data/valhalla_tiles ~/.gemini
echo "HOST_PWD=/home/roland/Projets/geo-etl" > .env
```

---

## 2. Storage Architecture & `/datadisk` Layout
* **Symlink Design**: `./data` points to `/datadisk/geo-etl-data`, protecting root OS disk space while keeping relative paths (`./data/...`) portable across Git and Docker.
* **Directory Layout in `/datadisk/geo-etl-data/`**:
  - `in/`: Raw inputs (`osm/2026-09-09/belgium.osm.pbf`, `gtfs/20261002`, `overture/`) and fallback sanctuaries (`<id>_stable/`).
  - `runs/`: Timestamped execution capsules (`ISO_YYYYMMDDTHHMMSS/<idx>_<id>/`) and nightly LLM reports (`night_audits/`).
  - `valhalla_tiles/`: Mounted to `/custom_files` for compiled Valhalla routing tiles.

---

## 3. Nightly Headless Auditor (`[TOOL-DEVEX-04]`) — Antigravity CLI (`agy`) OAuth & Cron Setup

1. **One-Time Interactive OAuth Login (Google AI Ultra via `agy`)**:
   Ensure `~/.gemini` is a directory on `tuxedo2`, start the container, and complete the interactive `agy` login & color scheme wizard once:
   ```bash
   mkdir -p ~/.gemini
   docker compose up -d --build geo-etl
   docker exec -it geo-etl agy
   # 1. Select "1. Google OAuth" and complete browser authentication.
   # 2. Press Enter on the color scheme onboarding screen until the chat prompt appears, then exit (Ctrl+C).
   ```
   The OAuth credentials and `~/.gemini/antigravity-cli` state (`gemini-4-argon-high` with `--effort high`) are persisted on `tuxedo2` in `~/.gemini/`.

2. **Manual Verification & Night Inbox**:
   - Add optional architectural questions in `docs/night_questions.md`.
   - Test a single mission or full audit:
     ```bash
     make night-audit missions="mission_1,inbox"
     make night-audit
     ```

3. **Automated Nightly Cron Job (`crontab -e` on `tuxedo2`)**:
   Uses `make night-audit` (`docker exec -i` without `-t`) so `cron` executes cleanly without a TTY:
   ```cron
   0 2 * * * cd /home/roland/Projets/geo-etl && /usr/bin/make night-audit >> /datadisk/geo-etl-data/night_audit_cron.log 2>&1
   ```

---

## 4. Remote-SSH & Docker-out-of-Docker (DooD) Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `additional privileges requested: pass "--allow=fs.read=/tmp/devcontainercli-..."` | `docker buildx bake` blocks reading the temporary Dockerfile in `/tmp` during Rebuild. | Export `COMPOSE_BAKE=false` in `~/.bashrc` and `~/.profile` on `tuxedo2`, and set `"updateRemoteUserUID": false` in `devcontainer.json`. |
| Valhalla volumes missing or mounted from `/home/roland` | `${PWD}` in Remote-SSH resolves to `$HOME` instead of the project folder. | Set `HOST_PWD=/home/roland/Projets/geo-etl` in `.env` and use `HOST_PWD=${HOST_PWD}` in `docker-compose.yml`. |
| `permission denied at unix:///var/run/docker.sock` | Container lacks permissions on host Docker socket. | Match `group_add` in `docker-compose.yml` with `stat -c '%g' /var/run/docker.sock` on `tuxedo2`, or run `sudo chmod 666 /var/run/docker.sock`. |
| Pipeline freezes at `0.39% CPU` with `450+ PIDs` during `build_entity_store`, `polyfill_isochrones` or `smooth_isochrones` | `ProcessPoolExecutor` using default POSIX `fork()` in a multi-threaded DuckDB/PyArrow parent process. | Always pass `mp_context=multiprocessing.get_context("spawn")` to `ProcessPoolExecutor` and set `pa.set_cpu_count(1)` inside workers (`[GLOBAL-ARC-48]`). |
| `BrokenProcessPool` (OOM) | Worker duplication on `parent_h3_cell` or unthrottled per-worker `memory_limit`. | Partition `smooth_isochrones` and `compute_metrics` on contiguous `origin_h3_cell` ranges (`[GLOBAL-ARC-50]`) and let `core/engine.py` cap worker RAM (`[GLOBAL-ARC-42]`). |
| `the input device is not a TTY` during `cron` execution | `docker exec -it` invoked from a non-interactive `cron` daemon. | Use `make night-audit` which routes through `EXEC_PY_HEADLESS` (`docker exec -i`). |