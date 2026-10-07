# README.md
# VERSION ID: 01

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
[https://data.gtfs.be](https://data.gtfs.be)

Le moteur de routage Valhalla nécessite une compilation préalable de son graphe directionnel en combinant le réseau routier physique (OSM PBF) et les horaires de transport en commun (GTFS). 

### 1. Découplage Architectural (Transit Baseline)
Depuis la v0.58, le cycle de vie de l'infrastructure de routage est strictement séparé de l'ETL dynamique. 
Les données GTFS doivent être décompressées, purgées et corrigées une seule fois pour générer une **Transit Baseline** statique (`data/in/transit_baseline/`). Cette baseline alimentera à la fois la compilation du graphe Valhalla et l'Étape 1 de l'ETL Overture.

**Pourquoi l'élagage (Pruning) et le "Universal Time Travel Patch" ? [REG-GEN-DAT-01]**
Valhalla (C++) est extrêmement sensible aux calendriers atypiques ou inactifs (fréquent avec la SNCB), provoquant des crashs fatals (`std::bad_array_new_length`). Le script `prep-transit` :
1. Élague drastiquement les horaires sur une date unique (transit_reference_date) pour limiter l'explosion RAM.
2. Filtre spatialement les arrêts (BBOX Belgique).
3. Supprime en cascade les trajets (trips) orphelins.
4. Écrase `calendar.txt` pour forcer tous les trajets survivants à être actifs 7j/7 sur 2025-2030, garantissant une ingestion stable.

```bash
# Exécuter la génération de la Baseline (À faire à chaque mise à jour des sources GTFS)
make prep-transit
```

### 2. Séquence de Compilation Valhalla (Build Process)
Une fois la Baseline prête, la compilation du graphe C++ est automatisée via le Makefile :

```bash
# 1. Vérifie dynamiquement la présence des fichiers bruts requis (OSM et GTFS) via le settings.ini
make check-valhalla

# 2. Nettoie le cache existant et force l'attribution des droits (UID 59999)
make clean-valhalla

# 3. Lance la compilation complète (Admin, Tiles, Transit, Tar Extract)
make build-valhalla

# 4. Démarre le serveur d'API de routage en arrière-plan (Port 8002)
make start-valhalla
```

### 3. DevContainer & Permissions Docker (DooD)
Pour pouvoir exécuter les commandes d'infrastructure (comme `make build-valhalla` ou `make prep-transit`) de manière fluide directement depuis le terminal intégré de VS Code (votre DevContainer), l'environnement utilise la technologie **Docker-outside-of-Docker (DooD)** en montant le socket `/var/run/docker.sock`.

Pour éviter les erreurs de type `permission denied`, vous devez autoriser manuellement la communication vers le moteur Docker de votre système :
1. Ouvrez un terminal standard sur votre **PC hôte** (en dehors de VS Code).
2. Exécutez la commande suivante :
   ```bash
   sudo chmod 666 /var/run/docker.sock
   ```
*(Note : Cette permission est réinitialisée par Linux à chaque redémarrage de l'ordinateur. Vous devrez donc retaper cette commande après chaque reboot si vous souhaitez piloter Valhalla depuis le DevContainer).*

### 4. Dépannage Courant (Troubleshooting)

| Symptôme / Erreur | Cause Probable | Solution |
| :--- | :--- | :--- |
| `permission denied at unix:///var/run/docker.sock` | L'utilisateur du DevContainer n'a pas les droits pour piloter le Docker de l'hôte (DooD). | Sur le **PC hôte**, exécutez `sudo chmod 666 /var/run/docker.sock`. |
| `std::bad_array_new_length` lors de l'ingestion Transit | Calendrier GTFS corrompu ou vide. | Assurez-vous d'avoir exécuté `make prep-transit` pour générer le patch universel `calendar.txt` avant la compilation. |
| `timezones.sqlite: No such file or directory` | Conflit de droits d'accès Docker OverlayFS ou dossier manquant. | Lancez `make clean-valhalla` pour recréer le sous-dossier `timezone_data` avec le propriétaire Valhalla natif (UID 59999). |
| Le conteneur est tué (OOM Killed) durant `build-transit` | La RAM allouée est saturée par des horaires `stop_times` trop volumineux. | Vérifiez que `transit_reference_date` est bien configurée pour élaguer le GTFS à une seule journée. |
| Erreur réseau Valhalla lors du Step 4 | Le service HTTP Valhalla n'a pas terminé de charger les tuiles en RAM. | Patientez quelques secondes après `make start-valhalla` avant de lancer la pipeline Python, ou vérifiez les logs via `docker compose logs -f valhalla`. |

## H3 Viewer
[https://cellandshape.com/h3-viewer](https://cellandshape.com/h3-viewer#g=1.N4IgbiBcCMA0IGMCmAbFVQGcCemAuSAtlCABYDMI8KSYqU0ADPJqkggQCZQDaAugF94YAJZIA7hkRIAdgQBOvACwA6cgDYArACYNATnLkA7ND0AOE7E2MVZ6NCUm9O9drNKlfeAC8A9r+IYVW0lRiM9Z3VwpXUIgQEgA)

---

## AI Collaboration Workflow: /PROTO vs /PROD

To balance rapid prototyping with strict architectural governance, the interaction with the AI assistant is divided into two explicit modes using trigger keywords.

### 1. Prototype Mode (`/PROTO`)
**Goal:** Pure velocity and algorithmic exploration.

**Behavior:** The AI suspends SSOT YAML constraints, `pytest` generation, and traceability tagging (`[REG-X]`). It returns raw, executable snippets (SQL/Python) for immediate local testing.

*Example Prompt:*
> "**/PROTO** Écris-moi une requête DuckDB qui utilise `ST_ConcaveHull` sur les cellules H3 du Feature Store, mais en ignorant celles qui touchent l'eau. Garde ça ultra simple."

### 2. Consolidation Mode (`/PROD`)
**Goal:** Industrialization and strict governance.

**Behavior:** Once the prototype is validated locally, this command orders the AI to formalize the code. It injects `[GLOBAL-ARC-X]` tags, implements Fail-Fast error handling, generates `ContractMockBuilder` unit tests, and updates all relevant SSOT YAML contracts.

*Example Prompt:*
> "**/PROD** Intègre cette requête dans `logic_step_4.py`, crée le test unitaire associé pour vérifier le rejet de l'eau, et mets à jour les spécifications YAML."