# docs/missions/004_audit_ssot_angles_morts_et_regles.md
# Mission 004 [READ_ONLY_PLAN] — Audit Critique du Corpus Normatif SSOT, Angles Morts Scale-Up & Gouvernance
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Challenger de manière critique le corpus normatif lui-même (`docs/ssot/yaml/**`, `config/contracts/**`, `docs/guides/*.md`, `meta_prompt.yaml`, les `6` prompts spécialisés `docs/prompts/inv_read.txt`, `docs/prompts/run_read.txt`, `docs/prompts/inv_plan.txt`, `docs/prompts/run_plan.txt`, `docs/prompts/inv_write.txt`, `docs/prompts/run_write.txt`, les replis `docs/prompts/inv.txt` / `docs/prompts/run.txt` et les `3` templates OM `docs/prompts/om_read.txt`, `docs/prompts/om_plan.txt`, `docs/prompts/om_write.txt`) afin de repérer les angles morts architecturaux, règles implicites non formalisées et directives obsolètes, puis planifier le durcissement mécanique des garde-fous.
- **Frontières explicites** : Distinct de `003_fix_alignement_ssot_ast_et_cfg.md` (alignement factuel code/INI/CSV/AST existant) et de `008_fix_regles_global_arc.md` / `009_fix_regles_reg.md` / `010_fix_regles_tool.md` (audits exhaustifs par famille de specs YAML).

## Faits & Mesures
- **Sondes normatives** : Vérifier l'état courant des auditeurs statiques via `make budget`, `make audit-workspace` et `make om-lint` (`tools/om_manager.py`).
- **Couverture V3 & OPS** : Contrôler la formalisation dans `meta_prompt.yaml` et `docs/ssot/yaml/specs/tool/TOOL_DEVEX_11.yaml` des sondes `[TOOL-DEVEX-11]` (`make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`) et des `3` garde-fous opérationnels `[OPS-TIMEOUT-GUARD]`, `[OPS-VALHALLA-MEM]` et `[OPS-CONCURRENCY-GUARD]`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect des plafonds `YAML_SPEC` et `TOOL` résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister le diagnostic normatif dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Angles Morts Scale-Up, Gardes V3 & Invariants Critiques** :
   - Évaluer la couverture normative et mécanique des risques multi-pays (`config/csv/perimeters_toi_cfg.csv`) : gardes pré-vol `core/utils/dag/overture_v3_guard.py` et `core/utils/dag/infra_pillars_guard.py`, stabilité Z-Order (`[GLOBAL-ARC-50]`), prévention des explosions combinatoires (`[GLOBAL-ARC-51]`), résilience territoires vides/frontaliers (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-38]`), télémétrie (`[GLOBAL-ARC-46]`) et discipline `[OPS-TIMEOUT-GUARD]` / `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]`.
2. **Durcissement des Auditeurs Statiques CSV & Diagnostics `[TOOL-DEVEX-11]` (`[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`)** :
   - Auditer `tools/mixins/audit_workspace/mixin_csv_sovereignty_auditor.py` et `tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py` pour identifier les règles non encore vérifiées mécaniquement : couverture complète des `config/csv/*_cfg.csv` (`enabled`, sentinelles canoniques `NONE`/`*`/`INHERIT`/`ALL_DAY`, BBOX SSOT `config/csv/perimeters_toi_cfg.csv`, `make check-footprint`), colonnes mortes, replis silencieux et règles métier codées en dur.
   - Vérifier la complétude de `docs/ssot/yaml/specs/tool/TOOL_DEVEX_11.yaml` et des sondes `make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`.
3. **Cohérence Documentaire Mécanique, Templates OM & Guidage Agent (`[TOOL-DEVEX-07]`)** :
   - Examiner `meta_prompt.yaml` (`spec_routing_index`, `known_pitfalls`), `tools/om_manager.py` (`make om-lint`), les `6` prompts spécialisés `docs/prompts/inv_read.txt`, `docs/prompts/run_read.txt`, `docs/prompts/inv_plan.txt`, `docs/prompts/run_plan.txt`, `docs/prompts/inv_write.txt`, `docs/prompts/run_write.txt`, les replis `docs/prompts/inv.txt` / `docs/prompts/run.txt`, les `3` templates `docs/prompts/om_read.txt`, `docs/prompts/om_plan.txt`, `docs/prompts/om_write.txt` et `docs/guides/*.md` pour combler tout angle mort (chemins disparus, cibles `make` invalides, versions périmées ou plafonds contredisant `config/ini/global_dags.ini` `[fractal_limits]`).

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier la présence du diagnostic normatif et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
