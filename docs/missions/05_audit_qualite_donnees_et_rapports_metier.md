# docs/missions/05_audit_qualite_donnees_et_rapports_metier.md
# VERSION ID: 01
# Demande Récurrente 05 — Audit de Qualité des Données, Couverture Spatiale & Rapports d'Étape (`**/reports/*`)

## Contexte & Objectif
Auditer scientifiquement la qualité statistique, topologique et sémantique des données produites dans la dernière Time Capsule `data/runs/ISO_*` (ainsi que l'intégrité du Data Lake brut Overture si applicable) en inspectant les tables d'audit pré-agrégées `<idx>_<stage_id>/reports/audit_*.parquet`, les rapports ASCII `<idx>_<stage_id>/reports/*.txt` et les métadonnées GeoParquet (`parquet_metadata()`), afin de détecter toute dérive silencieuse, colonne morte/saturée ou anomalie métier.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-TELEMETRY-FIRST]`** : Exécuter `make capsule-inspect` en tout premier pour obtenir l'inventaire complet des fichiers Parquet, nombres de lignes, tailles et alertes ASCII du run cible.
- **`[META-PARQUET-METADATA-ONLY]`** : Interdiction formelle d'exécuter `SELECT *` ou `SUMMARIZE` sur les GeoParquet de production `<idx>_<stage_id>/*.parquet` (utiliser uniquement `parquet_metadata()` / `parquet_file_metadata()`). En revanche, exécuter des requêtes SQL DuckDB (`SELECT *`) directement sur `<idx>_<stage_id>/reports/audit_*.parquet` et `logs/telemetry_*.parquet`.
- **`[META-NO-SAMPLES-TXT-SCAN]`** : Interdiction de lire ou scanner les fichiers bruités `<idx>_<stage_id>/audit_samples_*.txt` ; inspecter uniquement `dag_routing_audit.txt`, `<idx>_<stage_id>/reports/*.txt` et `<idx>_<stage_id>/audit_schema_*.txt`.
- **`PRIMARY_KEY_ID_NOMENCLATURE`** : Référencer toutes les étapes exclusivement par leur `stage_id` immuable.

## Périmètre d'Inspection & Actions
1. **Audit d'Ingestion, Divisions Administratives & Filtrage Sémantique (`ingest_overture_transit`, `build_division_store`, `build_entity_store`, `build_entity_clipped_store`, `filter_entity_store`)** :
   - Interroger les rapports `reports/audit_*.parquet` et `reports/*.txt` de ces 5 étapes pour vérifier :
     - la complétude des 10 schémas ingérés, le fallback ferroviaire `standard_gauge` SNCB (`[REG-DL-01]`, `[REG-DL-02]`) et l'absence de perte anormale au clipping BBOX ;
     - la continuité de la hiérarchie administrative `L1..L5` (`division_level_contour_L1..L5.parquet` et `division_h3_res9_bridge.parquet`) sans commune `L5` orpheline ;
     - les taux de déduplication anti-stacking H3 Res 15 (`[REG-FLT-DEDUP-01]`, `[REG-FLT-DEDUP-02]`), la préservation des unités BOSA et le sauvetage lexical des enseignes (`[REG-FLT-SEM-01]`, `[REG-PLC-QUAL-01]`).
2. **Audit du Super Magnet Store H3 Res 12 & des Pôles NMS (`build_road_magnets_res12`, `snap_facade_entities_res12`, `compute_local_nuisances_res12`, `build_daas_index_res12`, `build_pyramid_poles_nms`)** :
   - Vérifier les taux de snapping 1-M bâtiment/adresse/POI vers les aimants routiers Res 12, la cascade 3D BOSA (`building_3d_bosa_res12.parquet`), la distribution réaliste des distances de nuisances/aménités (`magnet_nuisances_res12.parquet`), l'absence de `NULL` ou de constante dégénérée parmi les 63 colonnes de `super_magnet_index.parquet`, et l'élection équilibrée des pôles NMS sur les 6 strates de `pyramid_strata_nms_cfg.csv` (`elected_nms_poles_res11.parquet`).
3. **Audit du Routage Valhalla, de la Matrice 75 KPIs & des Tables Larges Isochrones (`prep_origins_res11`, `prep_targets_0d_point`, `prep_targets_1d_line`, `prep_targets_2d_single_street`, `prep_targets_2d_multi_street`, `route_valhalla_sparse_res11`, `probe_regional_macro_routes`, `backprop_tt_edges_res12`, `compute_tt_matrix_res12`, `build_wide_feature_table_res12`)** :
   - Vérifier les quotas K-NN par `quota_group_slug` (`[REG-VAL-07]`), les taux de rejet post-Valhalla et de tortuosité extrême, la sonde `PROBE_TT_ORDER_VIOLATION = 0` (`tt_min <= tt_p25 <= tt_median <= tt_p75` sur `res12_tt_matrix.parquet`), et l'absence de colonne morte (`0` partout) ou saturée (`100 %`) dans `wide_feature_bool_res12.parquet` et `wide_feature_count_res12.parquet` (`[REG-WIDE-01]`, `[REG-WIDE-02]`).
4. **Durcissement des Sondes d'Audit & Contrats** :
   - Si un angle mort statistique ou une anomalie de données est détecté, enrichir *in-place* le mixin d'audit de l'étape (`core/mixins/<stage_id>/mixin_*_audit.py`) ou le contrat `config/contracts/contract_<stage_id>.yaml` et corriger la cause racine.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Si une logique SQL/processeur ou sonde d'audit d'étape a été modifiée, exécuter `make sql-probe` puis `make activate aliases="0-100" toi=uccle_churchill dataset=uccle_churchill && make etl` suivi de `make capsule-inspect`.
3. Rédiger le rapport complet (avec inventaire chiffré des métriques et sondes par `stage_id`) dans `tmp/audit_report_<om_slug>.md`.
