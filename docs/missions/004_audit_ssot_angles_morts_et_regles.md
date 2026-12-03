# docs/missions/004_audit_ssot_angles_morts_et_regles.md
# Mission 004 [READ_ONLY_PLAN] — Audit Critique du Corpus Normatif SSOT, Angles Morts Scale-Up & Gouvernance
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make schema-probe`, `make impact`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Challenger de manière critique le corpus normatif lui-même (`docs/v${VERSION}/yaml/**`, `config/contracts/**`, `docs/guides/*.md`, `meta_prompt.yaml`, `docs/prompts/inv.txt`, `docs/prompts/run.txt`) afin de repérer les angles morts architecturaux, règles implicites non formalisées et directives obsolètes, puis planifier le durcissement mécanique des garde-fous.
- **Frontières explicites** : Distinct de `003_fix_alignement_ssot_ast_et_cfg.md` (alignement factuel code/INI/CSV/AST existant) et de `008_fix_regles_global_arc.md` / `009_fix_regles_reg.md` / `010_fix_regles_tool.md` (audits exhaustifs par famille de specs YAML).

## Axes d'Exploration Dynamiques (SSOT)
1. **Angles Morts Scale-Up & Invariants Critiques** :
   - Évaluer la couverture normative et mécanique des risques liés à la montée en charge multi-pays (`config/csv/perimeters_toi_cfg.csv`) : stabilité des tris Z-Order (`[GLOBAL-ARC-50]`), prévention des explosions combinatoires (`[GLOBAL-ARC-51]`), résilience aux territoires vides ou frontaliers (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-38]`) et intégrité des contrats de télémétrie (`[GLOBAL-ARC-46]`).
2. **Durcissement des Auditeurs Statiques sur la Souveraineté CSV (`[GLOBAL-ARC-30]`, `[GLOBAL-ARC-31]`)** :
   - Auditer `tools/mixins/audit_workspace/*.py` pour identifier les règles encore non vérifiées mécaniquement : couverture complète des `config/csv/*_cfg.csv` (colonne `enabled`, sentinelles canoniques `NONE`/`*`/`INHERIT`/`ALL_DAY`, BBOX SSOT `config/csv/perimeters_toi_cfg.csv`, `make check-footprint`), détection de colonnes mortes, de replis silencieux ou de règles métier littérales non externalisées.
3. **Cohérence Documentaire Mécanique & Guidage Agent** :
   - Examiner `tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py`, `meta_prompt.yaml` (`spec_routing_index`, `known_pitfalls`), `docs/prompts/` et `docs/guides/*.md` pour combler tout angle mort de détection (chemins disparus, cibles `make` invalides, versions périmées ou plafonds contredisant `config/ini/global_dags.ini` `[fractal_limits]`).

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect des plafonds `YAML_SPEC` et `TOOL` résolus depuis `config/ini/global_dags.ini` (`[fractal_limits]`).
- **Rapport & Manifeste** : Persister le diagnostic normatif dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
