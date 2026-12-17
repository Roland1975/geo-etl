# docs/missions/005_plan_medium_qualite_donnees_et_rapports_metier.md
# Mission 005 [READ_ONLY_PLAN] — Audit Scientifique de la Qualité des Données, Couverture Spatiale & Sondes d'Étape
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Contrôler la validité géographique, topologique et statistique des sorties produites dans les Time Capsules (`data/runs/iso/ISO_*` et `data/runs/exports/EXP_*`) et sur les socles actifs (`overture_v3`, `infra_v3`, `infra_prepared_v1`, `h3_res6_v3`, `data/pins/exports/commercial_v1_0`) couvrant les `4` DAGs / `29` étapes, `28` CSV SSOT, `29` contrats Parquet, `6` `makefiles/*.mk` et `90` specs (`REG-EXP-01..04`, `TOOL-DEVEX-12..16`), afin de détecter toute dérive silencieuse (perte au clipping, discontinuité administrative, biais de snapping, colonne morte/saturée, violation de monotonie, dérive d'enseignes, violation `INT32`/`INT64` ou `OGC:CRS84`) et planifier la remédiation métier.
- **Frontières explicites** : Distinct de `002_plan_medium_performance_run_et_telemetrie.md` (latence, CPU/RAM et plans SQL) et de `010_plan_medium_regles_reg_overture_et_entites.md`, `011_plan_medium_regles_reg_valhalla_gtfs_et_wide.md` et `012_plan_medium_regles_reg_exports_commerciaux.md` (audit normatif exhaustif des spécifications `REG-*`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make capsule-inspect && make capsule-audit && make audit-parquet-meta overture=active && make audit-parquet-meta dag=exports && make diff-brands-stratum` (+ `make schema-probe stage=<stage_id>` et `make sandbox-validate` en lecture/vérification si capsule `EXP_*` ciblée).
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`) & discipline Parquet** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L` ; interroger en DuckDB uniquement `reports/audit_*.parquet`, `reports/*.txt`, `audit_schema_*.txt` et `parquet_metadata()` sur les GeoParquet de données (`[META-TELEMETRY-FIRST]`, `[META-PARQUET-METADATA-ONLY]`, `[META-NO-SAMPLES-TXT-SCAN]`).
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir un mixin d'audit ou script SQL que si une sonde ci-dessus ou un rapport `reports/*.txt` remonte une alerte (`WARN`/`FAIL`/`[STRATUM_DRIFT_ALERT]`) ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des contrats Parquet (`overture_v3`, `infra_v3`, `REG-EXP-01..04`) et des plafonds fractals `0 NEAR`.
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister le bilan scientifique chiffré dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` si un correctif touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Inspection Ciblée, Option C, Double Garde WKB & Contrats `REG-EXP-01..04` (`[META-TELEMETRY-FIRST]`, `[TOOL-DEVEX-08]`, `[TOOL-DEVEX-11]`, `[REG-WIDE-02]`)** :
   - Démarrer par `make capsule-inspect`, `make schema-probe stage=<stage_id>` et Option C `make capsule-audit` (`tools/capsule_audit.py` : couverture/monotonie Stage 52, rapport HTML angles morts et sonde `PROBE_DEAD_TARGETS` scopée TOI+halo k=1), puis interroger `reports/audit_*.parquet`, `reports/*.txt` et `audit_schema_*.txt`.
   - Vérifier via `make audit-parquet-meta` (`tools/audit_parquet_meta.py`) la double garde WKB O(1) (`8` `QGIS_WKB_REQUIRED` incluant `rollup_geo_res8`/`rollup_geo_res9` GeoParquet 1.1 `OGC:CRS84` vs `38` `SCALAR_WKB_FORBIDDEN`), le typage strict public `INT32`/`INT64` (`0` non signé, `0` `INT8`/`INT16`), la compression ZSTD, le tri Z-Order et la validation `make sandbox-validate` sur `EXP_*` / `data/pins/exports/commercial_v1_0` (`pin:commercial_v1_0`).
2. **Intégrité Multi-Échelle `overture_v3` / `infra_v3` & Dual-Gate Enseignes (`[REG-FLT-DEDUP-01]`, `[REG-FLT-SEM-01]`, `[REG-SUPER-01]`, `[REG-SUPER-02]`)** :
   - Vérifier la continuité administrative `L1..L5` (`config/csv/division_levels_cfg.csv`) sur les socles `overture_v3` et `infra_v3` (`infra_prepared_v1`, `h3_res6_v3`), Stage 21 `0` raw Overture (`ov_road_canopy_res9`, `ov_super_magnet_features`), la parité halo k=1 GTFS en Stage 15, l'équilibre de la déduplication anti-stacking, le sauvetage lexical et la distribution des strates NMS.
   - Auditer via `make diff-brands-stratum` (`tools/diff_brands_stratum.py`) la taxonomie Dual-Gate `brand_kind` (`7` valeurs dans `config/csv/brands_affluence_cfg.csv`), le filtrage des `4` familles non-commerciales (`PARCEL_LOCKER`, `EV_CHARGING`, `ATM_KIOSK`, `BETTING_GAMBLING`) et toute alerte `[STRATUM_DRIFT_ALERT]` `> 2%`.
3. **Cohérence Physique des Matrices de Mobilité & Couverture des Sondes (`[REG-VAL-07]`, `[REG-WIDE-01]`, `[REG-WIDE-02]`)** :
   - Vérifier le respect des quotas K-NN, la monotonie stricte des quantiles de temps de trajet, l'absence de colonne morte ou saturée dans les tables larges Res 12, et détecter tout angle mort dans les sondes `core/mixins/*/mixin_*_audit.py` et `config/contracts/*.yaml`.

## Validation
- `git status --short && make budget && make audit-parquet-meta overture=active && make audit-parquet-meta dag=exports`
- Vérifier la présence du bilan scientifique chiffré, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make capsule-audit`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
