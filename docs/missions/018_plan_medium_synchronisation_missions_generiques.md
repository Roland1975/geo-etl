# docs/missions/018_plan_medium_synchronisation_missions_generiques.md
# Mission 018 [READ_ONLY_PLAN] — Audit Bi-Hebdomadaire & Synchronisation des Missions Génériques (`001`..`024`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité & Cadence** : Mission méta récurrente exécutée à **cadence bi-hebdomadaire (tous les 15 jours)** dédiée à l'audit automatique de fraîcheur, de conformité structurelle et de couverture du catalogue des `24` missions génériques suivies (`docs/missions/001`..`024`, plage réservée `001`..`049`, schéma strict `0XX_{read|plan|write}_{high|medium}_{slug}.md`) afin de prévenir toute dérive documentaire ou normative post-refonte.
- **Vérité disque SSOT de référence** : `4` DAGs / `29` étapes actives (`7` `iso`, `9` `infra`, `9` `overture`, `4` `exports`), `28` CSV SSOT, `29` contrats Parquet, `6` modules `makefiles/*.mk` (`04_dag_exports.mk` et `05_batch.mk` inclus), `91` specs (`18` `TOOL_*.yaml`, `REG-EXP-01..04`, `TOOL-DEVEX-01..17`), `17` dossiers SQL, `28` guides, `247` fichiers `test_*.py`, `config/audit_rules.yaml`, `config/agent_harness_contract.yaml` (`auto_spawn_read_only_contract`, `mission_catalog_conventions`), modes `om-read` et `om-plan` monophases (`[SKIP RUN MONOPHASE]`), garde-fous `[OPS-SENTINEL-ISO]` / `[OPS-TIMEOUT-GUARD]` / `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]` et plafonds `AGENTS.md <= 8 000 B`, `meta_prompt.yaml <= 175 L / <= 20 000 B`.
- **Frontières explicites** : Articulé avec `001_plan_medium_hygiene_dette_technique_et_fractales.md` (passe hebdomadaire de soustraction nette) et `016_plan_medium_ergonomie_agents_outils_et_empreinte_tokens.md` (FinOps bootstrap/KV-cache), et distinct de `003_plan_medium_alignement_ssot_ast_et_cfg.md` (bijection 7 couches SSOT code/INI/CSV), de `004_plan_high_ssot_angles_morts_et_regles.md` (audit critique du corpus normatif global) et de `007_plan_medium_agy_forensics_et_guardrails.md` (forensique AGY/PTY).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `for f in docs/missions/0[0-4][0-9]_*.md; do make om-lint file="$f"; done && git status --short && make budget && make audit-workspace`.
- **Seuils bloquants `0 OVER` (`[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=350L`, `SQL<=120L`, `TOOL<=250L`, `TEST<=300L`, `INI<=140L`, `YAML_SPEC<=45L`, `conftest<=60L` (`NEAR >= 85%` en vigie informative ; `AGENTS.md <= 8 000 B`, `meta_prompt.yaml <= 175 L / <= 20 000 B`).
- **Critère d'arrêt fermé & report des cotes** : Croiser les `24` missions `001`..`024`, `DocCoherenceAuditorMixin` (`tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py`), `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`, `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml`, `config/agent_harness_contract.yaml`, `AGENTS.md` et `meta_prompt.yaml` ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, maintien `24/24 OK` sur `make om-lint`, zéro compteur ou injonction obsolète filtré par `DocCoherenceAuditorMixin._OBSOLETE_COUNT_RE`, respect de `AGENTS.md <= 8 000 B` et `meta_prompt.yaml <= 175 L / <= 20 000 B`, et synchronisation du compteur dans `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py` et `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml`.
- **Livrable** : la matrice de fraîcheur `001`..`024` dans `${STEP_DIR}/final_report.md` (SSOT `auto_spawn_read_only_contract` : `config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `docs/prompts/inv_plan.txt`).

## Pistes d'Exploration
1. **Nommage Structuré Strict, Conformité `make om-lint` & En-têtes L1..L4 (`[TOOL-DEVEX-07]`, `[GLOBAL-ARC-30]`)** :
   - Vérifier `24/24 OK` (`tools/om_manager.py`, `tools/mixins/om_manager/mixin_om_linter.py`), le schéma strict `0XX_{read|plan|write}_{high|medium}_{slug}.md`, la bijection préfixe mode <-> L3 MODE (`DocCoherenceAuditorMixin`), L4 `OM_TEMPLATE` (`om_plan` sur `001`..`005` & `007`..`023`, `om_write` sur `006`, `om_read` sur `024`), l'ordre des `6` sections canoniques + `TARGET_RUNS` post-`Validation`, et zéro version figée, CRS banni, ancien nom, cible `make` inconnue, chemin mort ou compteur/injonction obsolète filtré par `DocCoherenceAuditorMixin._OBSOLETE_COUNT_RE`.
2. **Synchronisation Topologie `4` DAGs / `29` Étapes, `6` Makefiles & `91` Specs (`docs/ssot/yaml/**`)** :
   - Confronter chaque mission `001`..`024` à l'état disque courant : `4` DAGs / `29` étapes (`config/ini/{global_dags,infra_dag,overture_dag,exports_dag}.ini`), `6` `makefiles/*.mk` (`04_dag_exports.mk`, `05_batch.mk` inclus), `28` CSV SSOT, `29` contrats Parquet, `91` specs (`18` `TOOL_*.yaml`, `REG-EXP-01..04`, `TOOL-DEVEX-01..17`), `17` dossiers SQL, `28` guides, `247` fichiers `test_*.py`, `config/audit_rules.yaml`, `config/agent_harness_contract.yaml`, modes `om-read` et `om-plan` monophases et garde-fous `[OPS-SENTINEL-ISO]` / `[OPS-TIMEOUT-GUARD]` / `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]`.
3. **Couverture Catalogue, Frontières Inter-Missions & Synchronisation Compteur (`[GLOBAL-ARC-30]`)** :
   - Vérifier l'absence de doublon ou d'angle mort entre `001`..`024` (dont l'articulation avec `001` passe hebdomadaire et `016` FinOps), l'alignement du compteur, des modes et des plafonds `AGENTS.md <= 8 000 B` / `meta_prompt.yaml <= 175 L / <= 20 000 B` dans `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`, `config/agent_harness_contract.yaml` (`auto_spawn_read_only_contract`, `mission_catalog_conventions`), `meta_prompt.yaml` (`spec_routing_index`) et `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml`, puis planifier toute remise à niveau par sous-lot `WRITE_COMMIT` atomique.

## Validation
- `for f in docs/missions/0[0-4][0-9]_*.md; do make om-lint file="$f"; done && git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice de fraîcheur `001`..`024`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-07]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make om-lint`, `make audit-workspace`, `make budget`, `make capsule-inspect`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
