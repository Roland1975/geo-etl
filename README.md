# Disable Docker CLI hints on Windows (optional)
```powershell
$env:DOCKER_CLI_HINTS="false"
```

```powershell
cd C:\Users\rolan\Downloads\geo_etl\py\
```

# Stop the environment if it is already running
```bash
docker-compose down
```

# Build and start the container in the background
```bash
docker-compose -p geo_etl up -d
```

# Environment Check
```bash
docker exec -it geo-etl ls -l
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
git tag v0.11

# Push that tag to Github
git push origin v0.11
```

# AI Interaction (Gemini)

1. Source Code Concatenation

To transfer the complete code to Gemini during an audit session, execute this PowerShell script. It will parse the directory tree (excluding data folders) and merge all .py, .ini, .html, and .sql files into a single text file named code_a_auditer.txt.

```powershell
Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch '[\\/]data[\\/]' -and ($_.Extension -match "\.(py|ini|html|sql)$" -or $_.Name -match "^(Dockerfile|docker-compose\.yml|requirements\.txt)$") } | ForEach-Object { "`n`n========================================`nFILE : $($_.FullName)`n========================================`n"; Get-Content $_.FullName } | Out-File -FilePath code_a_auditer.txt -Encoding utf8
```

2. Schema Overture Maps

```powershell
Get-ChildItem -Path "data\in\schema_documentation" -Recurse -Filter *.md | ForEach-Object { "`n`n========================================`nFILE : $($_.Name)`n========================================`n"; Get-Content $_.FullName } | Out-File -FilePath docs_overture.txt -Encoding utf8
```