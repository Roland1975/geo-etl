# Disable Docker CLI hints on Windows (optional)
```powershell
$env:DOCKER_CLI_HINTS="false"
```

```powershell
cd /home/roland/Projets/geo-etl/
```
---
# Storage Architecture & Purpose of `/data/`

* **What**: Root storage for raw input assets, outputs/runs, and compiled Valhalla routing tiles.
* **Why**: Heavy spatial payloads (`.osm.pbf`, graphs, GeoParquet) exceed OS drive capacity.
* **Benefit**: Protects root disk space while preserving portable relative paths (`./data/...`) across Git and Docker configurations[cite: 2].

## Console Setup Operations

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

## Required Contents in /datadisk/geo-etl-data/
- in/: Must contain raw source assets, specifically osm/2026-09-09/belgium.osm.pbf for the Valhalla build step.
- out/ (or runs/): Writable target folder for DuckDB transformation outputs, H3 index grids, and GeoParquet exports.
- valhalla_tiles/: Target directory mounted to /custom_files to persist compiled routing graph tiles.

---
# Build and start the container in the background
```bash
docker compose up -d
```

# Environment Check
```bash
docker exec -it geo-etl ls -l
```

# DuckDb check
```bash
docker exec -it geo-etl duckdb --version
```

# Enter the container
```bash
docker exec -it geo-etl bash
```
# MD & HTML documentation
```bash
docker exec -it geo-etl python tools/generate_md_dict.py
```

# Unit Tests (Pytest)
Run all tests:
```bash
docker exec -it geo-etl pytest tests/ -v
```

# ETL Execution (Orchestrator)

To launch the complete pipeline, run the main script. The orchestrator will read the configuration from config/settings.ini and generate a new isolated, timestamped Run in the data/runs/ folder.

```bash
docker exec -it geo-etl python main.py
```

Overture
```bash
docker exec -it geo-etl python tools/download_overture.py
```

# Data Analysis (DuckDB CLI)

You can interact directly with the .parquet files generated at each step using the integrated DuckDB CLI client within the container.

Open the DuckDB interface:
```bash
docker exec -it geo-etl duckdb
```
Useful query examples (inside the DuckDB prompt):

```sql
SELECT *
FROM 'data/in/overture_parquet/places.parquet';
```

```sql
SUMMARIZE SELECT * FROM 'data/in/overture_parquet/places.parquet';
```

Exit DuckDB:
```bash
.quit
```

# Github
```bash
git checkout main
git add .
git commit -m "XYZ"
git push origin main

# Create a tag locally
git tag v0.13

# Push that tag to Github
git push origin v0.13
```

# Concatenation

1. Source Code Concatenation

To transfer the complete code to Gemini during an audit session, execute this PowerShell script. It will parse the directory tree (excluding data folders) and merge all .py, .ini, .html, and .sql files into a single text file named code_a_auditer.txt.

```bash
# 1. Source Code Concatenation (Linux/TUXEDO OS)
find . -type f \
  -not -path "*/data/*" \
  -not -path "*/__pycache__/*" \
  -not -path "*/.git/*" \
  \( -name "*.py" -o -name "*.ini" -o -name "*.html" -o -name "*.sql" -o -name "Dockerfile" -o -name "docker-compose.yml" -o -name "requirements.txt" \) \
  -exec sh -c 'for f; do echo -e "\n\n========================================\nFILE : $f\n========================================"; cat "$f"; done' _ {} + > code_a_auditer.txt
```

```powershell
# 1. Source Code Concatenation (Windows 11 OS)
Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch '[\\/]data[\\/]' -and ($_.Extension -match "\.(py|ini|html|sql)$" -or $_.Name -match "^(Dockerfile|docker-compose\.yml|requirements\.txt)$") } | ForEach-Object { "`n`n========================================`nFILE : $($_.FullName)`n========================================`n"; Get-Content $_.FullName } | Out-File -FilePath code_a_auditer.txt -Encoding utf8
```

2. Schema Overture Maps

```bash
# 2. Schema Overture Maps (Linux/TUXEDO OS)
find data/in/schema_documentation -type f -name "*.md" -exec sh -c 'for f; do echo -e "\n\n========================================\nFILE : $f\n========================================"; cat "$f"; done' _ {} + > docs_overture.txt
```


```powershell
# 1. Source Code Concatenation (Windows 11 OS)
Get-ChildItem -Path "data\in\schema_documentation" -Recurse -Filter *.md | ForEach-Object { "`n`n========================================`nFILE : $($_.Name)`n========================================`n"; Get-Content $_.FullName } | Out-File -FilePath docs_overture.txt -Encoding utf8
```
