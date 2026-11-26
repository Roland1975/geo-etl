# docs/missions/005_fix_qualite_donnees_et_rapports_metier.md
# Mission 05 [WRITE_COMMIT] — Audit Scientifique de la Qualité des Données, Couverture Spatiale & Sondes d'Étape
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, correction directe des écarts en phase `run`, puis rejeu iso-périmètre (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) uniquement si un fichier pipeline (`main.py`, `core/`, `executors/`, `config/ini/`, `config/csv/`) a été modifié (saut ETL autorisé sinon).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Vérifier la validité géographique, topologique et statistique des données produites dans la dernière Time Capsule `data/runs/ISO_*` à travers ses artefacts d'audit pré-agrégés, afin de débusquer toute dérive silencieuse (perte au clipping, discontinuité administrative, biais de snapping, colonne morte ou saturée, violation d'ordre des temps de trajet) et de durcir les sondes d'audit là où un défaut passerait inaperçu.

## Invariants & Critères de Succès
- **Intégrité multi-échelle du DAG** : Continuité administrative multi-pays `L1..L5` (`BE + LU` actifs, `division_levels_cfg.csv` avec colonne `enabled`) sans commune orpheline sur le socle Data Lake Silver `2026-11-26`, équilibre de la déduplication anti-stacking H3 Res 15 (`[REG-FLT-DEDUP-01]`) et du sauvetage lexical (`[REG-FLT-SEM-01]`), couverture complète des aimants routiers Res 12 (`[REG-SUPER-01]`) et des strates NMS.
- **Cohérence physique des matrices de mobilité** : Routage hybride 2 régimes (Discret K-NN + Pôles NMS), respect des quotas K-NN (`[REG-VAL-07]`), monotonie stricte des quantiles de temps de trajet (`tt_min <= tt_p25 <= tt_median <= tt_p75`), et absence de colonne morte (`0` partout) ou saturée (`100 %`) dans les tables larges Res 12 (`[REG-WIDE-01]`, `[REG-WIDE-02]`).

## Pistes d'Exploration (phase `inv`)
- Démarrer par `make capsule-inspect` et `make schema-probe stage=<stage_id>` (`[TOOL-DEVEX-08]`) avant toute requête DuckDB, puis interroger via DuckDB les tables `reports/audit_*.parquet` et les rapports `reports/*.txt` / `audit_schema_*.txt` sur les 3 grands blocs du DAG (Ingestion/Entités/Divisions, Super Magnet Store Res 12 & Pôles NMS, Routage Valhalla/Matrice KPIs/Tables Larges).
- Identifier toute anomalie métier ou tout angle mort dans les sondes `core/mixins/<stage_id>/mixin_*_audit.py` et `config/contracts/contract_*.yaml`.

## Contraintes Non-Négociables & Tollgate
- **`[META-TELEMETRY-FIRST]`, `[META-PARQUET-METADATA-ONLY]` & `[META-NO-SAMPLES-TXT-SCAN]`** : Utiliser uniquement `parquet_metadata()` sur les GeoParquet de production, interroger `reports/audit_*.parquet` en SQL, et ignorer `*/audit_samples_*.txt`.
- **`[META-BUDGET-PREFLIGHT]`** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), plus `make sql-probe` et rejeu iso-périmètre des triplets de `target_runs` (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`) si une logique métier ou sonde d'audit est modifiée.
- Livrable dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
