# docs/missions/09_audit_regles_reg_et_corrections.md
# VERSION ID: 01
# Demande Récurrente 09 — Audit Exhaustif des Règles Métier & Non-Régression (`REG-*`) & Corrections

## Contexte & Objectif
Auditer en profondeur les 24 spécifications métier et géospatiales (`docs/v${VERSION}/yaml/specs/reg/REG_*.yaml`), vérifier leur implémentation exacte dans `core/logic_*.py`, `core/mixins/**/*.py`, `core/sql/**/*.sql`, `core/udfs/*.py`, `tools/build_transit_baseline.py` et `config/csv/*_cfg.csv`, ainsi que la couverture des cas limites dans `tests/reg/**`, et corriger toute divergence.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et vérifier `make budget` avant toute édition (`PROD <= 297/350L`, `SQL <= 101/120L`, `TEST <= 212/250L`, `YAML_SPEC <= 38/45L`).
- **`[META-DRY-BENCHMARK]`** : Toute modification dans `core/sql/**/*.sql` ou `core/udfs/*.py` doit être validée via `make sql-probe stage=<stage_id> sample_blocks=5` sous plafond `4GB` (`[GLOBAL-ARC-51]`).
- **`[GLOBAL-ARC-28]`** : Dans `tests/reg/**`, construire toutes les tables de test via `self.given_table(...)`, `self.given_master_table(...)`, `self.given_parquet(...)` ou `ContractMockBuilder`.
- **`PRIMARY_KEY_ID_NOMENCLATURE`** : Utiliser exclusivement les `stage_id` immuables.

## Périmètre d'Inspection & Actions
1. **Famille Data Lake, GTFS, Divisions & Indexation Spatiale H3 (`REG-DL-01`, `REG-DL-02`, `REG-GEN-DAT-01`, `REG-GEN-GEO-01`, `REG-GEN-SRC-01`, `REG-GTFS-01`, `REG-GEO-04`, `REG-H3-OVL-01`, `REG-H3-POLY-02`, `REG-H3-RES-01`, `REG-H3-SCH-01`, `REG-H3-SCH-03`)** :
   - Vérifier la fidélité du mapping sémantique Overture/GTFS (`ingest_overture_transit_cfg.csv`), du fallback ferroviaire `standard_gauge` avec halo BBOX, du préfixage multi-opérateurs GTFS (`STIB_`, `TEC_`, `DELIJN_`, `SNCB_`) et du patch calendaire universel dans `tools/build_transit_baseline.py`.
   - Vérifier la réconciliation régionale `L1..L5` (`BE-BRU`, `BE-WAL`, `BE-VLG`) dans `build_division_store`, l'indexation WKB densifiée sans perte (`build_entity_store`, `build_entity_clipped_store`) et le polyfill plat PyArrow sans `UNNEST`.
2. **Famille Filtrage Sémantique, Anti-Stacking & Super Magnet Store Res 12 (`REG-FLT-DEDUP-01`, `REG-FLT-DEDUP-02`, `REG-FLT-GEO-01`, `REG-FLT-SEM-01`, `REG-PLC-QUAL-01`, `REG-SUPER-01`, `REG-SUPER-02`)** :
   - Vérifier la déduplication H3 Res 15 par clé sémantique (fusion des POI doublons vs préservation des appartements BOSA distincts), le double seuil de confiance `0.70 / 0.50` et le sauvetage par marque (`brands_affluence_cfg.csv`).
   - Vérifier dans `build_road_magnets_res12`, `snap_facade_entities_res12`, `compute_local_nuisances_res12` et `build_daas_index_res12` la topologie routière 1:N, les aimants 1:1 Res 12, le verrou résidentiel BOSA, la cascade 3D des étages, les halos `h3_res8` de nuisances et le calcul des 63 colonnes de `super_magnet_index`.
3. **Famille Pyramide NMS, Routage Valhalla, Matrice 75 KPIs & Tables Larges Res 12 (`REG-VAL-05`, `REG-VAL-06`, `REG-VAL-07`, `REG-VAL-08`, `REG-VAL-09`, `REG-WIDE-01`, `REG-WIDE-02`)** :
   - Vérifier le pont inter-CSV `routing_stratum` (`build_pyramid_poles_nms` $\leftrightarrow$ `prep_targets_*` $\leftrightarrow$ `route_valhalla_sparse_res11` $\leftrightarrow$ `probe_regional_macro_routes` $\leftrightarrow$ `backprop_tt_edges_res12` $\leftrightarrow$ `compute_tt_matrix_res12` $\leftrightarrow$ `build_wide_feature_table_res12`), la sélection K-NN anti-shadowing par `quota_group_slug`, les bornes euclidiennes modales (`max_walk_euclid_m`, `max_bike_euclid_m`, `max_auto_euclid_m`), les 4 familles de ratios de `res12_tt_matrix` et l'exclusion des entités non snappées (`h3_res12 == 0`) dans les tables larges Res 12.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Exécuter `make sql-probe` (`0` violation).
3. Si une logique `core/`, `executors/` ou `config/` a été modifiée, exécuter `make activate aliases="0-100" toi=uccle_churchill dataset=uccle_churchill && make etl` suivi de `make capsule-inspect`.
4. Rédiger le rapport complet dans `tmp/audit_report_<om_slug>.md`.
