# docs/missions/022_plan_high_guides_qa_et_exports_commerciaux.md
# Mission 022 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides QA, CQRS et Exports Commerciaux Datarade (`docs/guides/qa_and_exports/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer en profondeur les `3` guides `docs/guides/qa_and_exports/` et combler les lacunes documentaires du DAG `exports` (`4` étapes `10..40`, mono-portail actif **Datarade**, kit plat `01..06`, portail HTML `5` niveaux, SQL B2B DuckDB, SVG/PNG `0%` violet, DooD `geo-sandbox` et gouvernance `data/pins/exports/commercial_v1_0`).
- **Périmètre couvert** : `docs/guides/qa_and_exports/gardefous_qa_et_audits_ascii.md`, `docs/guides/qa_and_exports/decouplage_cqrs_et_scalabilite_be.md`, `docs/guides/qa_and_exports/geo_sandbox_test_guide.md`, confrontés à `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `config/ini/exports_dag.ini`, `config/templates/exports/datarade_business_sql_templates.yaml`, `tools/sandbox_validator.py` et `makefiles/04_dag_exports.mk`.
- **Frontières explicites** : Distinct de `012_plan_medium_regles_reg_exports_commerciaux.md` (audit des règles `REG-EXP` exports commerciaux), de `019_plan_medium_guides_infra_et_theorie.md`, `020_plan_medium_guides_ssot_csv.md`, `021_plan_medium_guides_pipeline_iso.md`, `023_plan_medium_guides_devex_batch_et_cockpit.md` et `024_read_medium_audit_couverture_et_fraicheur_guides.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make pins dag=exports`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : Croiser les `3` guides `docs/guides/qa_and_exports/` avec `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `config/ini/exports_dag.ini`, `config/templates/exports/datarade_business_sql_templates.yaml`, `tools/sandbox_validator.py` et `docs/ssot/yaml/specs/reg/REG_EXP_0*.yaml` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de la charte commerciale (`[REG-EXP-01]`, `[REG-EXP-03]`, `[REG-EXP-04]`, `[TOOL-DEVEX-15]`), du layout `docs/guides/{category}/{slug}.md` (`[GLOBAL-ARC-30]`) et des plafonds fractals `0 OVER` (`NEAR >= 85%` informatif).
- **Livrable** : la matrice d'audit des `3` guides `qa_and_exports/` et le plan de comblement des lacunes Datarade/Sandbox dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Garde-Fous QA, Découplage CQRS & Baseline Commerciale `benelux_fr_de`** :
   - Confronter `gardefous_qa_et_audits_ascii.md` et `decouplage_cqrs_et_scalabilite_be.md` aux auditeurs actifs (`make check-q`, `make audit-workspace`, `make audit-parquet-meta`, `make budget`), au découplage CQRS et à la distinction `COMMERCIAL` (`benelux_fr_de`) vs `TEST_ONLY`.
2. **DAG Exports (`4` étapes `10..40`), Kit Plat Datarade `01..06`, SQL DuckDB & Portail HTML `5` Niveaux** :
   - Vérifier la couverture documentaire dans `geo_sandbox_test_guide.md` face à `AGENTS.md` et `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md` : kit plat `01..06` + compagnons `.txt` + `s3_upload_manifest.json`, `make exp-docs` (`map_view`), `config/templates/exports/datarade_business_sql_templates.yaml` (`50` SQL DuckDB / `42` mini-cartes SVG `1200x560`), portail HTML `5` niveaux (`OpenFreeMap`, `interactive_map.js`), `15` SVGs `1600x900` -> `56` PNGs (`0%` violet) et `DATA_DICTIONARY.csv` (`11` col. / `31` col. Res 9).
3. **Validation DooD `geo-sandbox` & Gouvernance Exclusive `data/pins/exports/commercial_v1_0`** :
   - Auditer les procédures opérateur `make sandbox-build`, `make sandbox-validate`, `tools/sandbox_validator.py`, `make audit-parquet-meta dag=exports fail_on_error=1` et `make pins` (`[TOOL-DEVEX-14]`, `[TOOL-DEVEX-15]`, `0` symlink legacy).

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice d'audit des `3` guides `qa_and_exports/`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[REG-EXP-04]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make pins`, `make capsule-inspect`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
