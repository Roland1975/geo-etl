# docs/missions/024_read_medium_audit_couverture_et_fraicheur_guides.md
# Mission 024 [READ_ONLY] — Audit Diagnostique Transversal de Couverture & Fraîcheur des Guides (`docs/guides/`)
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_read -->

## Contexte
- **Finalité** : Audit diagnostique rapide monophase (`[SKIP RUN MONOPHASE]`, `COMMIT_SHA=READ_ONLY`, `0` mutation Git, `0` ETL, **`0` `AUTO_PLAN_MANIFEST` / `0` auto-spawn**) couvrant les `6` catégories fermées de `docs/guides/` (`infra`, `theory`, `ssot_csv`, `pipeline_iso`, `qa_and_exports`, `devex_batch`) afin de dresser la cartographie factuelle de couverture, de fraîcheur et d'hygiène du corpus documentaire.
- **Vérité disque SSOT dynamique (`HEAD`)** : Référentiel mesuré dynamiquement sur disque sans compteur figé — registre Multi-DAG vivant (`config/ini/global_dags.ini`, `config/ini/*_dag.ini`, `docs/ssot/yaml/pipeline/*.yaml`), catalogues CSV SSOT (`config/csv/*_cfg.csv`), contrats Parquet (`config/contracts/*.yaml`), specs normatives (`docs/ssot/yaml/specs/**/*.yaml`), modules `makefiles/*.mk` et corpus des `6` catégories `docs/guides/{infra,theory,ssot_csv,pipeline_iso,qa_and_exports,devex_batch}/*.md`.
- **Frontières explicites (`3` blocs `[GLOBAL-ARC-31]`)** : Périmètre strictement confiné à `docs/guides/` côté `geo-etl` (`workspace_targets` dans `config/agent_harness_contract.yaml` avec `forbidden_git_prefixes: ["modules/", "orchestrator/"]`), distinct des blocs isolés `modules/isfyou-builder/docs/` (catalogue miroir `modules/isfyou-builder/docs/missions/001..007_*.md`, prompts, specs) et `orchestrator/docs/` (catalogue miroir `orchestrator/docs/missions/001..007_*.md`, prompts, specs), ainsi que de `014_plan_high_isolation_etancheite_monorepo.md` (audit récurrent d'étanchéité monorepo `3` blocs `[GLOBAL-ARC-31]`) ; l'audit contrôle l'alignement des guides `geo-etl` sur les `3` blocs **sans sortir de `docs/guides/`**. Diagnostic pur sans auto-spawn : les plans de remédiation par catégorie relèvent des missions `om-plan` `019`..`023`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make audit-dead-refs scope=all exclude_tests_only=1`.
- **Critère d'arrêt fermé** : Inventorier les `6` catégories de `docs/guides/`, croiser avec `tmp/repo_tree.txt`, `config/agent_harness_contract.yaml`, `make audit-workspace` et `DocCoherenceAuditorMixin` (`tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py`), puis produire le diagnostic synthétique dans `${STEP_DIR}/final_report.md` en passe unique monophase `READ_ONLY` (`[SKIP RUN MONOPHASE]`, `0` `AUTO_PLAN_MANIFEST`, `0` auto-spawn).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY` (`[TOOL-DEVEX-07]`)** : `COMMIT_SHA=READ_ONLY`, `[SKIP RUN MONOPHASE]`, `0` mutation Git, `0` exécution `make etl`, **`0` bloc `AUTO_PLAN_MANIFEST` et `0` auto-spawn**.
- **Livrable** : Produire dans `${STEP_DIR}/final_report.md` : (a) la matrice couverture/fraîcheur des `6` catégories `docs/guides/` confrontée à la vérité disque dynamique `HEAD` (dont frontière `3` blocs `[GLOBAL-ARC-31]` sans sortir de `docs/guides/`, patch releases `vX.XX.YY` `[TOOL-DEVEX-14]`, publication SSOT `[TOOL-DEVEX-17]` et statut live découplé `[TOOL-DEVEX-09]`), (b) la conformité structurelle `snake_case` / `0` fichier à plat / `0` sous-dossier imbriqué / `0` lien cassé (`[GLOBAL-ARC-30]`), et (c) des recommandations priorisées renvoyant vers `019`..`023` pour action.

## Pistes d'Exploration
1. **Matrice de Couverture Dynamique `docs/guides/` vs Vérité Disque `HEAD`** :
   - Mesurer la couverture de chaque catégorie (`docs/guides/{infra,theory,ssot_csv,pipeline_iso,qa_and_exports,devex_batch}/*.md`) face à la topologie disque vivante (`config/ini/global_dags.ini`, `config/ini/*_dag.ini`, `docs/ssot/yaml/pipeline/*.yaml`, `config/csv/*_cfg.csv`, `config/contracts/*.yaml`, `docs/ssot/yaml/specs/**/*.yaml`, `makefiles/*.mk`) ; identifier les zones sous-documentées ou redondantes.
2. **Fraîcheur Factuelle, `3` Blocs, Nouveautés `HEAD` & Liens Cassés (`make audit-workspace`, `make audit-dead-refs`)** :
   - Contrôler les références vers `core/`, `tools/`, `config/`, `tests/` et `docs/guides/` via `make audit-workspace` (`DocCoherenceAuditorMixin`) et `make audit-dead-refs scope=all exclude_tests_only=1`, puis vérifier explicitement la fraîcheur des guides `geo-etl` sur :
     - la **frontière architecture `3` blocs `[GLOBAL-ARC-31]`** (`workspace_targets` dans `config/agent_harness_contract.yaml` : `geo-etl` vs `modules/isfyou-builder/docs/` et `orchestrator/docs/` incluant `orchestrator/docs/CUTOVER_RUNBOOK.md`, sans sortir de `docs/guides/`) ;
     - les **patch releases `vX.XX.YY` & export commun `[TOOL-DEVEX-14]`** (`origin_dag`, `change_reason`, `PATCH_{EXPORTS,ISO,INFRA,OVERTURE}`, `make common-export`, `tools/export_common_release.py`, `tools/manage_pins.py`, `core/utils/dag/pin_resolver.py`, `data/pins/v*/release.json`) ;
     - la **publication SSOT versionnée `[TOOL-DEVEX-17]`** (`make ssot-publish`, `data/ssot/`, `tools/publish_ssot.py`, `ssot_publication_contract`, `orchestrator/tools/batch_scheduler.py`, périmètre `target=orchestrator`) ;
     - le **statut live découplé `[TOOL-DEVEX-09]`** (`make status`, `tools/live_status.py` découplé AST de `batch_scheduler`).
3. **Conformité Structurelle `snake_case` & Recommandations Priorisées (`0` Auto-Spawn)** :
   - Vérifier l'absence de fichier à plat sous `docs/guides/`, l'absence de sous-dossier imbriqué, le respect strict de `snake_case` (`^[a-z][a-z0-9_]*\.md$`) et classer les chantiers prioritaires par catégorie (renvoyant vers `019`..`023`) sans émettre de manifeste `AUTO_PLAN_MANIFEST`.

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier que `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) contient la matrice des `6` catégories et les recommandations priorisées, avec `0` modification Git et `0` `AUTO_PLAN_MANIFEST`.

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Inspection lecture seule du corpus `docs/guides/` et des métadonnées SSOT en passe unique monophase `inv_read` (`[SKIP RUN MONOPHASE]`, `COMMIT_SHA=READ_ONLY`) : `0` mutation Git, `0` exécution `make etl`, `0` `AUTO_PLAN_MANIFEST`.
<!-- <<< [TARGET_RUNS_END] -->
