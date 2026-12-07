# docs/missions/005_fix_qualite_donnees_et_rapports_metier.md
# Mission 005 [READ_ONLY_PLAN] — Audit Scientifique de la Qualité des Données, Couverture Spatiale & Sondes d'Étape
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Contrôler la validité géographique, topologique et statistique des sorties produites dans les Time Capsules (`data/runs/iso/ISO_*`) et sur les socles actifs (`overture_v3`, `infra_v3`, `infra_prepared_v1`, `h3_res6_v3`) via les artefacts d'audit pré-agrégés, afin de détecter toute dérive silencieuse (perte au clipping, discontinuité administrative, biais de snapping, colonne morte ou saturée, violation de monotonie, dérive d'enseignes) et planifier la remédiation métier ou le durcissement des sondes.
- **Frontières explicites** : Distinct de `002_fix_performance_run_et_telemetrie.md` (latence, CPU/RAM et plans SQL) et de `009_fix_regles_reg.md` (audit normatif exhaustif des spécifications `REG-*`).

## Faits & Mesures
- **Sondes scientifiques en lecture seule** : Exécuter `make capsule-inspect`, `make schema-probe stage=<stage_id>`, Option C `make capsule-audit` (`tools/capsule_audit.py`), et les sondes `[TOOL-DEVEX-11]` `make audit-parquet-meta` (`tools/audit_parquet_meta.py`) et `make diff-brands-stratum` (`tools/diff_brands_stratum.py`).
- **Discipline Parquet & logs** : Interroger en DuckDB uniquement `reports/audit_*.parquet`, `reports/*.txt`, `audit_schema_*.txt` et `parquet_metadata()` sur les GeoParquet de données (`[META-TELEMETRY-FIRST]`, `[META-PARQUET-METADATA-ONLY]`, `[META-NO-SAMPLES-TXT-SCAN]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des contrats Parquet (`overture_v3`, `infra_v3`) et des plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le bilan scientifique chiffré dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Inspection Ciblée, Option C & Double Garde WKB (`[META-TELEMETRY-FIRST]`, `[TOOL-DEVEX-08]`, `[TOOL-DEVEX-11]`, `[REG-WIDE-02]`)** :
   - Démarrer par `make capsule-inspect`, `make schema-probe stage=<stage_id>` et Option C `make capsule-audit` (`tools/capsule_audit.py` : couverture/monotonie Stage 52, rapport HTML angles morts et sonde `PROBE_DEAD_TARGETS` scopée TOI+halo k=1), puis interroger `reports/audit_*.parquet`, `reports/*.txt` et `audit_schema_*.txt`.
   - Vérifier via `make audit-parquet-meta` (`tools/audit_parquet_meta.py`) la double garde WKB O(1) (`QGIS_WKB_REQUIRED` vs `SCALAR_WKB_FORBIDDEN`), la compression ZSTD et le tri Z-Order sur les artefacts actifs.
2. **Intégrité Multi-Échelle `overture_v3` / `infra_v3` & Dual-Gate Enseignes (`[REG-FLT-DEDUP-01]`, `[REG-FLT-SEM-01]`, `[REG-SUPER-01]`, `[REG-SUPER-02]`)** :
   - Vérifier la continuité administrative `L1..L5` (`config/csv/division_levels_cfg.csv`) sur les socles `overture_v3` et `infra_v3` (`infra_prepared_v1`, `h3_res6_v3`), Stage 21 `0` raw Overture (`ov_road_canopy_res9`, `ov_super_magnet_features`), la parité halo k=1 GTFS en Stage 15, l'équilibre de la déduplication anti-stacking, le sauvetage lexical et la distribution des strates NMS.
   - Auditer via `make diff-brands-stratum` (`tools/diff_brands_stratum.py`) la taxonomie Dual-Gate `brand_kind` (`7` valeurs dans `config/csv/brands_affluence_cfg.csv`), le filtrage des `4` familles non-commerciales (`PARCEL_LOCKER`, `EV_CHARGING`, `ATM_KIOSK`, `BETTING_GAMBLING`) et toute alerte `[STRATUM_DRIFT_ALERT]` `> 2%`.
3. **Cohérence Physique des Matrices de Mobilité & Couverture des Sondes (`[REG-VAL-07]`, `[REG-WIDE-01]`, `[REG-WIDE-02]`)** :
   - Vérifier le respect des quotas K-NN, la monotonie stricte des quantiles de temps de trajet, l'absence de colonne morte ou saturée dans les tables larges Res 12, et détecter tout angle mort dans les sondes `core/mixins/<stage_id>/mixin_*_audit.py` et `config/contracts/contract_*.yaml`.

## Validation
- `git status --short && make budget && make audit-parquet-meta overture=active`
- Vérifier la présence du bilan scientifique chiffré et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make capsule-audit`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
