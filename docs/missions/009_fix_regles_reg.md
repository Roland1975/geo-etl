# docs/missions/009_fix_regles_reg.md
# Mission 009 [READ_ONLY_PLAN] — Audit des Règles Métier & Géospatiales (`REG-*`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make sql-probe`, `make schema-probe`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Auditer de bout en bout la fidélité algorithmique, géométrique et statistique de toutes les spécifications métier (`docs/v${VERSION}/yaml/specs/reg/*.yaml` : `REG-*`) face aux processeurs (`core/logic_*.py`, `core/mixins/**/*.py`), requêtes SQL (`core/sql/**/*.sql`), UDFs (`core/udfs/*.py`), référentiels `config/csv/*_cfg.csv` et tests `tests/reg/**`.
- **Frontières explicites** : Distinct de `005_fix_qualite_donnees_et_rapports_metier.md` (analyse statistique des capsules de run), de `008_fix_regles_global_arc.md` (`GLOBAL-*`) et de `010_fix_regles_tool.md` (`TOOL-*`).

## Axes d'Exploration Dynamiques (SSOT)
1. **Recensement Dynamique par Famille Métier (`docs/v${VERSION}/yaml/specs/reg/*.yaml`)** :
   - Ingestion, socle préparé `infra_prepared_v1` & élection de date P90 (`[REG-GEN-DAT-01]`, `[REG-GTFS-01]`), halo multi-pays (`[REG-DL-02]`), DAG Bronze `overture_v2` (`[REG-DL-03]`) et hiérarchie administrative `L1..L5` (`[REG-DL-01]`, `config/csv/division_levels_cfg.csv`).
   - Indexation H3, déduplication & filtrage sémantique, Super Magnet Store Res 12 & pyramide NMS (`[REG-SUPER-01]`, `[REG-SUPER-02]`), routage Valhalla / cache partitionné / isochrones (`[REG-VAL-05]`..`[REG-VAL-12]`) et tables larges & angles morts (`[REG-WIDE-01]`, `[REG-WIDE-02]`).
2. **Vérification Code, SQL, UDFs & Cas Limites `tests/reg/**`** :
   - Comparer formules, seuils, jointures et contrats Parquet entre les YAML et le code effectif ; contrôler que les tests `tests/reg/**` exercent les cas limites (vides, doublons, frontières de strates, quotas saturés) dans le respect de `[GLOBAL-ARC-28]`.
   - Valider en lecture seule les plans `EXPLAIN` des requêtes critiques via `make sql-probe` (`[META-DRY-BENCHMARK]`).

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`) dans les lots planifiés.
- **Rapport & Manifeste** : Persister la matrice d'écarts `reg/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
