# README.md
# VERSION ID: 06

# Geospatial ETL & QGIS Unified Environment

## 0. Zero-to-Hero Bare-Metal Setup (`tuxedo1` Client & `tuxedo2` Headless Server)

Use this checklist to rebuild the entire distributed environment from scratch on fresh TUXEDO OS installations.

### Architecture Overview
- **`tuxedo1` (Workstation / Thin Client)**: Runs VS Code UI (Remote-SSH) and local QGIS (reading results over CIFS/SMB).
- **`tuxedo2` (Headless Compute Server - `192.168.129.20`)**: Ryzen 9 9950X (16 Physical Cores / 32 Threads) / 128 GB RAM (123.2 GiB usable)[cite: 1]. Runs SSH daemon, Docker Engine, `/datadisk` storage, and all containers (`geo-etl`, `valhalla`)[cite: 1].

### Step 1: Prepare `tuxedo2` (Headless Server)
1. **System packages & SSH Server**:
   ```bash
   sudo apt update && sudo apt install -y openssh-server git make curl cifs-utils samba
   sudo systemctl enable --now ssh
   ```
2. **Mount High-Capacity Storage (`/datadisk`)**:
   Ensure the secondary NVMe/SSD is mounted at `/datadisk` in `/etc/fstab` and owned by `roland`[cite: 1]:
   ```bash
   sudo mkdir -p /datadisk/geo-etl-data
   sudo chown -R roland:roland /datadisk
   ```
3. **Install Docker Engine & Configure Socket Group (DooD)**:
   Install Docker Engine + Compose plugin, add `roland` to the `docker` group, and retrieve the socket GID[cite: 1]:
   ```bash
   sudo usermod -aG docker roland
   stat -c '%g' /var/run/docker.sock
   # Note this GID (e.g., 984) -> must match 'group_add' in docker-compose.yml
   ```
4. **Disable Buildx Bake (Critical for VS Code Dev Containers)**:
   Prevent `docker buildx bake` from blocking temporary `/tmp` Dockerfiles during VS Code Rebuilds[cite: 1]:
   ```bash
   echo 'export COMPOSE_BAKE=false' >> ~/.bashrc
   echo 'export COMPOSE_BAKE=false' >> ~/.profile
   ```
5. **Expose `/datadisk` via Samba (for `tuxedo1` QGIS access)**:
   Add to `/etc/samba/smb.conf` on `tuxedo2`[cite: 1]:
   ```ini
   [datadisk]
      path = /datadisk
      browseable = yes
      read only = no
      valid users = roland
      force user = roland
      force group = roland
   ```
   Set Samba password and restart[cite: 1]:
   ```bash
   sudo smbpasswd -a roland && sudo systemctl restart smbd
   ```

### Step 2: Prepare `tuxedo1` (Client Workstation)
1. **SSH Key-Based Authentication (Passwordless to `tuxedo2` & Git)**:
   ```bash
   ssh-keygen -t ed25519
   ssh-copy-id roland@192.168.129.20
   ```
   *Also copy `~/.ssh/id_ed25519` to `tuxedo2:~/.ssh/` so the container on `tuxedo2` can authenticate with Git.*[cite: 1]
   Configure `~/.ssh/config` on `tuxedo1`[cite: 1]:
   ```sshconfig
   Host tuxedo2
       HostName 192.168.129.20
       User roland
       ForwardAgent yes
   ```
2. **Mount `tuxedo2:/datadisk` via CIFS on `tuxedo1`**:
   Install `cifs-utils`, create `/datadisk` on `tuxedo1`, and add to `/etc/fstab`[cite: 1]:
   ```fstab
   //192.168.129.20/datadisk /datadisk cifs credentials=/home/roland/.smbcredentials,uid=1000,gid=1000,iocharset=utf8,_netdev,noperm 0 0
   ```
   Mount share: `sudo mount -a`[cite: 1].
3. **VS Code Extensions on `tuxedo1`**:
   Install **Remote - SSH** (`ms-vscode-remote.remote-ssh`) and **Dev Containers** (`ms-vscode-remote.remote-containers`)[cite: 1].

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
1. Open VS Code on `tuxedo1`[cite: 1].
2. Connect to **Remote-SSH: `tuxedo2`** and open `/home/roland/Projets/geo-etl`[cite: 1].
3. Run **Dev Containers: Reopen in Container** (or **Rebuild and Reopen in Container**)[cite: 1].

---

## Quick Start (Daily Essential Commands)

**1. Build the unified environment** (First launch or after dependency changes)[cite: 1]:
```bash
docker compose build geo-etl
```

**2. Launch background services (ETL & Valhalla Routing)**[cite: 1]:
```bash
docker compose up -d geo-etl
```

**3. Launch QGIS Desktop Interface**:
* **Remote inspection from `tuxedo1` (Recommended - Case B)**: Open GeoParquet outputs and QGIS projects directly on `tuxedo1` via the `/datadisk/geo-etl-data` CIFS mount, or use X11 forwarding (`ssh -X tuxedo2`)[cite: 1].
* **Local display on `tuxedo2` (if monitor attached)**[cite: 1]:
  ```bash
  xhost +local:docker && docker compose up -d qgis
  ```
*(Note: QGIS settings and plugins are persisted in `./qgis_profile`).*[cite: 1]

---

## Objective
Unified Docker environment combining ETL tools (DuckDB, GDAL, PyArrow) and QGIS Desktop. Uses **Conda-forge** to link GDAL with Apache Arrow for native **GeoParquet** I/O and integrates **H3** spatial indexing[cite: 1].

## Dockerfile Architecture
Based on `condaforge/miniforge3:latest`[cite: 1]:
- System graphics libraries (Mesa/GLX) for UI hardware acceleration[cite: 1].
- DuckDB CLI for database operations[cite: 1].
- QGIS and GDAL (Parquet/Arrow enabled) via `conda` to bypass Docker overlayFS bugs[cite: 1].
- Python dependencies via `pip` (default container user `1000:1000` resolves `$HOME` to `/home/ubuntu`)[cite: 1].

## First Launch: H3 Toolkit Plugin Setup
1. Open QGIS > **Plugins** > **Manage and Install Plugins...**[cite: 1]
2. Install **H3 Toolkit**[cite: 1].
*(Ensure the provider is enabled in **Settings > Options > Processing > Providers**).*[cite: 1]

---

## Storage Architecture & `/datadisk` Prerequisite

* **Prerequisite**: A high-capacity storage volume mounted at `/datadisk` is mandatory[cite: 1]. Heavy spatial payloads (`.osm.pbf`, routing graphs, GeoParquet runs exceeding 500M rows) exceed standard OS drive capacity[cite: 1, 4].
* **Symlink Design**: `./data` points to `/datadisk/geo-etl-data`, protecting root disk space while keeping relative paths (`./data/...`) portable across Git and Docker[cite: 1].
* **Required Structure in `/datadisk/geo-etl-data/`**:
  - `in/`: Raw inputs (e.g., `osm/2026-09-09/belgium.osm.pbf` and `gtfs/20261002`) and fallback sanctuaries (`alias_*_stable/`)[cite: 1, 4].
  - `out/` (or `runs/`): DuckDB outputs, H3 grids, and GeoParquet files[cite: 1].
  - `valhalla_tiles/`: Mounted to `/custom_files` for compiled routing tiles[cite: 1].

---

## High-Concurrency Scale-Up Architecture (`v0.91`): Workers, `spawn`, C++ Threads & RAM Allocation

Scaling the pipeline to metropolitan and national datasets (e.g., `brussels` with **14,132 routing origins** and **505,167,005 flat H3 rows** across 12 multimodal profiles)[cite: 4] on `tuxedo2` (32 logical threads / 123.2 GiB RAM)[cite: 1] requires a strict distinction between execution units and deterministic mathematical bounds on CPU threads and RAM.

### 1. Reference Hardware Profile (`very_aggressive` in `config/ini/00_global.ini`)
```ini
very_aggressive = {
    "cpu_max_workers": 28,
    "io_max_workers": 128,
    "spatial_batch_size_cpu": 400,
    "spatial_batch_size_io": 250,
    "parquet_row_group_size": 25000,
    "max_memory_per_thread": "12GB",
    "max_memory_global": "64GB"
}
```

### 2. Taxonomy of a "Worker": Thread vs. Spawned Process vs. C++ Engine Thread
The codebase uses three distinct concurrency primitives that must never be confused:

1. **Python Thread Worker (`ThreadPoolExecutor`)**:
   - **What it is**: A lightweight POSIX thread created inside the **single parent `MainProcess`** (shares the same OS PID, virtual memory space, and Python GIL).
   - **Where it is used**:
     - **Alias 25 (`valhalla_worker_X`)**: 128 concurrent threads waiting on HTTP network sockets (`requests`)[cite: 1].
     - **Alias 30 (`metrics_worker_X`)**: 28 concurrent threads where each thread triggers a pure C++ DuckDB `COPY (... JOIN ...) TO` query[cite: 1]. Because both `socket.recv()` and DuckDB's C++ execution engine release the Python GIL, `ThreadPoolExecutor` achieves full concurrency without multi-process overhead.
     - **Alias 10 & Alias 15 (`exec_idx_...` / `exec_flt_...`)**: 8 concurrent threads (one per active Overture/GTFS schema)[cite: 1].

2. **Spawned OS Process Worker (`ProcessPoolExecutor` with `mp_context="spawn"`)**:
   - **What it is**: A completely independent **OS child process** with its own PID, its own private virtual memory space, and its own independent Python interpreter (100% immune to the Python GIL).
   - **Where it is used**: **Alias 26 (`polyfill_worker_X`)** and **Alias 27 (`smooth_worker_X`)**, which execute heavy Python/Cython loops (`h3` polyfill, PyArrow array construction, and `shapely` concave hull triangulations) that would otherwise serialize on the Python GIL in a `ThreadPoolExecutor`[cite: 1].
   - **Internal Thread Confinement inside each Spawned Process**: A spawned process is *not* a single thread by default—if left unthrottled, importing `pyarrow` and `duckdb` inside 28 spawned processes will cause each process to detect 32 host cores and spawn 32 internal C++ threads ($28 \times 32 = 896\text{ threads}$). Therefore, every spawned worker immediately locks its internal C++ engines to **1 thread**:
     ```python
     pa.set_cpu_count(1)
     pa.set_io_thread_count(1)
     # And inside get_duckdb_connection(config, context_id="polyfill_worker_X"):
     conn.execute("PRAGMA threads=1")
     ```

3. **Master DuckDB C++ Threads (`PRAGMA threads=28` in `MainProcess`)**:
   - **What it is**: Native C++ threads managed internally by a single DuckDB connection in `MainProcess` when `context_id` does **not** contain `"worker"` (e.g., final Z-Order `COPY (SELECT * FROM view ORDER BY ...)` assembly, Alias 20 Feature Store, Alias 32 Reduce, Alias 35 Topology, and Continuous Audits).

---

### 3. Why Alias 25 Uses `ThreadPoolExecutor` (128 Threads) Instead of `ProcessPoolExecutor`
Alias 25 (`exec_25_build_isochrones`) is strictly **I/O-bound**: `geo-etl` sends HTTP POST requests to the external `valhalla` C++ container (which does the heavy graph traversal at ~3,100% CPU) and converts the returned GeoJSON into WKB[cite: 1, 2, 3, 4].

Using `ProcessPoolExecutor(max_workers=128, mp_context="spawn")` in Alias 25 would be counterproductive and dangerous for four reasons:
1. **Massive Baseline RAM Overhead (~23 GB wasted)**: Spawning 128 independent OS processes—each loading Python, `duckdb`, the `spatial` extension, `pyarrow`, `shapely`, and `h3`—would consume $128 \times \sim 180\text{ MB} \approx \mathbf{23\text{ GB}}$ of resident RAM before processing a single origin, compared to **3.5 – 3.9 GB total RAM** with 128 threads in `ThreadPoolExecutor`[cite: 2, 4].
2. **Process Creation Latency (1,536 Spawns)**: Recreating 128 fresh `spawn` processes sequentially across all 12 routing profiles ($12 \times 128 = 1,536\text{ processes}$) would add ~15–20 seconds of OS process startup and module import overhead per profile (~3 to 4 minutes of dead time).
3. **DuckDB Memory Fragmentation / OOM Risk**: Allocating 2 GB of DuckDB buffer limit to 128 separate processes would expose the server to a theoretical $128 \times 2\text{ GB} = \mathbf{256\text{ GB}}$ peak, whereas dividing 64 GB by 128 would starve each process to 512 MB.
4. **Zero GIL Bottleneck on Network I/O**: Because `requests` (`urllib3` socket wait) and DuckDB's `COPY` release the GIL in C, 128 Python threads effortlessly saturate all 32 cores of the `valhalla` container while keeping `geo-etl` at ~3.5 GB RAM[cite: 2, 3, 4].

---

### 4. Asymmetric Thread & RAM Calculation Formula (`core/engine.py` — `[GLOBAL-ARC-42]`)
In `core/engine.py`, `get_duckdb_connection(config, context_id)` dynamically inspects `context_id` to prevent both worker pool OOMs ($28 \times 12\text{ GB} = 336\text{ GB}$)[cite: 1] and single-thread bottlenecks on master connections:

- **Case 1 — Isolated Worker Connection (`"worker" in context_id.lower()`)**:
  $$\text{safe\_gb} = \max\left(1, \min\left(\text{max\_memory\_per\_thread}, \left\lfloor \frac{\text{max\_memory\_global}}{\text{cpu\_max\_workers}} \right\rfloor\right)\right)$$
  With `very_aggressive` (`max_memory_global = 64GB`, `cpu_max_workers = 28`, `max_memory_per_thread = 12GB`)[cite: 1]:
  - `PRAGMA memory_limit` is dynamically capped at $\min(12, \lfloor 64 / 28 \rfloor) = \mathbf{2\text{ GB}}$ per worker.
  - `PRAGMA threads` is locked to **`1`**.
  - Worst-case aggregate DuckDB memory across 28 concurrent workers is strictly bounded to $28 \times 2\text{ GB} = \mathbf{56\text{ GB}}$ (leaving > 67 GB of safety margin on `tuxedo2`), with automatic Spill-to-Disk in `data/temp_spill/<context_id>` and immediate folder deletion in `conn.close()`.
- **Case 2 — Master / Reducer / Audit Connection (`"worker" not in context_id.lower()`)**:
  - `PRAGMA memory_limit` is set to **`64GB`** (`max_memory_global`)[cite: 1].
  - `PRAGMA threads` is set to **`28`** (`cpu_max_workers`)[cite: 1], unlocking all 28 C++ threads for final Z-Order Parquet sorting and metadata audits.

---

### 5. Complete DAG Concurrency & Resource Matrix (`very_aggressive` Profile on `brussels`)

| DAG Alias | Concurrency Model (`Executor`) | Spawned Child Processes (`spawn`) | Python Threads in `MainProcess` | C++ Threads per Worker (DuckDB / PyArrow) | Max Total Active Threads | DuckDB RAM Cap per Unit (`memory_limit`) | Theoretical Max RAM Ceiling | Observed Peak RAM (`brussels`) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Alias 05** (`ingest_overture`) | Sequential Master (`MainProcess`) | `0` | `1` | `28` (Master DDB) | `28` | `64 GB` | `64 GB` | ~2.5 GB |
| **Alias 10** (`build_entity_store`) | `ThreadPoolExecutor` (8 schemas) | `0` | `8` | `28` (Shared DDB) | `28–64` | `64 GB` (shared) | `64 GB` | ~6.5 GB |
| **Alias 15** (`filter_entity_store`) | `ThreadPoolExecutor` (8 schemas) | `0` | `8` | `28` (Shared DDB) | `28–64` | `64 GB` (shared) | `64 GB` | ~5.8 GB |
| **Alias 20** (`build_feature_store`) | Sequential Master (`MainProcess`) | `0` | `1` | `28` (Master DDB) | `28` | `64 GB` | `64 GB` | ~4.2 GB |
| **Alias 22** (`isochrone_origins`) | Sequential Master (`MainProcess`) | `0` | `1` | `28` (Master DDB) | `28` | `64 GB` | `64 GB` | ~2.8 GB |
| **Alias 25** (`build_isochrones`) | **Map**: `ThreadPoolExecutor` (`128` I/O)<br>**Reduce**: Master `VIEW` + Z-Order `COPY` | `0`<br>`0` | `128`<br>`1` | `1` DDB / thread<br>`28` (Master DDB) | `128` (I/O wait)<br>`28` (CPU sort) | `2 GB` / worker<br>`64 GB` master | `56 GB` (active)<br>`64 GB` | **3.9 GB** (`geo-etl`)[cite: 2, 4]<br>**5.2 GB** (`valhalla`)[cite: 4] |
| **Alias 26** (`polyfill_isochrones`) | **Map**: `ProcessPoolExecutor` (`28` `spawn`)<br>**Reduce**: Master `VIEW` + Z-Order `COPY` | **`28`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`28` (Master DDB) | **`28`** CPU cores<br>`28` (CPU sort) | `2 GB` / process<br>`64 GB` master | **`56 GB`**<br>`64 GB` | **25.7 GB**[cite: 4]<br>*(505.1M rows)*[cite: 4] |
| **Alias 27** (`smooth_isochrones`) | **Map**: `ProcessPoolExecutor` (`28` `spawn`)<br>**Reduce**: Master `VIEW` + Z-Order `COPY` | **`28`**<br>`0` | `1`<br>`1` | `1` DDB + `1` Arrow<br>`28` (Master DDB) | **`28`** CPU cores<br>`28` (CPU sort) | `2 GB` / process<br>`64 GB` master | **`56 GB`**<br>`64 GB` | **42.2 GB** (`auto_15m`)[cite: 4]<br>**7–14 GB** (others)[cite: 4] |
| **Alias 30** (`compute_metrics`) | **Map**: `ThreadPoolExecutor` (`28` CPU SQL) | `0` | **`28`** | `1` DDB / thread | **`28`** C++ threads | `2 GB` / worker | **`56 GB`** | **54.7 GB** (`auto_15m`)[cite: 4]<br>**5–22 GB** (others)[cite: 4] |
| **Alias 32** (`assemble_metrics`) | **Reduce**: Master `VIEW` + `GROUP BY` | `0` | `1` | `28` (Master DDB) | `28` | `64 GB` | `64 GB` | **6.1 GB** *(0.01s/prof)*[cite: 4] |
| **Alias 35** (`topology_f2f`) | Sequential Master (`MainProcess`) | `0` | `1` | `28` (Master DDB) | `28` | `64 GB` | `64 GB` | **5.7 GB**[cite: 4] |
| **Alias 40** (`qa_portal`) | Hybrid MVC + Master DuckDB | `0` | `1` | `28` (Master DDB) | `28` | `64 GB` | `64 GB` | **5.2 GB**[cite: 4] |

---

### 6. Why Contiguous Z-Order Range Partitioning (`origin_h3_res10`) Is Mandatory in Alias 27 & Alias 30 (`[GLOBAL-ARC-50]`)
In `valhalla_flat_h3` (Alias 26 output), `parent_h3_res9` is the parent of the *reached cell* (`isochrone_h3_cell`), whereas the Parquet file is physically sorted on disk by `(origin_h3_res10, isochrone_h3_cell)`[cite: 1].
- **The Target-Cell Partitioning Trap (`parent_h3_res9`)**: Filtering workers by `parent_h3_res9 IN (...)` forces every worker to scan 100% of Parquet row groups and process overlapping origins ($\times 6$ to $\times 8$ duplication across workers, inflating 55M rows into 440M rows in RAM and causing statistical double-counting on multi-cell buildings)[cite: 1].
- **The Contiguous Origin Range Solution (`origin_h3_res10`)**: Both Alias 27 (`logic_27_smooth_isochrones.py`) and Alias 30 (`logic_30_compute_metrics.py`) extract the sorted list of distinct `origin_h3_res10` and assign contiguous, non-overlapping slices (`WHERE origin_h3_res10 >= min_orig AND origin_h3_res10 <= max_orig`) to each worker[cite: 1]. This guarantees **100% Parquet Zone Map data skipping**, **zero cross-worker origin duplication**, and **100% exact `COUNT(DISTINCT entity_id)` scalar metrics**.

---

## Remote-SSH & Docker-out-of-Docker (DooD) Technical Reference

Running Dev Containers over SSH (`tuxedo1` $\rightarrow$ `tuxedo2`) with DooD (`/var/run/docker.sock`) triggers two specific behaviors documented below[cite: 1].

### Issue 1: Rebuild Failure (`additional privileges requested` with Buildx Bake)
* **Symptom**: Container rebuild fails with[cite: 1]:
  `additional privileges requested: pass "--allow=fs.read=/tmp/devcontainercli-roland/.../Dockerfile-with-features"`[cite: 1].
* **Root Cause**:
  1. Dev Containers generates a temporary `Dockerfile` in `/tmp` to sync host/container UIDs (`--update-remote-user-uid-default on`)[cite: 1].
  2. Docker Compose v5.6+ delegates builds to `docker buildx bake` (v0.38+), which blocks reading files outside the project build context (`/home/roland/Projets/geo-etl`)[cite: 1].
* **Fix**:
  1. **On `tuxedo2`**: Export `COMPOSE_BAKE=false` in `~/.bashrc` and `~/.profile`[cite: 1].
  2. **In `.devcontainer/devcontainer.json`**: Since `user: "1000:1000"` is fixed in `docker-compose.yml`, disable UID rewriting at the root of `devcontainer.json`[cite: 1]:
     ```json
     "updateRemoteUserUID": false,
     ```

### Issue 2: Incorrect `${PWD}` Resolution for DooD Volumes (`HOST_PWD`)
* **Symptom**: `HOST_PWD=${PWD}` in `docker-compose.yml` resolves to `/home/roland` instead of `/home/roland/Projets/geo-etl`, breaking Valhalla DooD volume mounts[cite: 1].
* **Root Cause**: VS Code's SSH server runs `docker compose` from `$HOME` (`/home/roland`), and the shell's built-in `${PWD}` overrides `.env` definitions[cite: 1].
* **Fix**:
  1. Define `HOST_PWD=/home/roland/Projets/geo-etl` in `.env` (kept in Git via `.gitignore`)[cite: 1].
  2. Reference `HOST_PWD=${HOST_PWD}` in `docker-compose.yml`[cite: 1].

---

## Operations & Development Commands

### ETL Execution & Dynamic Alias Activation
```bash
# Activate specific DAG aliases (e.g., Aliases 25 to 40) via DevEx CLI
make activate aliases="5-11"

# Launch the ETL DAG pipeline
make etl
```

### Data Analysis (DuckDB CLI)
```bash
docker exec -it geo-etl duckdb
```
```sql
SELECT * FROM 'data/in/overture_parquet/places.parquet';
SUMMARIZE SELECT * FROM 'data/in/overture_parquet/places.parquet';
```
*(Type `.quit` to exit).*[cite: 1]

### System Checks & CI/CD Tollgate
```bash
# Interactive shell
docker exec -it geo-etl bash

# Run Static Analysis (Mypy) & Unit Tests (Pytest)
make test

# Manual fallback:
docker exec -it geo-etl python -m mypy core executors steps tests tools main.py
docker exec -it geo-etl python -m pytest -v -W ignore::DeprecationWarning
```

### Git Release Workflow
```bash
# Interactive mode
./tools/release.sh

# Direct arguments
./tools/release.sh "Commit message" v0.91
```

### Code Audit Export
Merges codebase files into `data/export_full_<version>.txt` (ignored by Git)[cite: 1]:
```bash
make export v=v0.91
```

---

## Multimodal Valhalla Graph (OSM + GTFS)
Source: [https://data.gtfs.be](https://data.gtfs.be)[cite: 1]

Valhalla compiles a routable graph combining the OSM road network (`.osm.pbf`) and public transit schedules (GTFS)[cite: 1].

### 1. Architectural Decoupling (Transit Baseline)
Since v0.58, GTFS preparation is decoupled from the dynamic ETL[cite: 1]. Raw GTFS feeds are pruned once to generate a static **Transit Baseline** (`data/in/transit_baseline/`), used by both Valhalla and ETL Step 1[cite: 1].

**Pruning & "Universal Time Travel Patch" [REG-GEN-DAT-01]**
To prevent Valhalla C++ crashes (`std::bad_array_new_length`) and OOM errors caused by atypical SNCB calendars, `make prep-transit`[cite: 1]:
1. Prunes schedules to a single date (`transit_reference_date`)[cite: 1].
2. Filters stops spatially (Belgium BBOX)[cite: 1].
3. Cascades deletion of orphan trips[cite: 1].
4. Overwrites `calendar.txt` so all surviving trips remain active 24/7 from 2025 to 2030[cite: 1].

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
The `geo-etl` container controls the host Docker daemon via `/var/run/docker.sock`[cite: 1].

* **Method 1: Permanent (`docker-compose.yml`)**
  Bind the host `docker` group GID (check on `tuxedo2` via `stat -c '%g' /var/run/docker.sock`)[cite: 1]:
  ```yaml
  user: "1000:1000"
  group_add:
    - "984"
  ```
* **Method 2: Manual Fallback (Host)**
  If permissions fail after a GID change, run on `tuxedo2` (resets on reboot)[cite: 1]:
  ```bash
  sudo chmod 666 /var/run/docker.sock
  ```

### 4. Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `additional privileges requested: pass "--allow=fs.read=/tmp/devcontainercli-..."`[cite: 1] | `docker buildx bake` blocks reading the temporary Dockerfile in `/tmp` during Rebuild[cite: 1]. | Add `export COMPOSE_BAKE=false` to `~/.bashrc` and `~/.profile` on `tuxedo2`, and set `"updateRemoteUserUID": false` in `devcontainer.json`[cite: 1]. |
| Valhalla volumes missing or mounted from `/home/roland`[cite: 1] | `${PWD}` in Remote-SSH resolves to `$HOME` instead of the project folder[cite: 1]. | Set `HOST_PWD=/home/roland/Projets/geo-etl` in `.env` and use `HOST_PWD=${HOST_PWD}` in `docker-compose.yml`[cite: 1]. |
| `permission denied at unix:///var/run/docker.sock`[cite: 1] | Container lacks permissions on host Docker socket[cite: 1]. | Match `group_add` in `docker-compose.yml` with `stat -c '%g' /var/run/docker.sock` on `tuxedo2`, or run `sudo chmod 666 /var/run/docker.sock`[cite: 1]. |
| Pipeline freezes at `0.39% CPU` with `450+ PIDs` during Alias 26 or 27[cite: 1] | `ProcessPoolExecutor` using default POSIX `fork()` in a multi-threaded DuckDB/PyArrow parent process[cite: 1]. | Always pass `mp_context=multiprocessing.get_context("spawn")` to `ProcessPoolExecutor` and set `pa.set_cpu_count(1)` inside workers (`[GLOBAL-ARC-48]`)[cite: 1]. |
| `BrokenProcessPool: A process in the process pool was terminated abruptly` (OOM)[cite: 1] | Worker duplication on `parent_h3_res9` or unthrottled per-worker `memory_limit`[cite: 1]. | Partition Alias 27/30 on contiguous `origin_h3_res10` ranges (`[GLOBAL-ARC-50]`) and let `core/engine.py` cap worker RAM to `floor(max_memory_global / cpu_max_workers)` (`[GLOBAL-ARC-42]`)[cite: 1]. |
| `std::bad_array_new_length` during Transit build[cite: 1] | Corrupted or empty GTFS calendar[cite: 1]. | Run `make prep-transit` to apply the universal `calendar.txt` patch before building[cite: 1]. |
| `timezones.sqlite: No such file or directory`[cite: 1] | OverlayFS permission conflict or missing folder[cite: 1]. | Run `make clean-valhalla` to recreate `timezone_data` with UID 59999[cite: 1]. |
| Container `OOM Killed` during `build-transit`[cite: 1] | RAM exhausted by unpruned `stop_times`[cite: 1]. | Ensure `transit_reference_date` is set in `settings.ini` to prune GTFS to a single day[cite: 1]. |
| Valhalla network error during Alias 25[cite: 1] | Valhalla HTTP server is still loading tiles into RAM[cite: 1]. | Wait a few seconds after `make start-valhalla` or check `docker compose logs -f valhalla`[cite: 1]. |

## H3 Viewer
[https://cellandshape.com/h3-viewer](https://cellandshape.com/h3-viewer#g=1.N4IgbiBcCMA0IGMCmAbFVQGcCemAuSAtlCABYDMI8KSYqU0ADPJqkggQCZQDaAugF94YAJZIA7hkRIAdgQBOvACwA6cgDYArACYNATnLkA7ND0AOE7E2MVZ6NCUm9O9drNKlfeAC8A9r+IYVW0lRiM9Z3VwpXUIgQEgA)[cite: 1]

---

## AI Collaboration Workflow: /PROTO vs /PROD

### 1. Prototype Mode (`/PROTO`)
**Goal:** Rapid prototyping and exploration[cite: 1]. Suspends SSOT YAML constraints, `pytest` generation, and `[REG-X]` tags[cite: 1]. Returns raw executable SQL/Python snippets[cite: 1].

*Example:*
> "**/PROTO** Write a simple DuckDB query using `ST_ConcaveHull` on Feature Store H3 cells, ignoring water cells."[cite: 1]

### 2. Consolidation Mode (`/PROD`)
**Goal:** Industrialization and strict governance[cite: 1]. Injects `[GLOBAL-ARC-X]` tags, Fail-Fast error handling, `ContractMockBuilder` unit tests, and updates SSOT YAML contracts[cite: 1].

*Example:*
> "**/PROD** Integrate this query into `logic_27_smooth_isochrones.py`, add unit tests, and update YAML specs."