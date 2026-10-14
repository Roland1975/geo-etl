# README.md
# VERSION ID: 04

# Geospatial ETL & QGIS Unified Environment

## 0. Zero-to-Hero Bare-Metal Setup (`tuxedo1` Client & `tuxedo2` Headless Server)

Use this checklist to rebuild the entire distributed environment from scratch on fresh TUXEDO OS installations.

### Architecture Overview
- **`tuxedo1` (Workstation / Thin Client)**: Runs VS Code UI (Remote-SSH) and local QGIS (reading results over CIFS/SMB).
- **`tuxedo2` (Headless Compute Server - `192.168.129.20`)**: Ryzen 9 9950X / 128 GB RAM. Runs SSH daemon, Docker Engine, `/datadisk` storage, and all containers (`geo-etl`, `valhalla`).

### Step 1: Prepare `tuxedo2` (Headless Server)
1. **System packages & SSH Server**:
   ```bash
   sudo apt update && sudo apt install -y openssh-server git make curl cifs-utils samba
   sudo systemctl enable --now ssh
   ```
2. **Mount High-Capacity Storage (`/datadisk`)**:
   Ensure the secondary NVMe/SSD is mounted at `/datadisk` in `/etc/fstab` and owned by `roland`:
   ```bash
   sudo mkdir -p /datadisk/geo-etl-data
   sudo chown -R roland:roland /datadisk
   ```
3. **Install Docker Engine & Configure Socket Group (DooD)**:
   Install Docker Engine + Compose plugin, add `roland` to the `docker` group, and retrieve the socket GID:
   ```bash
   sudo usermod -aG docker roland
   stat -c '%g' /var/run/docker.sock
   # Note this GID (e.g., 984) -> must match 'group_add' in docker-compose.yml
   ```
4. **Disable Buildx Bake (Critical for VS Code Dev Containers)**:
   Prevent `docker buildx bake` from blocking temporary `/tmp` Dockerfiles during VS Code Rebuilds:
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
   Set Samba password and restart:
   ```bash
   sudo smbpasswd -a roland && sudo systemctl restart smbd
   ```

### Step 2: Prepare `tuxedo1` (Client Workstation)
1. **SSH Key-Based Authentication (Passwordless to `tuxedo2` & Git)**:
   ```bash
   ssh-keygen -t ed25519
   ssh-copy-id roland@192.168.129.20
   ```
   *Also copy `~/.ssh/id_ed25519` to `tuxedo2:~/.ssh/` so the container on `tuxedo2` can authenticate with Git.*
   Configure `~/.ssh/config` on `tuxedo1`:
   ```sshconfig
   Host tuxedo2
       HostName 192.168.129.20
       User roland
       ForwardAgent yes
   ```
2. **Mount `tuxedo2:/datadisk` via CIFS on `tuxedo1`**:
   Install `cifs-utils`, create `/datadisk` on `tuxedo1`, and add to `/etc/fstab`:
   ```fstab
   //192.168.129.20/datadisk /datadisk cifs credentials=/home/roland/.smbcredentials,uid=1000,gid=1000,iocharset=utf8,_netdev,noperm 0 0
   ```
   Mount share: `sudo mount -a`.
3. **VS Code Extensions on `tuxedo1`**:
   Install **Remote - SSH** (`ms-vscode-remote.remote-ssh`) and **Dev Containers** (`ms-vscode-remote.remote-containers`).

### Step 3: Clone & Initialize Project on `tuxedo2`
```bash
ssh tuxedo2
mkdir -p ~/Projets && cd ~/Projets
git clone <YOUR_GIT_REPO_URL> geo-etl
cd geo-etl

# 1. Link /data to /datadisk
rm -rf data && ln -s /datadisk/geo-etl-data data
mkdir -p data/in data/out data/runs data/valhalla_tiles

# 2. Create .env file for DooD volume resolution
echo "HOST_PWD=/home/roland/Projets/geo-etl" > .env

# 3. Verify Docker Compose resolution
docker compose config | grep HOST_PWD
# Expected: HOST_PWD: /home/roland/Projets/geo-etl
```

### Step 4: Connect from `tuxedo1`
1. Open VS Code on `tuxedo1`.
2. Connect to **Remote-SSH: `tuxedo2`** and open `/home/roland/Projets/geo-etl`.
3. Run **Dev Containers: Reopen in Container** (or **Rebuild and Reopen in Container**).

---

## Quick Start (Daily Essential Commands)

**1. Build the unified environment** (First launch or after dependency changes):
```bash
docker compose build geo-etl
```

**2. Launch background services (ETL & Valhalla Routing)**:
```bash
docker compose up -d geo-etl
```

**3. Launch QGIS Desktop Interface**:
* **Remote inspection from `tuxedo1` (Recommended - Case B)**: Open GeoParquet outputs and QGIS projects directly on `tuxedo1` via the `/datadisk/geo-etl-data` CIFS mount, or use X11 forwarding (`ssh -X tuxedo2`).
* **Local display on `tuxedo2` (if monitor attached)**:
  ```bash
  xhost +local:docker && docker compose up -d qgis
  ```
*(Note: QGIS settings and plugins are persisted in `./qgis_profile`).*

---

## Objective
Unified Docker environment combining ETL tools (DuckDB, GDAL) and QGIS Desktop. Uses **Conda-forge** to link GDAL with Apache Arrow for native **GeoParquet** I/O and integrates **H3** spatial indexing.

## Dockerfile Architecture
Based on `condaforge/miniforge3:latest`:
- System graphics libraries (Mesa/GLX) for UI hardware acceleration.
- DuckDB CLI for database operations.
- QGIS and GDAL (Parquet/Arrow enabled) via `conda` to bypass Docker overlayFS bugs.
- Python dependencies via `pip` (default container user `1000:1000` resolves `$HOME` to `/home/ubuntu`).

## First Launch: H3 Toolkit Plugin Setup
1. Open QGIS > **Plugins** > **Manage and Install Plugins...**
2. Install **H3 Toolkit**.
*(Ensure the provider is enabled in **Settings > Options > Processing > Providers**).*

---

## Storage Architecture & `/datadisk` Prerequisite

* **Prerequisite**: A high-capacity storage volume mounted at `/datadisk` is mandatory. Heavy spatial payloads (`.osm.pbf`, routing graphs, GeoParquet runs) exceed standard OS drive capacity.
* **Symlink Design**: `./data` points to `/datadisk/geo-etl-data`, protecting root disk space while keeping relative paths (`./data/...`) portable across Git and Docker.
* **Required Structure in `/datadisk/geo-etl-data/`**:
  - `in/`: Raw inputs (e.g., `osm/2026-09-09/belgium.osm.pbf` and `gtfs/20261002`). *Ensure dates match `config/settings.ini` and `docker-compose.yml`.*
  - `out/` (or `runs/`): DuckDB outputs, H3 grids, and GeoParquet files.
  - `valhalla_tiles/`: Mounted to `/custom_files` for compiled routing tiles.

---

## Remote-SSH & Docker-out-of-Docker (DooD) Technical Reference

Running Dev Containers over SSH (`tuxedo1` $\rightarrow$ `tuxedo2`) with DooD (`/var/run/docker.sock`) triggers two specific behaviors documented below.

### Issue 1: Rebuild Failure (`additional privileges requested` with Buildx Bake)
* **Symptom**: Container rebuild fails with:
  `additional privileges requested: pass "--allow=fs.read=/tmp/devcontainercli-roland/.../Dockerfile-with-features"`.
* **Root Cause**:
  1. Dev Containers generates a temporary `Dockerfile` in `/tmp` to sync host/container UIDs (`--update-remote-user-uid-default on`).
  2. Docker Compose v5.6+ delegates builds to `docker buildx bake` (v0.38+), which blocks reading files outside the project build context (`/home/roland/Projets/geo-etl`).
* **Fix**:
  1. **On `tuxedo2`**: Export `COMPOSE_BAKE=false` in `~/.bashrc` and `~/.profile`.
  2. **In `.devcontainer/devcontainer.json`**: Since `user: "1000:1000"` is fixed in `docker-compose.yml`, disable UID rewriting at the root of `devcontainer.json`:
     ```json
     "updateRemoteUserUID": false,
     ```

### Issue 2: Incorrect `${PWD}` Resolution for DooD Volumes (`HOST_PWD`)
* **Symptom**: `HOST_PWD=${PWD}` in `docker-compose.yml` resolves to `/home/roland` instead of `/home/roland/Projets/geo-etl`, breaking Valhalla DooD volume mounts.
* **Root Cause**: VS Code's SSH server runs `docker compose` from `$HOME` (`/home/roland`), and the shell's built-in `${PWD}` overrides `.env` definitions.
* **Fix**:
  1. Define `HOST_PWD=/home/roland/Projets/geo-etl` in `.env` (kept in Git via `.gitignore`).
  2. Reference `HOST_PWD=${HOST_PWD}` in `docker-compose.yml`.

---

## Operations & Development Commands

### ETL Execution
```bash
docker exec -it geo-etl python main.py
```

### Data Analysis (DuckDB CLI)
```bash
docker exec -it geo-etl duckdb
```
```sql
SELECT * FROM 'data/in/overture_parquet/places.parquet';
SUMMARIZE SELECT * FROM 'data/in/overture_parquet/places.parquet';
```
*(Type `.quit` to exit).*

### System Checks & CI/CD Tollgate
```bash
# Interactive shell
docker exec -it geo-etl bash

# Run Static Analysis (Mypy) & Unit Tests (Pytest)
make test

# Manual fallback:
docker exec -it geo-etl python -m mypy core steps tests tools main.py
docker exec -it geo-etl python -m pytest -v -W ignore::DeprecationWarning
```

### Git Release Workflow
```bash
# Interactive mode
./tools/release.sh

# Direct arguments
./tools/release.sh "Commit message" v0.90
```

### Code Audit Export
Merges codebase files into `data/code_a_auditer_<version>.txt` (ignored by Git):
```bash
make export v=v0.90
# Or directly: ./tools/export_codebase.sh v0.90
```

---

## Multimodal Valhalla Graph (OSM + GTFS)
Source: [https://data.gtfs.be](https://data.gtfs.be)

Valhalla compiles a routable graph combining the OSM road network (`.osm.pbf`) and public transit schedules (GTFS).

### 1. Architectural Decoupling (Transit Baseline)
Since v0.58, GTFS preparation is decoupled from the dynamic ETL. Raw GTFS feeds are pruned once to generate a static **Transit Baseline** (`data/in/transit_baseline/`), used by both Valhalla and ETL Step 1.

**Pruning & "Universal Time Travel Patch" [REG-GEN-DAT-01]**
To prevent Valhalla C++ crashes (`std::bad_array_new_length`) and OOM errors caused by atypical SNCB calendars, `make prep-transit`:
1. Prunes schedules to a single date (`transit_reference_date`).
2. Filters stops spatially (Belgium BBOX).
3. Cascades deletion of orphan trips.
4. Overwrites `calendar.txt` so all surviving trips remain active 24/7 from 2025 to 2030.

```bash
make prep-transit
```

### 2. Valhalla Build Sequence
```bash
make check-valhalla   # 1. Verify raw OSM/GTFS inputs via settings.ini
make clean-valhalla   # 2. Clean cache and fix permissions (UID 59999)
make build-valhalla   # 3. Compile Admin, Tiles, Transit, and extract tar
make start-valhalla   # 4. Start routing API server in background (Port 8002)
```

### 3. DevContainer & Docker Socket Permissions (DooD)
The `geo-etl` container controls the host Docker daemon via `/var/run/docker.sock`.

* **Method 1: Permanent (`docker-compose.yml`)**
  Bind the host `docker` group GID (check on `tuxedo2` via `stat -c '%g' /var/run/docker.sock`):
  ```yaml
  user: "1000:1000"
  group_add:
    - "984"
  ```
* **Method 2: Manual Fallback (Host)**
  If permissions fail after a GID change, run on `tuxedo2` (resets on reboot):
  ```bash
  sudo chmod 666 /var/run/docker.sock
  ```

### 4. Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `additional privileges requested: pass "--allow=fs.read=/tmp/devcontainercli-..."` | `docker buildx bake` blocks reading the temporary Dockerfile in `/tmp` during Rebuild. | Add `export COMPOSE_BAKE=false` to `~/.bashrc` and `~/.profile` on `tuxedo2`, and set `"updateRemoteUserUID": false` in `devcontainer.json`. |
| Valhalla volumes missing or mounted from `/home/roland` | `${PWD}` in Remote-SSH resolves to `$HOME` instead of the project folder. | Set `HOST_PWD=/home/roland/Projets/geo-etl` in `.env` and use `HOST_PWD=${HOST_PWD}` in `docker-compose.yml`. |
| `permission denied at unix:///var/run/docker.sock` | Container lacks permissions on host Docker socket. | Match `group_add` in `docker-compose.yml` with `stat -c '%g' /var/run/docker.sock` on `tuxedo2`, or run `sudo chmod 666 /var/run/docker.sock`. |
| `std::bad_array_new_length` during Transit build | Corrupted or empty GTFS calendar. | Run `make prep-transit` to apply the universal `calendar.txt` patch before building. |
| `timezones.sqlite: No such file or directory` | OverlayFS permission conflict or missing folder. | Run `make clean-valhalla` to recreate `timezone_data` with UID 59999. |
| Container `OOM Killed` during `build-transit` | RAM exhausted by unpruned `stop_times`. | Ensure `transit_reference_date` is set in `settings.ini` to prune GTFS to a single day. |
| Valhalla network error during Step 4 | Valhalla HTTP server is still loading tiles into RAM. | Wait a few seconds after `make start-valhalla` or check `docker compose logs -f valhalla`. |

## H3 Viewer
[https://cellandshape.com/h3-viewer](https://cellandshape.com/h3-viewer#g=1.N4IgbiBcCMA0IGMCmAbFVQGcCemAuSAtlCABYDMI8KSYqU0ADPJqkggQCZQDaAugF94YAJZIA7hkRIAdgQBOvACwA6cgDYArACYNATnLkA7ND0AOE7E2MVZ6NCUm9O9drNKlfeAC8A9r+IYVW0lRiM9Z3VwpXUIgQEgA)

---

## AI Collaboration Workflow: /PROTO vs /PROD

### 1. Prototype Mode (`/PROTO`)
**Goal:** Rapid prototyping and exploration. Suspends SSOT YAML constraints, `pytest` generation, and `[REG-X]` tags. Returns raw executable SQL/Python snippets.

*Example:*
> "**/PROTO** Write a simple DuckDB query using `ST_ConcaveHull` on Feature Store H3 cells, ignoring water cells."

### 2. Consolidation Mode (`/PROD`)
**Goal:** Industrialization and strict governance. Injects `[GLOBAL-ARC-X]` tags, Fail-Fast error handling, `ContractMockBuilder` unit tests, and updates SSOT YAML contracts.

*Example:*
> "**/PROD** Integrate this query into `logic_step_4.py`, add unit tests for water rejection, and update YAML specs."