# docs/missions/05_audit_qualite_donnees_et_rapports_metier.md
# Mission 05 [READ_ONLY] — Audit Scientifique de la Qualité des Données, Couverture Spatiale & Sondes d'Étape
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection en **lecture seule** (`make capsule-inspect run=<ref_run>`, `make schema-probe`, `make impact`) en phases `inv` et `run` (`0` mutation de fichier suivi dans Git, rejeu `make etl` sauté légitimement).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Vérifier la validité géographique, topologique et statistique des données produites dans la dernière Time Capsule `data/runs/ISO_*` à travers ses artefacts d'audit pré-agrégés, afin de débusquer toute dérive silencieuse (perte au clipping, discontinuité administrative, biais de snapping, colonne morte ou saturée, violation d'ordre des temps de trajet) et de durcir les sondes d'audit là où un défaut passerait inaperçu.

## Invariants & Critères de Succès
- **Intégrité multi-échelle du DAG** : Continuité administrative `L1..L5` sans commune orpheline, équilibre de la déduplication anti-stacking H3 Res 15 (`[REG-FLT-DEDUP-01]`) et du sauvetage lexical (`[REG-FLT-SEM-01]`), couverture complète des aimants routiers Res 12 (`[REG-SUPER-01]`) et des strates NMS.
- **Cohérence physique des matrices de mobilité** : Respect des quotas K-NN (`[REG-VAL-07]`), monotonie stricte des quantiles de temps de trajet (`tt_min <= tt_p25 <= tt_median <= tt_p75`), et absence de colonne morte (`0` partout) ou saturée (`100 %`) dans les tables larges Res 12 (`[REG-WIDE-01]`, `[REG-WIDE-02]`).

## Pistes d'Exploration (phase `inv`)
- Démarrer par `make capsule-inspect`, puis interroger via DuckDB les tables `reports/audit_*.parquet` et les rapports `reports/*.txt` / `audit_schema_*.txt` sur les 3 grands blocs du DAG (Ingestion/Entités/Divisions, Super Magnet Store Res 12 & Pôles NMS, Routage Valhalla/Matrice KPIs/Tables Larges).
- Identifier toute anomalie métier ou tout angle mort dans les sondes `core/mixins/<stage_id>/mixin_*_audit.py` et `config/contracts/contract_*.yaml`.

## Contraintes Non-Négociables & Tollgate
- **`[META-TELEMETRY-FIRST]`, `[META-PARQUET-METADATA-ONLY]` & `[META-NO-SAMPLES-TXT-SCAN]`** : Utiliser uniquement `parquet_metadata()` sur les GeoParquet de production, interroger `reports/audit_*.parquet` en SQL, et ignorer `*/audit_samples_*.txt`.
- **`[META-BUDGET-PREFLIGHT]`** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), plus `make sql-probe` et rejeu iso-périmètre des triplets de `target_runs` (`make activate aliases="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`) si une logique métier ou sonde d'audit est modifiée.
- Livrable dans `${STEP_DIR}/final_report.md`.
- **`MODE: READ_ONLY` (Audit pur en lecture seule)** : Ne modifier, créer ou supprimer aucun fichier suivi dans Git ni aucune donnée sous `data/` (`0` commit attendu) ; sauter le rejeu `make etl` et formuler les corrections proposées sous forme de spécifications d'OM atomiques (`50`–`99`) dans `${STEP_DIR}/final_report.md` (en-tête 1 ligne `<!-- ${STEP_DIR}/final_report.md -->`).
