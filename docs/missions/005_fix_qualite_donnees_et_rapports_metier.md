# docs/missions/005_fix_qualite_donnees_et_rapports_metier.md
# Mission 005 [READ_ONLY_PLAN] — Audit Scientifique de la Qualité des Données, Couverture Spatiale & Sondes d'Étape
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make capsule-audit`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Contrôler la validité géographique, topologique et statistique des sorties produites dans les Time Capsules (`data/runs/iso/ISO_*`) via les artefacts d'audit pré-agrégés, afin de détecter toute dérive silencieuse (perte au clipping, discontinuité administrative, biais de snapping, colonne morte ou saturée, violation de monotonie) et planifier la remédiation métier ou le durcissement des sondes.
- **Frontières explicites** : Distinct de `002_fix_performance_run_et_telemetrie.md` (latence, CPU/RAM et plans SQL) et de `009_fix_regles_reg.md` (audit normatif exhaustif des spécifications `REG-*`).

## Axes d'Exploration Dynamiques (SSOT)
1. **Inspection Ciblée des Artefacts d'Audit (`[META-TELEMETRY-FIRST]`, `[TOOL-DEVEX-08]`, `[REG-WIDE-02]`)** :
   - Démarrer par `make capsule-inspect`, `make schema-probe stage=<stage_id>` et `make capsule-audit`, puis interroger en DuckDB les tables `reports/audit_*.parquet` ainsi que `reports/*.txt` et `audit_schema_*.txt` (en respectant `[META-PARQUET-METADATA-ONLY]` et `[META-NO-SAMPLES-TXT-SCAN]`).
2. **Intégrité Multi-Échelle des Socles & Entités (`[REG-FLT-DEDUP-01]`, `[REG-FLT-SEM-01]`, `[REG-SUPER-01]`, `[REG-SUPER-02]`)** :
   - Vérifier la continuité administrative `L1..L5` (`config/csv/division_levels_cfg.csv`) sur les socles actifs (`overture_v2`, `infra_prepared_v1` résolus dynamiquement), l'équilibre de la déduplication anti-stacking et du sauvetage lexical, la couverture des aimants routiers Res 12 et la distribution des strates NMS.
3. **Cohérence Physique des Matrices de Mobilité & Couverture des Sondes (`[REG-VAL-07]`, `[REG-WIDE-01]`, `[REG-WIDE-02]`)** :
   - Vérifier le respect des quotas K-NN, la monotonie stricte des quantiles de temps de trajet, l'absence de colonne morte ou saturée dans les tables larges Res 12, et détecter tout angle mort dans les sondes `core/mixins/<stage_id>/mixin_*_audit.py` et `config/contracts/contract_*.yaml`.

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect strict des contrats Parquet et des plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Rapport & Manifeste** : Persister le bilan scientifique chiffré dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
