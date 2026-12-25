# docs/missions/022_plan_high_guides_qa_et_exports_commerciaux.md
# Mission 022 [READ_ONLY_PLAN] — Audit & Synchronisation des Guides QA, CQRS et Exports Commerciaux Datarade (`docs/guides/qa_and_exports/`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer en profondeur les guides `docs/guides/qa_and_exports/*.md` et combler les lacunes documentaires du DAG `exports` (Stages `10..40`, mono-portail actif **Datarade**, kit plat `01..06`, portail HTML `5` niveaux, SQL B2B DuckDB, SVG/PNG `0%` violet, DooD `geo-sandbox` et gouvernance Git-like `data/pins/v*/release.json`, `data/pins/latest/exports` [`pin:latest/exports`] & `pin:latest/iso` `[TOOL-DEVEX-14]`).
- **Périmètre couvert** : `docs/guides/qa_and_exports/gardefous_qa_et_audits_ascii.md`, `docs/guides/qa_and_exports/decouplage_cqrs_et_scalabilite_be.md`, `docs/guides/qa_and_exports/dag_exports_et_catalogue_datarade.md`, `docs/guides/qa_and_exports/geo_sandbox_test_guide.md`, confrontés à `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `config/ini/exports_dag.ini`, `config/contracts/contract_exp_commercial_packs.yaml`, `config/templates/exports/datarade_business_sql_templates.yaml`, `core/utils/config/exports_catalog_loader.py`, `tools/sandbox_validator.py`, `tools/export_common_release.py` et `makefiles/04_dag_exports.mk`.
- **Frontières explicites** : Distinct de `012_plan_medium_regles_reg_exports_commerciaux.md` (audit des règles `REG-EXP` exports commerciaux), de `019_plan_medium_guides_infra_et_theorie.md`, `020_plan_medium_guides_ssot_csv.md`, `021_plan_medium_guides_pipeline_iso.md`, `023_plan_medium_guides_devex_batch_et_cockpit.md` et `024_read_medium_audit_couverture_et_fraicheur_guides.md`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make pins dag=exports`.
- **Verrou CI fractal strict (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini` & `tests/tool/devex_cli/test_TOOL_DEVEX_06_capsule_forensics_and_sql_probe.py`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` ; exigence CI `all(r[6] == "OK")` imposant un statut `OK` sur `100 %` des fichiers audités (aucun fichier `OVER` ni en zone `NEAR >= 85%`).
- **Critère d'arrêt fermé & report des cotes** : Croiser dynamiquement `docs/guides/qa_and_exports/*.md` avec `AGENTS.md`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `config/ini/exports_dag.ini`, `config/contracts/contract_exp_commercial_packs.yaml`, `config/templates/exports/datarade_business_sql_templates.yaml`, `tools/sandbox_validator.py` et `docs/ssot/yaml/specs/reg/REG_EXP_0*.yaml` ; reporter les constats et cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict de la charte commerciale (`[REG-EXP-01]`, `[REG-EXP-03]`, `[REG-EXP-04]`, `[TOOL-DEVEX-15]`), du layout `docs/guides/{category}/{slug}.md` (`[GLOBAL-ARC-30]`), de la frontière `3` blocs `[GLOBAL-ARC-31]` (`workspace_targets` dans `config/agent_harness_contract.yaml`, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, renvoi vers `orchestrator/docs/CUTOVER_RUNBOOK.md`) et du verrou CI fractal strict `all(r[6] == "OK")` (statut `OK` sur `100 %` des fichiers audités, aucun fichier `OVER` ni en zone `NEAR >= 85%`).
- **Livrable** : la matrice dynamique d'audit de `docs/guides/qa_and_exports/*.md` et le plan de comblement des lacunes Datarade/Sandbox dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Garde-Fous QA, Architecture `3` Blocs, Découplage CQRS & Baseline Commerciale `benelux_fr_de`** :
   - Confronter `gardefous_qa_et_audits_ascii.md` au registre Multi-DAG `4` DAGs (`exports` inclus), à `TOOL-DEVEX-11..17`, `REG-EXP-01..04`, `make check-q`, `make audit-workspace`, `make audit-dead-refs`, `make audit-parquet-meta`, `make ssot-publish`, `make status`, `make budget` et à l'architecture `3` blocs `[GLOBAL-ARC-31]` (`workspace_targets`, `forbidden_git_prefixes: ["modules/", "orchestrator/"]`, renvoi vers `orchestrator/docs/CUTOVER_RUNBOOK.md`) ; aligner `decouplage_cqrs_et_scalabilite_be.md` sur `EXPORTS` et la distinction `COMMERCIAL` (`benelux_fr_de`) vs `TEST_ONLY`.
2. **Audit & Maintien de Fraîcheur de `docs/guides/qa_and_exports/dag_exports_et_catalogue_datarade.md` (Stages `10..40`, Kit Plat `01..06` & Portail HTML `5` Niveaux)** :
   - Auditer et maintenir la fraîcheur du guide existant `docs/guides/qa_and_exports/dag_exports_et_catalogue_datarade.md` face aux Stages `10..30` (+ `40`) du DAG `exports` (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`, `exp_assemble_portal_kits_and_map`, `exp_validate_sandbox_and_publish`), `config/contracts/contract_exp_commercial_packs.yaml`, les `3` CSV commerciaux (`config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`) + `core/utils/config/exports_catalog_loader.py`, `REG-EXP-01..04`, `make exp-activate`, `make exports`, `make exp-docs` (`catalog_version=`, `map_view`), kit plat `01..06` + compagnons `.txt` + `s3_upload_manifest.json`, portail HTML `5` niveaux, SQL DuckDB (`config/templates/exports/datarade_business_sql_templates.yaml`) & SVG/PNG `0%` violet.
3. **Validation DooD `geo-sandbox`, Versions `vX.XX`/`vX.XX.YY` & Gouvernance `data/pins/v*/release.json`** :
   - Auditer `geo_sandbox_test_guide.md` pour l'harmonisation des versions au format canonique `vX.XX` / `vX.XX.YY` (`0` version chiffrée), la surcharge `catalog_version=`, `make common-export` (`tools/export_common_release.py` `[TOOL-DEVEX-14]`), `make ssot-publish` (`[TOOL-DEVEX-17]`), `make status` (`tools/live_status.py` `[TOOL-DEVEX-09]`), `make sandbox-build`, `make sandbox-validate`, `tools/sandbox_validator.py`, `make audit-parquet-meta dag=exports fail_on_error=1` et `make pins` (`data/pins/v*/release.json`, `data/pins/latest/exports`, `pin:latest/iso`, `0` symlink legacy).

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice d'audit dynamique de `docs/guides/qa_and_exports/*.md`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[REG-EXP-04]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make audit-workspace`, `make pins`, `make capsule-inspect`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des commandes de validation dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
