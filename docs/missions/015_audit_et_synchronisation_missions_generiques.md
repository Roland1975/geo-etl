# docs/missions/015_audit_et_synchronisation_missions_generiques.md
# Mission 015 [READ_ONLY_PLAN] — Audit Bi-Hebdomadaire & Synchronisation des Missions Génériques (`001`..`015`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité & Cadence** : Mission méta récurrente exécutée à **cadence bi-hebdomadaire (tous les 15 jours)** dédiée à l'audit automatique de fraîcheur, de conformité structurelle et de couverture du catalogue des missions génériques suivies (`docs/missions/001..015_*.md`, plage réservée `001`..`049`) afin de prévenir toute dérive documentaire ou normative post-refonte.
- **Frontières explicites** : Distinct de `003_fix_alignement_ssot_ast_et_cfg.md` (bijection 7 couches SSOT code/INI/CSV), de `004_audit_ssot_angles_morts_et_regles.md` (audit critique du corpus normatif global) et de `007_audit_agy_forensics_et_guardrails.md` (forensique AGY/PTY).

## Faits & Mesures
- **Conformité mécanique `001`..`015`** : Exécuter en lecture seule `make om-lint` sur `100%` des missions génériques suivies (`15/15 OK` attendu), `make audit-workspace` (`DocCoherenceAuditorMixin._collect_generic_mission_issues()` dans `tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py`) et `make budget`.
- **Confrontation SSOT vivante** : Croiser chaque mission `001`..`015` avec `config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`, `makefiles/00_helpers.mk`, `makefiles/01_dag_overture.mk`, `makefiles/02_dag_infra.mk`, `makefiles/03_dag_iso.mk`, `makefiles/05_batch.mk`, `docs/ssot/yaml/**` et `meta_prompt.yaml`.

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, maintien `15/15 OK` sur `make om-lint`, respect strict de `meta_prompt.yaml` (`<= 220` lignes) et synchronisation du compteur dans `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py` et `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml`.
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister la matrice de fraîcheur `001`..`015` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml`) planifiant toute remise à niveau par sous-lots `WRITE_COMMIT` atomiques (`<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Conformité Mécanique `make om-lint` & En-têtes L1..L4 (`[TOOL-DEVEX-07]`, `[GLOBAL-ARC-30]`)** :
   - Vérifier `15/15 OK` (`tools/om_manager.py`, `tools/mixins/om_manager/mixin_om_linter.py`), la présence de L4 `OM_TEMPLATE` (`om_plan` sur `001`..`005` & `007`..`015`, `om_write` sur `006`), l'ordre exact des `6` sections canoniques + `TARGET_RUNS` post-`Validation`, ainsi que l'absence de placeholders interdits, versions figées, CRS bannis, références obsolètes ou cibles `make` inconnues.
2. **Synchronisation Topologie Multi-DAG, Cibles `makefiles/*.mk` & Specs `docs/ssot/yaml/**`** :
   - Confronter chaque mission `001`..`015` à l'état courant des `25` étapes (`config/ini/global_dags.ini`, `config/ini/infra_dag.ini`, `config/ini/overture_dag.ini`), des cibles de `makefiles/*.mk`, des contrats `config/contracts/*.yaml`, des `25` CSV `config/csv/*_cfg.csv`, des specs `docs/ssot/yaml/specs/**/*.yaml` (jusqu'à `TOOL-DEVEX-11` et futures specs) et des garde-fous `[OPS-TIMEOUT-GUARD]` / `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]` (`meta_prompt.yaml`).
3. **Couverture Catalogue, Frontières Inter-Missions & Synchronisation Compteur (`[GLOBAL-ARC-30]`)** :
   - Vérifier l'absence de doublon ou d'angle mort entre `001`..`015`, l'alignement du compteur et des modes dans `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`, `meta_prompt.yaml` (`spec_routing_index`, `mission_catalog_conventions`) et `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml`, et planifier toute mise à jour par sous-lot `WRITE_COMMIT` atomique.

## Validation
- `for f in docs/missions/0[0-1][0-9]_*.md; do make om-lint file="$f"; done && git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice de fraîcheur `001`..`015` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-07]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make om-lint`, `make audit-workspace`, `make budget`, `make capsule-inspect`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
