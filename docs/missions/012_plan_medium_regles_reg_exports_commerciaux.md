# docs/missions/012_plan_medium_regles_reg_exports_commerciaux.md
# Mission 012 [READ_ONLY_PLAN] — Audit des Règles Métier Exports Commerciaux, Kits Portails & Sandbox (`REG-EXP-*` 3/3)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la conformité commerciale, contractuelle, éditoriale et hors-ligne des `4` spécifications d'exports commerciaux (`docs/ssot/yaml/specs/reg/*.yaml` : `REG-EXP-01`, `REG-EXP-02`, `REG-EXP-03`, `REG-EXP-04`) face au DAG `exports` (`4` étapes `10/20/30/40`), aux `2` dossiers SQL dédiés (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`), aux templates YAML, au validateur DooD `geo-sandbox` et à `tests/reg/exports/**`.
- **Périmètre Charte, Catalogues & `4` Kits Portails** : `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`, `core/utils/config/exports_catalog_loader.py`, `3` CSV commerciaux (`config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`), `config/contracts/contract_exp_commercial_packs.yaml`, `config/templates/exports/playbooks_and_legal_templates.yaml`, `config/templates/exports/sql_and_notebook_templates.yaml`, typage strict public `INT32`/`INT64` et `OGC:CRS84`, `4` kits portails étanches (`Snowflake`, `Datarade`, `Databricks`, `CARTO`), hardlinks zéro-copie Stages `30-40`, dual notebooks, `38` SVGs / `37` PNGs (`0%` violet) et DooD `geo-sandbox` (`tools/sandbox_validator.py`, `make sandbox-validate`).
- **Frontières explicites** : Distinct de `010_plan_medium_regles_reg_overture_et_entites.md` (`overture_v3`), de `011_plan_medium_regles_reg_valhalla_gtfs_et_wide.md` (`valhalla`/GTFS/wide) et de `013_plan_medium_regles_tool.md` (`TOOL-DEVEX-15`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-parquet-meta dag=exports && make sql-probe stage=all` (+ `make sandbox-validate` si une capsule `EXP_*` est ciblée).
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L`.
- **Critère d'arrêt fermé & report des cotes** : Confronter `REG-EXP-01..04`, les `2` dossiers SQL et les `3` CSV commerciaux aux résultats de la sonde CLI et n'ouvrir un processeur/mixin/template que sur dérive détectée ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `AGENTS.md`, `[GLOBAL-ARC-28]` et des plafonds fractals `0 NEAR` (`config/ini/global_dags.ini`).
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister la matrice d'écarts `REG-EXP-01..04` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` directive lecture seule dans le bloc YAML et `0` chevron hors whitelist CLI (utiliser `{portal}`, `{stage}`, `{slug}`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Catalogues SSOT, Packs Canoniques Res 12 & Rollups GIS (`[REG-EXP-01]`, `[REG-EXP-02]`)** :
   - Auditer `core/utils/config/exports_catalog_loader.py`, les `3` CSV commerciaux (`9` territoires, routage non-cartésien par portail, `0` règle portail codée en dur), `config/contracts/contract_exp_commercial_packs.yaml`, le typage public strict `INT32`/`INT64` (`0` non signé, `0` `INT8`/`INT16`), `OGC:CRS84` strict (`0` WKB en Res 12, `GeoParquet 1.1` en Res 9/8), `0` colonne interne bannie, et les plans `EXPLAIN` des `2` dossiers SQL (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`).
2. **Assemblage des `4` Kits Portails Étanches, Playbooks, SQL/Notebooks & `38` SVGs (`[REG-EXP-03]`)** :
   - Auditer `core/logic_exp_assemble_portal_kits_and_map.py`, `core/mixins/exp_assemble_portal_kits_and_map/*.py` et `config/templates/exports/*.yaml` : étanchéité inter-portails (`Snowflake`, `Datarade`, `Databricks`, `CARTO`), hardlinks zéro-copie Stages `30-40`, dual notebooks (`qa_notebooks/executive_demo` vs `quickstart_*`), DDL Snowflake Enterprise, `38` SVGs natifs `1600x900` (`0%` violet, `clipPath`, `>= 4` balises `text`, XML `CDATA`).
3. **Validation Hors-Ligne DooD `geo-sandbox`, `37` PNGs & Promotion Atomique (`[REG-EXP-04]`)** :
   - Auditer `core/logic_exp_validate_sandbox_and_publish.py`, `tools/sandbox_validator.py`, `tools/mixins/sandbox_validator/*.py`, `docs/guides/GEO_SANDBOX_TEST_GUIDE.md` et `tests/reg/exports/**` : portes `1..5`, garde pixel-diff `text` sur les `37` PNGs (`< 500 KB`), ré-indexation SHA-256 des `5` manifestes, baseline `benelux_fr_de` vs `TEST_ONLY` et protection `data/exports/active`.

## Validation
- `git status --short && make budget && make audit-parquet-meta dag=exports && make sql-probe stage=all`
- Vérifier la présence de la matrice d'écarts `REG-EXP-01..04`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make audit-parquet-meta dag=exports`, `make sql-probe`, `make schema-probe`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
