# docs/missions/012_plan_medium_regles_reg_exports_commerciaux.md
# Mission 012 [READ_ONLY_PLAN] — Audit des Règles Métier Exports Commerciaux, Kits Portails & Sandbox (`REG-EXP-*` 3/3)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer la conformité commerciale, contractuelle, éditoriale et hors-ligne des `4` spécifications d'exports commerciaux (`docs/ssot/yaml/specs/reg/*.yaml` : `REG-EXP-01`, `REG-EXP-02`, `REG-EXP-03`, `REG-EXP-04`) face au DAG `exports` (`4` étapes `10/20/30/40`), aux `2` dossiers SQL dédiés (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`), aux templates YAML, au validateur DooD `geo-sandbox` et à `tests/reg/exports/**`.
- **Périmètre Charte, Catalogues & Mono-Portail Actif Datarade** : `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `docs/guides/qa_and_exports/geo_sandbox_test_guide.md`, `core/utils/config/exports_catalog_loader.py`, `3` CSV commerciaux (`config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`), `config/contracts/contract_exp_commercial_packs.yaml`, `config/templates/exports/playbooks_and_legal_templates.yaml`, `config/templates/exports/sql_and_notebook_templates.yaml`, `config/templates/exports/datarade_business_sql_templates.yaml`, typage strict public `INT32`/`INT64` et `OGC:CRS84`, mono-portail actif **Datarade** (`13` routes actives / `8` territoires + `16` routes `Snowflake`/`Databricks`/`CARTO` en réserve `enabled=false`), kit autonome plat `01..06` + compagnons `.txt` + `s3_upload_manifest.json` + `DATA_DICTIONARY.csv` (`11` col. / `31` col. Res 9), `BUSINESS_USE_CASES_AND_SQL.md` (`50` SQL DuckDB + `42` mini-cartes SVG `1200x560`), portail HTML `5` niveaux (`docs/portal/index.html`, `interactive_map.js`), `15` SVGs `1600x900` -> `56` PNGs (`0%` violet), hardlinks zéro-copie Stages `30-40`, cible `make exp-docs` et DooD `geo-sandbox` (`tools/sandbox_validator.py`, `make sandbox-validate`).
- **Frontières explicites** : Distinct de `010_plan_medium_regles_reg_overture_et_entites.md` (`overture_v3`), de `011_plan_medium_regles_reg_valhalla_gtfs_et_wide.md` (`valhalla`/GTFS/wide) et de `013_plan_medium_regles_tool.md` (`TOOL-DEVEX-15`).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-parquet-meta dag=exports && make sql-probe stage=all` (+ `make exp-docs` / `make sandbox-validate` si une capsule `EXP_*` est ciblée).
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Confronter `REG-EXP-01..04`, les `2` dossiers SQL et les `3` CSV commerciaux aux résultats de la sonde CLI et n'ouvrir un processeur/mixin/template que sur dérive détectée ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de `AGENTS.md`, `[GLOBAL-ARC-28]` et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif, `config/ini/global_dags.ini`).
- **Livrable** : la matrice d'écarts `REG-EXP-01..04` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).
- **Règle modèles enfants** : Déclarer `inv_model: "gemini-4-neon-high"` et `run_model: "gemini-4-neon-medium"` dans le manifeste si un sous-lot touche `core/sql/` ou un mixin `core/` à marge `< 10 L`.

## Pistes d'Exploration
1. **Catalogues SSOT, Packs Canoniques Res 12 & Rollups GIS (`[REG-EXP-01]`, `[REG-EXP-02]`)** :
   - Auditer `core/utils/config/exports_catalog_loader.py`, les `3` CSV commerciaux (`10` territoires commerciaux dont `hainaut_namur_ardennes_crossborder`, `29` routes = `13` actives `datarade` / `8` territoires + `16` routes `Snowflake`/`Databricks`/`CARTO` en réserve `enabled=false`, `0` règle portail codée en dur), `config/contracts/contract_exp_commercial_packs.yaml`, la dénormalisation admin `02..05` + `poles_hierarchy_ref` (`16` col.), le typage public strict `INT32`/`INT64` (`0` non signé, `0` `INT8`/`INT16`), `OGC:CRS84` strict (`0` WKB en Res 12, `GeoParquet 1.1` en Res 9/8), `0` colonne interne bannie, et les plans `EXPLAIN` des `2` dossiers SQL (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`).
2. **Assemblage Kit Mono-Portail Datarade Plat `01..06`, SQL/Portail HTML & `15` SVGs + `42` Mini-Cartes (`[REG-EXP-03]`)** :
   - Auditer `core/logic_exp_assemble_portal_kits_and_map.py`, `core/mixins/exp_assemble_portal_kits_and_map/*.py` et `config/templates/exports/*.yaml` (dont `config/templates/exports/datarade_business_sql_templates.yaml`) : kit mono-portail autonome plat `01..06` sous `datarade/` (purge du dossier partagé et des portails inactifs `snowflake`/`databricks`/`carto`), hardlinks zéro-copie Stages `30-40` et rejeu incrémental `make exp-docs`, compagnons `.txt` 1:1 + `s3_upload_manifest.json` + `DATA_DICTIONARY.csv` (`11` col. / `31` col. Res 9, `0` `pack_*`), `BUSINESS_USE_CASES_AND_SQL.md` (`50` requêtes DuckDB + `42` mini-cartes SVG `1200x560`), portail HTML `5` niveaux (`docs/portal/index.html`, `interactive_map.js`), et `15` SVGs natifs `1600x900` (`0%` violet, `clipPath`, `>= 4` balises `text`, XML `CDATA`, `0` `paint-order`).
3. **Validation Hors-Ligne DooD `geo-sandbox`, `56` PNGs & Gouvernance `data/pins/exports/commercial_v1_0` (`[REG-EXP-04]`)** :
   - Auditer `core/logic_exp_validate_sandbox_and_publish.py`, `tools/sandbox_validator.py`, `tools/mixins/sandbox_validator/*.py`, `docs/guides/qa_and_exports/geo_sandbox_test_guide.md` et `tests/reg/exports/**` : portes `hygiene` (`16` fichiers requis Datarade) + `flat_portal` + `1..5`, garde pixel-diff `text` sur les `56` PNGs (`14` x `1600x900` + `42` x `1200x560`, `< 500 KB`), ré-indexation SHA-256 des `2` `release_manifest.json` (racine + `datarade`), baseline `benelux_fr_de` vs `TEST_ONLY`, et gouvernance exclusive `data/pins/exports/commercial_v1_0` (`pin:commercial_v1_0`, `0` symlink actif legacy).

## Validation
- `git status --short && make budget && make audit-parquet-meta dag=exports && make sql-probe stage=all`
- Vérifier la présence de la matrice d'écarts `REG-EXP-01..04`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make audit-parquet-meta dag=exports`, `make sql-probe`, `make schema-probe`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
