# docs/missions/009_fix_regles_reg.md
# Mission 009 [READ_ONLY_PLAN] — Audit des Règles Métier & Géospatiales (`REG-*`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer de bout en bout la fidélité algorithmique, géométrique et statistique de toutes les spécifications métier (`docs/ssot/yaml/specs/reg/*.yaml` : `REG-*`) face aux processeurs (`core/logic_*.py`, `core/mixins/**/*.py`), requêtes SQL (`core/sql/**/*.sql`), UDFs (`core/udfs/*.py`), référentiels `config/csv/*_cfg.csv` et tests `tests/reg/**`.
- **Socles V3 & Multi-DAG aplati** : Périmètre couvrant les `25` étapes actives (`7` `iso`, `9` `infra_v3` `40/45/50/55`, `9` `overture_v3` `48/50/58/60`), la taxonomie Dual-Gate `brand_kind`, la pyramide `h3_res6_v3` `5` tables et le streaming ZSTD frontière `radial_offset` + Option C `make capsule-audit`.
- **Frontières explicites** : Distinct de `005_fix_qualite_donnees_et_rapports_metier.md` (analyse statistique des capsules de run), de `008_fix_regles_global_arc.md` (`GLOBAL-*`) et de `010_fix_regles_tool.md` (`TOOL-*`).

## Faits & Mesures
- **Sondes métier & V3 (`[TOOL-DEVEX-11]`)** : Exécuter en lecture seule `make budget`, `make diff-brands-stratum` (`tools/diff_brands_stratum.py`), `make audit-parquet-meta overture=active` (`tools/audit_parquet_meta.py`), `make capsule-audit` (`tools/capsule_audit.py`) et `make sql-probe` (`[META-DRY-BENCHMARK]`).
- **Bijection YAML / Code / SQL / Tests** : Confrontation systématique entre `docs/ssot/yaml/specs/reg/*.yaml`, `config/csv/*_cfg.csv`, `core/sql/**/*.sql`, `core/udfs/*.py` et `tests/reg/**`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `[GLOBAL-ARC-28]` et des plafonds fractals résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`) dans les lots planifiés.
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister la matrice d'écarts `reg/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Recensement Dynamique par Famille Métier (`docs/ssot/yaml/specs/reg/*.yaml`)** :
   - Ingestion, socle préparé `infra_prepared_v1` & élection de date P90 (`[REG-GEN-DAT-01]`, `[REG-GTFS-01]`), halo multi-pays (`[REG-DL-02]`), DAG Bronze `overture_v3` (`48/50/58/60`, `[REG-DL-03]`) et hiérarchie administrative `L1..L5` (`[REG-DL-01]`, `config/csv/division_levels_cfg.csv`).
   - Indexation H3, déduplication & filtrage sémantique, Super Magnet Store Res 12, pyramide NMS et taxonomie Dual-Gate `brand_kind` (`7` valeurs, `4` familles non-commerciales dans `config/csv/brands_affluence_cfg.csv`, `[REG-SUPER-01]`, `[REG-SUPER-02]`, contrôlée via `make diff-brands-stratum`).
2. **Routage `infra_v3`, Pyramide `h3_res6_v3` & Tables Larges (`[REG-VAL-05]`..`[REG-VAL-12]`, `[REG-WIDE-01]`, `[REG-WIDE-02]`)** :
   - Auditer `infra_v3` (`40/45/50/55`), la pyramide `h3_res6_v3` `5` tables (`shared_isochrones`, `transit_isochrones`, `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`) et les sentinelles ZSTD 0-ligne (`[REG-VAL-11]`, `[REG-VAL-12]`).
   - Vérifier en Stage 52 l'offset radial frontière streamé ZSTD (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`, `core/utils/execution/exec_wide12_radial_borders.py`), l'enveloppe monotone inter-paliers et l'Option C `make capsule-audit` (`[REG-WIDE-01]`, `[REG-WIDE-02]`).
3. **Vérification Code, SQL, UDFs & Cas Limites `tests/reg/**`** :
   - Comparer formules, seuils, jointures et contrats Parquet entre les YAML et le code effectif ; contrôler que `tests/reg/**` exerce les cas limites (vides, doublons, frontières de strates, quotas saturés) et valider les plans `EXPLAIN` via `make sql-probe` (`[META-DRY-BENCHMARK]`).

## Validation
- `git status --short && make budget && make diff-brands-stratum && make audit-parquet-meta overture=active`
- Vérifier la présence de la matrice d'écarts `reg/` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make sql-probe`, `make schema-probe`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
