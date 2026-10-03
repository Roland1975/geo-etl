# Geospatial ETL & QGIS Unified Environment

## Quick Start (Essential Commands)

**1. Build the unified environment** (Required on first launch or after dependency changes):
```bash
docker compose build geo-etl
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

# ---------------------------------------------------------
# CI/CD Tollgate: Run Static Analysis (Mypy) & Unit Tests
# ---------------------------------------------------------
# Recommended: Run both sequentially via Makefile
make test

# Manual fallback (if 'make' is not available on the host):
# 1. Static Type Audit
docker exec -it geo-etl python -m mypy core steps tests tools main.py
# 2. Dynamic Tests
docker exec -it geo-etl python -m pytest -v -W ignore::DeprecationWarning
```

### Git Workflow
The manual Git process has been replaced by the `tools/release.sh` script. You can provide a commit message and a version tag as arguments to automatically stage, commit, tag, and push your changes, or run it interactively.

```bash
# Option A: Interactive mode
./tools/release.sh

# Option B: Direct arguments mode
./tools/release.sh "Your commit message" v0.32
```

---
## Code Audit & Concatenation Tools

To transfer the complete codebase or documentation during an audit session, use the following tools. The code extraction now safely outputs to the ignored `data/` directory to avoid polluting the git index.

### 1. Source Code Concatenation (Versioned)
Parses the directory tree (excluding data folders) and merges all `.py`, `.ini`, `.html`, `.sql`, `Dockerfile`, `docker-compose.yml`, and `requirements.txt` files into a single text file named `code_a_auditer_<version>.txt` located in the `data/` folder.

**Option A: Using Makefile (Recommended)**
```bash
# Run the export target and pass the version via the 'v' variable
make export v=v0.32
```

**Option B: Using the Bash script directly**
```bash
# Ensure the script is executable (only needed once)
chmod +x tools/export_codebase.sh

# Execute with the version as an argument
./tools/export_codebase.sh v0.32
```

## Multimodal Valhalla Graph (OSM + GTFS)
https://data.gtfs.be

## Multimodal Valhalla Graph (OSM + GTFS)

Le moteur de routage Valhalla nécessite une compilation préalable de son graphe directionnel en combinant le réseau routier physique (OSM PBF) et les horaires de transport en commun (GTFS). 

### 1. Séquence de Compilation (Build Process)
La compilation est entièrement encapsulée et automatisée via le `Makefile`. Exécutez les commandes suivantes dans l'ordre :

```bash
# 1. Vérifie la présence des fichiers bruts requis (OSM et GTFS)
make check-valhalla

# 2. Nettoie le cache existant et force l'attribution des droits (UID 59999)
make clean-valhalla

# 3. Lance la compilation complète (Admin, Tiles, Transit, Tar Extract)
make build-valhalla

# 4. Démarre le serveur d'API de routage en arrière-plan (Port 8002)
make start-valhalla
```

### 2. Logique Métier et Sécurisation (Step Init)
Pour garantir la stabilité du moteur C++ de Valhalla, l'étape d'initialisation (`step_init.py`) applique des altérations structurelles sur les données GTFS avant la compilation :

*   **Pourquoi forcer une seule journée de référence ?** Les tables `stop_times.txt` brutes pèsent très lourd et l'ingestion de plusieurs mois d'horaires sature la RAM lors de la construction du graphe. Le pipeline filtre drastiquement ces horaires pour ne conserver que la date définie par `transit_reference_date` (INI), allégeant la charge mémoire tout en préservant la topologie du réseau de transport pour nos isochrones.
*   **Pourquoi le "Universal Time Travel Patch" ?** Valhalla est extrêmement sensible aux calendriers atypiques ou inactifs (fréquent avec la SNCB), ce qui provoque un crash fatal en C++ (`std::bad_array_new_length`). Le pipeline réécrit `calendar.txt` pour forcer tous les trajets validés à être actifs 7j/7 sur la période 2025-2030, assurant une ingestion sans faille. L'intégrité référentielle est maintenue en supprimant en cascade tout trajet possédant moins de 2 arrêts valides après filtrage spatial.

### 3. Dépannage Courant (Troubleshooting)

| Symptôme / Erreur | Cause Probable | Solution |
| :--- | :--- | :--- |
| `std::bad_array_new_length` lors de l'ingestion Transit | Calendrier GTFS corrompu ou vide. | Assurez-vous que l'étape ETL `step_init` a bien été exécutée pour générer le patch universel `calendar.txt`. |
| `timezones.sqlite: No such file or directory` | Conflit de droits d'accès Docker OverlayFS ou dossier manquant. | Lancez `make clean-valhalla` pour recréer le sous-dossier `timezone_data` avec le propriétaire Valhalla natif (UID 59999). |
| Le conteneur est tué (OOM Killed) durant `build-transit` | La RAM allouée est saturée par des horaires `stop_times` trop volumineux. | Vérifiez que le filtrage par `transit_reference_date` est bien actif pour élaguer le GTFS à une seule journée. |
| Erreur réseau Valhalla lors du Step 4 | Le service HTTP Valhalla n'a pas terminé de charger les tuiles en RAM. | Patientez quelques secondes après `make start-valhalla` avant de lancer la pipeline Python, ou vérifiez les logs via `docker compose logs -f valhalla`. |

## H3 Viewer
[https://cellandshape.com/h3-viewer](https://cellandshape.com/h3-viewer#g=1.N4IgbiBcCMA0IGMCmAbFVQGcCemAuSAtlCABYDMI8KSYqU0ADPJqkggQCZQDaAugF94YAJZIA7hkRIAdgQBOvACwA6cgDYArACYNATnLkA7ND0AOE7E2MVZ6NCUm9O9drNKlfeAC8A9r+IYVW0lRiM9Z3VwpXUIgQEgA)

*(Note: If you experience Docker CLI hints on Windows, you can disable them by running `$env:DOCKER_CLI_HINTS="false"`).*
