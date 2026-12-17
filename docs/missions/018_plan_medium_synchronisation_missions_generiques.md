# docs/missions/018_plan_medium_synchronisation_missions_generiques.md
# Mission 018 [READ_ONLY_PLAN] — Audit Bi-Hebdomadaire & Synchronisation des Missions Génériques (`001`..`018`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité & Cadence** : Mission méta récurrente exécutée à **cadence bi-hebdomadaire (tous les 15 jours)** dédiée à l'audit automatique de fraîcheur, de conformité structurelle et de couverture du catalogue des `18` missions génériques suivies (`docs/missions/001`..`018`, plage réservée `001`..`049`, schéma strict `0XX_{read|plan|write}_{high|medium}_{slug}.md`) afin de prévenir toute dérive documentaire ou normative post-refonte.
- **Vérité disque SSOT de référence** : `4` DAGs / `29` étapes actives (`7` `iso`, `9` `infra`, `9` `overture`, `4` `exports`), `28` CSV SSOT, `29` contrats Parquet, `6` modules `makefiles/*.mk` (`04_dag_exports.mk` et `05_batch.mk` inclus), `90` specs (`REG-EXP-01..04`, `TOOL-DEVEX-01..16`), `17` dossiers SQL, `28` guides, `238` fichiers `test_*.py` (`245` cas `pytest`), modes `om-read` et `om-plan` monophases (`[SKIP RUN MONOPHASE]`), garde-fous `[OPS-SENTINEL-ISO]` / `[OPS-TIMEOUT-GUARD]` / `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]` et plafond `meta_prompt.yaml <= 32 000 B`.
- **Frontières explicites** : Distinct de `003_plan_medium_alignement_ssot_ast_et_cfg.md` (bijection 7 couches SSOT code/INI/CSV), de `004_plan_high_ssot_angles_morts_et_regles.md` (audit critique du corpus normatif global) et de `007_plan_medium_agy_forensics_et_guardrails.md` (forensique AGY/PTY).

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `for f in docs/missions/0[0-1][0-9]_*.md; do make om-lint file="$f"; done && git status --short && make budget && make audit-workspace`.
- **Seuils effectifs `0 NEAR` (`< 85%` de `[fractal_limits]` / `[global]` dans `config/ini/global_dags.ini`)** : `PROD<=297L`, `SQL<=101L`, `TOOL<=212L`, `TEST<=212L`, `INI<=118L`, `YAML_SPEC<=38L`, `conftest<=50L` (+ `meta_prompt.yaml <= 32 000 B`).
- **Critère d'arrêt fermé & report des cotes** : Croiser les `18` missions `001`..`018`, `DocCoherenceAuditorMixin` (`tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py`), `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`, `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml` et `meta_prompt.yaml` ; reporter directement les cotes exactes `[NL/MAXL | def=N/MAX]` dans `${STEP_DIR}/final_report.md` en passe unique `om-plan` monophase (`[SKIP RUN MONOPHASE]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, maintien `18/18 OK` sur `make om-lint`, respect de `meta_prompt.yaml <= 32 000 B` et synchronisation du compteur dans `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py` et `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml`.
- **Livrable `AUTO_PLAN_MANIFEST` & checklist anti-pièges** : Persister la matrice de fraîcheur `001`..`018` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` conforme à `auto_spawn_read_only_contract` (`meta_prompt.yaml`) : `<= 12` fichiers hors `docs/` par sous-lot `WRITE_COMMIT`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, mention *"édition iso-lignes"* si `NL >= 80% MAXL`, `requires_etl_replay: true` strict (même sur `tools/`/`docs/`), `4` jetons `validation_cmd` (`make iso-activate`, `make etl`, `make capsule-inspect`, `compare=`), `0` chevron hors whitelist CLI (`{stage}`, `{slug}`), et **ne jamais écrire de directive mode lecture seule dans le bloc YAML `AUTO_PLAN_MANIFEST`** (utiliser les termes `om-read` / `om-plan` dans `title`, `context_source` et `objectives`).

## Pistes d'Exploration
1. **Nommage Structuré Strict, Conformité `make om-lint` & En-têtes L1..L4 (`[TOOL-DEVEX-07]`, `[GLOBAL-ARC-30]`)** :
   - Vérifier `18/18 OK` (`tools/om_manager.py`, `tools/mixins/om_manager/mixin_om_linter.py`), le schéma strict `0XX_{read|plan|write}_{high|medium}_{slug}.md`, la bijection préfixe mode <-> L3 MODE (`DocCoherenceAuditorMixin`), L4 `OM_TEMPLATE` (`om_plan` sur `001`..`005` & `007`..`018`, `om_write` sur `006`), l'ordre des `6` sections canoniques + `TARGET_RUNS` post-`Validation`, et zéro version figée, CRS banni, ancien nom, cible `make` inconnue ou chemin mort.
2. **Synchronisation Topologie `4` DAGs / `29` Étapes, `6` Makefiles & `90` Specs (`docs/ssot/yaml/**`)** :
   - Confronter chaque mission `001`..`018` à l'état disque courant : `4` DAGs / `29` étapes (`config/ini/{global_dags,infra_dag,overture_dag,exports_dag}.ini`), `6` `makefiles/*.mk` (`04_dag_exports.mk`, `05_batch.mk` inclus), `28` CSV SSOT, `29` contrats Parquet, `90` specs (`REG-EXP-01..04`, `TOOL-DEVEX-01..16`), `17` dossiers SQL, `28` guides, `238` fichiers `test_*.py` (`245` cas `pytest`), modes `om-read` et `om-plan` monophases et garde-fous `[OPS-SENTINEL-ISO]` / `[OPS-TIMEOUT-GUARD]` / `[OPS-VALHALLA-MEM]` / `[OPS-CONCURRENCY-GUARD]`.
3. **Couverture Catalogue, Frontières Inter-Missions & Synchronisation Compteur (`[GLOBAL-ARC-30]`)** :
   - Vérifier l'absence de doublon ou d'angle mort entre `001`..`018`, l'alignement du compteur, des modes et du plafond `meta_prompt.yaml <= 32 000 B` dans `tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py`, `meta_prompt.yaml` (`spec_routing_index`, `mission_catalog_conventions`) et `docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_30.yaml`, puis planifier toute remise à niveau par sous-lot `WRITE_COMMIT` atomique.

## Validation
- `for f in docs/missions/0[0-1][0-9]_*.md; do make om-lint file="$f"; done && git status --short && make budget && make audit-workspace`
- Vérifier la présence de la matrice de fraîcheur `001`..`018`, des cotes `[NL/MAXL | def=N/MAX]` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-07]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make om-lint`, `make audit-workspace`, `make budget`, `make capsule-inspect`) en passe unique monophase `inv_plan` (`[SKIP RUN MONOPHASE]`), `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
