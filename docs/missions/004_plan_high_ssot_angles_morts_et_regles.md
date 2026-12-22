# docs/missions/004_plan_high_ssot_angles_morts_et_regles.md
# Mission 004 [READ_ONLY_PLAN] — Audit Critique du Corpus Normatif SSOT, Angles Morts Scale-Up & Gouvernance
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Challenger de manière critique le corpus normatif complet (`AGENTS.md` `<= 8 000 B`, `config/agent_harness_contract.yaml`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `91` specs `docs/ssot/yaml/specs/**/*.yaml` incluant `REG-EXP-01..04` et `TOOL-DEVEX-12..17`, `29` contrats Parquet, `28` CSV SSOT, `4` DAGs / `29` étapes, `6` `makefiles/*.mk`, `28` guides dont `docs/guides/qa_and_exports/geo_sandbox_test_guide.md` et `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md`, `meta_prompt.yaml` `<= 135 L / <= 14 000 B` (garde dur `20 000 B` dans `DocCoherenceAuditorMixin`), les `6` prompts spécialisés `docs/prompts/inv_read.txt`, `docs/prompts/run_read.txt`, `docs/prompts/inv_plan.txt`, `docs/prompts/run_plan.txt`, `docs/prompts/inv_write.txt`, `docs/prompts/run_write.txt`, les `2` replis `docs/prompts/inv.txt` / `docs/prompts/run.txt`, les `3` templates `docs/prompts/om_read.txt`, `docs/prompts/om_plan.txt`, `docs/prompts/om_write.txt` et les modes `om-read` et `om-plan` monophases (`[SKIP RUN MONOPHASE]`)) afin de repérer les angles morts et planifier le durcissement mécanique des garde-fous.
- **Frontières explicites** : Distinct de `003_plan_medium_alignement_ssot_ast_et_cfg.md` (alignement factuel code/INI/CSV/AST existant) et de `008_plan_medium_regles_global_arc_socle_et_dags.md`..`013_plan_medium_regles_tool.md` (audits exhaustifs par famille de specs YAML).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make om-lint && make audit-dead-refs exclude_tests_only=1` (+ contrôle taille `wc -c AGENTS.md <= 8 000 B`, `wc -l -c meta_prompt.yaml <= 135 L / <= 14 000 B` (garde dur `20 000 B` dans `DocCoherenceAuditorMixin`), `config/agent_harness_contract.yaml`).
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative).
- **Critère d'arrêt fermé & report des cotes** : N'ouvrir un fichier normatif ou un auditeur statique que sur angle mort documenté, alerte de sonde CLI ou liste fermée des gardes ci-dessous ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds `0 OVER` (`YAML_SPEC<=45L`, `TOOL<=250L`, `TEST<=300L`, `NEAR >= 85%` informatif, `AGENTS.md <= 8 000 B`, `meta_prompt.yaml <= 135 L / <= 14 000 B`, garde dur `20 000 B` dans `DocCoherenceAuditorMixin`).
- **Livrable** : le diagnostic normatif dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Angles Morts Scale-Up, Gardes Pré-Vol Multi-DAG & Invariants OPS** :
   - Évaluer la couverture normative et mécanique des risques multi-pays (`config/csv/perimeters_toi_cfg.csv`) : gardes pré-vol `core/utils/dag/overture_v3_guard.py`, `core/utils/dag/infra_pillars_guard.py`, `core/utils/dag/exports_preflight_guard.py` et résolution de pins `core/utils/dag/pin_resolver.py` ; stabilité Z-Order (`[GLOBAL-ARC-50]`), prévention des explosions combinatoires (`[GLOBAL-ARC-51]`), résilience territoires vides/frontaliers (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-38]`), télémétrie (`[GLOBAL-ARC-46]`) et discipline opérationnelle `[OPS-SENTINEL-ISO]`, `[OPS-TIMEOUT-GUARD]`, `[OPS-VALHALLA-MEM]`, `[OPS-CONCURRENCY-GUARD]`.
2. **Durcissement des Auditeurs Statiques CSV & Diagnostics `TOOL-DEVEX-11..16` (`[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`, `[TOOL-DEVEX-11]`, `[REG-EXP-01]`, `[REG-EXP-04]`)** :
   - Auditer `tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py` et `tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py` pour identifier les règles non encore vérifiées mécaniquement sur les `28` CSV SSOT (`enabled`, sentinelles `NONE`/`*`/`INHERIT`/`ALL_DAY`, BBOX `config/csv/perimeters_toi_cfg.csv`, `make check-footprint`, routage commercial non-cartésien `AGENTS.md`).
   - Vérifier la complétude de `docs/ssot/yaml/specs/tool/TOOL_DEVEX_11.yaml`..`TOOL_DEVEX_16.yaml`, `REG_EXP_01..04.yaml` et des sondes `make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`.
3. **Cohérence Documentaire Mécanique, Budget `meta_prompt.yaml` & Prompts Agent (`[TOOL-DEVEX-07]`)** :
   - Examiner `meta_prompt.yaml` (`<= 135 L / <= 14 000 B`, garde dur `20 000 B` dans `DocCoherenceAuditorMixin`, `spec_routing_index`, `known_pitfalls`), `AGENTS.md` (`<= 8 000 B`), `config/agent_harness_contract.yaml`, `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `tools/om_manager.py` (`make om-lint`), les `6` prompts spécialisés + `2` replis + `3` templates OM (dont `om-read` et `om-plan` monophases `[SKIP RUN MONOPHASE]`) et les `28` guides (`docs/guides/qa_and_exports/geo_sandbox_test_guide.md`, `docs/guides/devex_batch/agy_batch_debugging_and_recovery.md`) pour combler tout angle mort (chemins disparus, cibles `make` invalides, versions figées ou plafonds contredisant `config/ini/global_dags.ini`).

## Validation
- `git status --short && make budget && make audit-workspace && make om-lint`
- Vérifier la présence du diagnostic normatif, de la mesure `wc -c meta_prompt.yaml`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
