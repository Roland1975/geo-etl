# Geospatial ETL & QGIS Unified Environment

## Quick Start (Essential Commands)

**1. Build the unified environment** (Required on first launch or after dependency changes):
```bash
docker compose build
```

**2. Launch background services (ETL & Valhalla Routing)**:
```bash
docker compose up -d geo-etl
```

**3. Launch QGIS Desktop Interface** (Requires local display access):
```bash
xhost +local:docker && docker compose up -d qgis
```
*(Note: QGIS settings, plugins, and UI layout are persisted locally in the `./qgis_profile` folder).*

---

## Objective
This project provides a unified Docker environment combining ETL tools (DuckDB, GDAL) and the QGIS desktop interface. It utilizes **Conda-forge** to bypass the limitations of standard Linux APT packages, ensuring a consistent Python/C++ environment where GDAL is correctly linked with Apache Arrow. This allows seamless reading and writing of **GeoParquet** files and natively integrates the **H3** Python library for spatial indexing.

## The Dockerfile Architecture
The unified `Dockerfile` is based on `condaforge/miniforge3:latest`. It installs:
- System dependencies and modern system graphics libraries (Mesa/GLX) for desktop UI hardware acceleration.
- DuckDB CLI for database operations.
- QGIS and GDAL (with Parquet/Arrow support) via `conda` to avoid overlayFS extraction bugs in Docker.
- Python dependencies via `pip`.

## First Launch: H3 Toolkit Plugin Setup
Because your QGIS user profile is persisted locally, you only need to perform this setup once:
1. Open QGIS.
2. Go to **Plugins** > **Manage and Install Plugins...**
3. Search for **H3 Toolkit** and install it.
*(Tip: If the tools do not appear in your Processing Toolbox, ensure the provider is enabled via **Settings > Options > Processing > Providers**).*

---

## Storage Architecture & Purpose of `/data/`

* **What**: Root storage for raw input assets, outputs/runs, and compiled Valhalla routing tiles.
* **Why**: Heavy spatial payloads (`.osm.pbf`, graphs, GeoParquet) exceed OS drive capacity.
* **Benefit**: Protects root disk space while preserving portable relative paths (`./data/...`) across Git and Docker configurations.

### Console Setup Operations
```bash
# 0. Stop the environment if already running
docker compose down

# 1. Create target location on secondary drive
mkdir -p /datadisk/geo-etl-data

# 2. Remove local placeholder folder
rm -rf /home/roland/Projets/geo-etl/data

# 3. Establish symlink
ln -s /datadisk/geo-etl-data /home/roland/Projets/geo-etl/data

# 4. Verify link
ls -l data
# Output: lrwxrwxrwx ... data -> /datadisk/geo-etl-data
```

### Required Contents in `/datadisk/geo-etl-data/`
- `in/`: Must contain raw source assets, specifically `osm/2026-09-09/belgium.osm.pbf` for the Valhalla build step.
- `out/` (or `runs/`): Writable target folder for DuckDB transformation outputs, H3 index grids, and GeoParquet exports.
- `valhalla_tiles/`: Target directory mounted to `/custom_files` to persist compiled routing graph tiles.

---

## Operations & Development Commands

### ETL Execution (Orchestrator)
To launch the complete pipeline, run the main script. The orchestrator reads configuration from `config/settings.ini` and generates a new isolated, timestamped Run in the `data/runs/` folder.
```bash
docker exec -it geo-etl python main.py
```

### Data Analysis (DuckDB CLI)
You can interact directly with the `.parquet` files generated at each step using the integrated DuckDB CLI client.
```bash
docker exec -it geo-etl duckdb
```
*Useful query examples inside the DuckDB prompt*:
```sql
SELECT * FROM 'data/in/overture_parquet/places.parquet';
SUMMARIZE SELECT * FROM 'data/in/overture_parquet/places.parquet';
```
*(Type `.quit` to exit).*

### System Checks & Utilities
```bash
# Enter the container interactively
docker exec -it geo-etl bash

# Check DuckDB version
docker exec -it geo-etl duckdb --version

# Download Overture dataset
docker exec -it geo-etl python tools/download_overture.py

# Generate MD & HTML documentation
docker exec -it geo-etl python tools/generate_md_dict.py

# Run all Unit Tests (Pytest)
docker exec -it geo-etl pytest tests/ -v
```

### Git Workflow
The manual Git process has been replaced by the `release.sh` script. You must provide a commit message and a version tag as arguments to automatically stage, commit, tag, and push your changes.
```bash
./release.sh "Your commit message" v0.14
```

---
## Code Audit & Concatenation Tools

To transfer the complete codebase or documentation during an audit session, use the following scripts based on your OS.

### 1. Source Code Concatenation
Parses the directory tree (excluding data folders) and merges all `.py`, `.ini`, `.html`, `.sql`, `Dockerfile`, `docker-compose.yml`, and `requirements.txt` files into a single text file named `code_a_auditer.txt`.

**Linux (Bash):**

```bash
find . -type f \
  -not -path "*/data/*" \
  -not -path "*/__pycache__/*" \
  -not -path "*/.git/*" \
  \( -name "*.py" -o -name "*.ini" -o -name "*.html" -o -name "*.sql" -o -name "Dockerfile" -o -name "docker-compose.yml" -o -name "requirements.txt" \) \
  -exec sh -c 'for f; do echo -e "\n\n========================================\nFILE : $f\n========================================"; cat "$f"; done' _ {} + > code_a_auditer.txt
```

**Windows (PowerShell):**

```powershell
Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch '[\\/]data[\\/]' -and ($_.Extension -match "\.(py|ini|html|sql)$" -or $_.Name -match "^(Dockerfile|docker-compose\.yml|requirements\.txt)$") } | ForEach-Object { "`n`n========================================`nFILE : $($_.FullName)`n========================================`n"; Get-Content $_.FullName } | Out-File -FilePath code_a_auditer.txt -Encoding utf8
```

### 2. Overture Maps Schema Concatenation

**Linux (Bash):**

```bash
find data/in/schema_documentation -type f -name "*.md" -exec sh -c 'for f; do echo -e "\n\n========================================\nFILE : $f\n========================================"; cat "$f"; done' _ {} + > docs_overture.txt
```

**Windows (PowerShell):**

```powershell
Get-ChildItem -Path "data\in\schema_documentation" -Recurse -Filter *.md | ForEach-Object { "`n`n========================================`nFILE : $($_.Name)`n========================================`n"; Get-Content $_.FullName } | Out-File -FilePath docs_overture.txt -Encoding utf8
```

*(Note: If you experience Docker CLI hints on Windows, you can disable them by running `$env:DOCKER_CLI_HINTS="false"`).*
