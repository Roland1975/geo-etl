# docs/missions/009_plan_high_regles_reg.md
# Mission 009 [READ_ONLY_PLAN] — Audit des Règles Métier, Géospatiales & Exports Commerciaux (`REG-*`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer de bout en bout la fidélité algorithmique, géométrique, statistique et commerciale des `34` spécifications métier (`docs/ssot/yaml/specs/reg/*.yaml` : `REG-*`, incluant `REG-EXP-01..04`) face aux processeurs (`core/logic_*.py`, `core/mixins/**/*.py`), `17` dossiers SQL (`core/sql/**/*.sql`), UDFs (`core/udfs/*.py`), `28` CSV SSOT (`config/csv/*_cfg.csv`), `29` contrats Parquet (`config/contracts/**/*.yaml`) et tests `tests/reg/**`.
- **Socles Multi-DAG & Exports Commerciaux** : Couvre les `4` DAGs / `29` étapes actives (`7` `iso`, `9` `infra_v3` `00/05/10/20/30/40/45/50/55`, `9` `overture_v3` `00/10/20/30/40/48/50/58/60`, `4` `exports` `10/20/30/40`), `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `core/utils/config/exports_catalog_loader.py` (`3` CSV commerciaux, typage public `INT32`/`INT64`, `OGC:CRS84`, `4` kits portails & `make sandbox-validate`), taxonomie Dual-Gate `brand_kind`, pyramide `h3_res6_v3` `5` tables et Stage 52 `radial_offset` + Option C `make capsule-audit`.
- **Frontières explicites** : Distinct de `005_plan_medium_qualite_donnees_et_rapports_metier.md` (analyse statistique des capsules de run), de `008_plan_high_regles_global_arc.md` (`GLOBAL-*`) et de `010_plan_medium_regles_tool.md` (`TOOL-*`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make diff-brands-stratum && make audit-parquet-meta overture=active && make audit-parquet-meta dag=exports && make capsule-audit && make sql-probe stage=all` (+ `make sandbox-validate` si une capsule `EXP_*` est ciblée).
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : Confronter les `34` specs `docs/ssot/yaml/specs/reg/*.yaml` aux résultats de la sonde CLI et n'ouvrir un fichier source/SQL/contrat que sur dérive détectée ou famille ciblée ; reporter les cotes exactes `[NL/MAXL | def=N/MAX]` dans `prompt_initio.txt` pour éviter toute relecture de `tmp/repo_tree.txt` en phase `run_plan`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `[GLOBAL-ARC-28]` et des plafonds fractals `0 NEAR` (`config/ini/global_dags.ini`).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister la matrice d'écarts `reg/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Ingestion, Socles Amont, Super Magnet & Dual-Gate `brand_kind` (`docs/ssot/yaml/specs/reg/*.yaml`)** :
   - Auditer `infra_prepared_v1` & élection de date P90 (`[REG-GEN-DAT-01]`, `[REG-GTFS-01]`), halo multi-pays (`[REG-DL-02]`), DAG Bronze `overture_v3` (`48/50/58/60`, `[REG-DL-03]`) et hiérarchie `L1..L5` (`[REG-DL-01]`, `config/csv/division_levels_cfg.csv`).
   - Vérifier l'indexation H3, le Super Magnet Store Res 12, la pyramide NMS et la taxonomie Dual-Gate `brand_kind` (`7` valeurs dans `config/csv/brands_affluence_cfg.csv`, `[REG-SUPER-01]`, `[REG-SUPER-02]`, contrôlée via `make diff-brands-stratum`).
2. **Routage `infra_v3`, Pyramide `h3_res6_v3` & Tables Larges (`[REG-VAL-05]`..`[REG-VAL-12]`, `[REG-WIDE-01]`, `[REG-WIDE-02]`)** :
   - Auditer `infra_v3` (`40/45/50/55`), la pyramide `h3_res6_v3` `5` tables (`shared_isochrones`, `transit_isochrones`, `edges_res11_cache`, `macro_edges_res9_cache`, `transit_probes_res9_cache`) et les sentinelles ZSTD 0-ligne (`[REG-VAL-11]`, `[REG-VAL-12]`).
   - Vérifier en Stage 52 l'offset radial frontière streamé ZSTD (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`, `core/utils/execution/exec_wide12_radial_borders.py`), l'enveloppe monotone inter-paliers et l'Option C `make capsule-audit`.
3. **Exports Commerciaux `REG-EXP-01..04`, SQL & Cas Limites `tests/reg/**`** :
   - Auditer `REG-EXP-01..04` face à `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `core/utils/config/exports_catalog_loader.py` (`config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`), `config/contracts/contract_exp_commercial_packs.yaml` (typage public `INT32`/`INT64`, `OGC:CRS84`, `4` kits portails étanches, `38` SVGs / `37` PNGs et `make sandbox-validate`).
   - Valider les plans `EXPLAIN` sur les `17` dossiers SQL (`make sql-probe stage=all`) et vérifier que `tests/reg/**` exerce les cas limites (vides, doublons, frontières de strates, quotas saturés).

## Validation
- `git status --short && make budget && make diff-brands-stratum && make audit-parquet-meta overture=active && make audit-parquet-meta dag=exports && make capsule-audit && make sql-probe stage=all`
- Vérifier la présence de la matrice d'écarts `reg/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make sql-probe`, `make schema-probe`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
