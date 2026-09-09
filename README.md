# Désactive les suggestions CLI Docker sous Windows (optionnel)
```bash
$env:DOCKER_CLI_HINTS="false"
```

```
cd C:\Users\rolan\Downloads\geo_etl\py\
```

# Arrêter l'environnement s'il est déjà en cours
```bash
docker-compose down
```

# Construire et démarrer le conteneur en arrière-plan
```bash
docker-compose -p geo_etl up -d
```

# Vérification de l'environnement
```bash
docker exec -it geo-etl ls -l
```

# Entrer dans le container
```bash
docker exec -it geo-etl bash
```

# docu md & html
```bash
docker exec -it geo-etl python tools/generate_md_dict.py
```

# Tests Unitaires (Pytest)
Lancer tous les tests :
```bash
docker exec -it geo-etl pytest tests/ -v
```

# Exécution de l'ETL (Orchestrateur)

Pour lancer le pipeline complet, exécutez le script principal. L'orchestrateur lira la configuration depuis config/config.toml et générera un nouveau Run isolé et horodaté dans le dossier data/runs/.

```bash
docker exec -it geo-etl python main.py
```

Overture
```bash
docker exec -it geo-etl python tools/download_overture.py
```

# Analyse des Données (DuckDB CLI)

Vous pouvez interagir directement avec les fichiers .parquet générés à chaque étape en utilisant le client CLI DuckDB intégré au conteneur.

Ouvrir l'interface DuckDB :
```bash
docker exec -it geo-etl duckdb
```
Exemples de requêtes utiles (dans l'invite DuckDB) :

```sql
SELECT *
FROM 'data/in/overture_parquet/places.parquet';
```

```sql
SUMMARIZE SELECT * FROM 'data/in/overture_parquet/places.parquet';
```

Quitter DuckDB :
```bash
.quit
```

# Interaction avec l'IA (Gemini)

1. Concaténation du Code Source

Pour transférer le code complet à Gemini lors d'une session d'audit, exécutez ce script PowerShell. Il parcourra l'arborescence (en excluant les dossiers de données) et fusionnera tous les fichiers .py, .toml, .html et .sql dans un fichier texte unique code_a_auditer.txt.

```bash
Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch '[\\/]data[\\/]' -and $_.Extension -match "\.(py|toml|html|sql)$" } | ForEach-Object { "`n`n========================================`nFICHIER : $($_.FullName)`n========================================`n"; Get-Content $_.FullName } | Out-File -FilePath code_a_auditer.txt -Encoding utf8
```
