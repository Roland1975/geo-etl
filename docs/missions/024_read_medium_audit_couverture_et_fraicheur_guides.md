# docs/missions/024_read_medium_audit_couverture_et_fraicheur_guides.md
# Mission 024 [READ_ONLY] — Audit Diagnostique Transversal de Couverture & Fraîcheur des Guides (`docs/guides/`)
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_read -->

## Contexte
- **Finalité** : Audit diagnostique rapide monophase (`[SKIP RUN MONOPHASE]`, `COMMIT_SHA=READ_ONLY`, `0` mutation Git, `0` ETL, **`0` `AUTO_PLAN_MANIFEST` / `0` auto-spawn**) couvrant les `6` catégories de `docs/guides/` (`infra`, `theory`, `ssot_csv`, `pipeline_iso`, `qa_and_exports`, `devex_batch`) afin de dresser la cartographie factuelle de couverture, de fraîcheur et d'hygiène du corpus documentaire.
- **Vérité disque SSOT de référence** : `4` DAGs / `29` étapes actives (`7` `iso`, `9` `infra`, `9` `overture`, `4` `exports`), `28` CSV SSOT (`config/csv/*_cfg.csv`), `90` specs (`docs/ssot/yaml/specs/`), `6` modules `makefiles/*.mk` et `28` guides répartis sous `docs/guides/{infra,theory,ssot_csv,pipeline_iso,qa_and_exports,devex_batch}/{slug}.md`.
- **Frontières explicites** : Diagnostic pur sans spawn automatique ; les plans de remédiation par catégorie relèvent des missions `om-plan` `019`..`023`.

## Faits & Mesures
- **Sonde CLI composite unique (1 appel)** : `git status --short && make budget && make audit-workspace && make audit-dead-refs scope=docs/guides exclude_tests_only=1`.
- **Critère d'arrêt fermé** : Inventorier les `6` catégories de `docs/guides/`, croiser avec `tmp/repo_tree.txt`, `make audit-workspace` et `DocCoherenceAuditorMixin` (`tools/mixins/audit_workspace/mixin_doc_coherence_auditor.py`), puis produire le diagnostic synthétique dans `${STEP_DIR}/final_report.md` en passe unique monophase `READ_ONLY` (`[SKIP RUN MONOPHASE]`, `0` `AUTO_PLAN_MANIFEST`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY` (`[TOOL-DEVEX-07]`)** : `COMMIT_SHA=READ_ONLY`, `[SKIP RUN MONOPHASE]`, `0` mutation Git, `0` exécution `make etl`, **`0` bloc `AUTO_PLAN_MANIFEST` et `0` auto-spawn**.
- **Livrable** : Produire dans `${STEP_DIR}/final_report.md` une matrice couverture/fraîcheur des `6` catégories `docs/guides/`, la vérification de conformité `snake_case` / `0` fichier à plat / `0` lien cassé (`[GLOBAL-ARC-30]`) et des recommandations priorisées (renvoyant vers `019`..`023` pour action).

## Pistes d'Exploration
1. **Matrice de Couverture `docs/guides/` vs Topologie Dépôt (`4` DAGs / `29` Étapes / `28` CSV / `90` Specs / `6` `makefiles/*.mk`)** :
   - Mesurer la couverture de chaque catégorie (`infra`, `theory`, `ssot_csv`, `pipeline_iso`, `qa_and_exports`, `devex_batch`) face aux `4` DAGs, `29` étapes, `28` CSV SSOT, `90` specs et `6` `makefiles/*.mk` ; identifier les zones sous-documentées ou redondantes.
2. **Fraîcheur Factuelle & Détection de Liens Cassés (`make audit-workspace`)** :
   - Contrôler les références vers `core/`, `tools/`, `config/`, `tests/` et `docs/guides/` via `make audit-workspace` (`DocCoherenceAuditorMixin`) et relever tout écart factuel (compteurs, architecture v3, options CLI).
3. **Conformité Structurelle `snake_case` & Recommandations Priorisées (`0` Auto-Spawn)** :
   - Vérifier l'absence de fichier à plat sous `docs/guides/`, l'absence de sous-dossier imbriqué, le respect strict de `snake_case` (`^[a-z][a-z0-9_]*\.md$`) et classer les chantiers prioritaires par catégorie sans émettre de manifeste `AUTO_PLAN_MANIFEST`.

## Validation
- `git status --short && make budget && make audit-workspace`
- Vérifier que `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) contient la matrice des `6` catégories et les recommandations priorisées, avec `0` modification Git et `0` `AUTO_PLAN_MANIFEST`.

## Runs Cibles & Périmètre d'Inspection (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Inspection lecture seule du corpus `docs/guides/` et des métadonnées SSOT en passe unique monophase `inv_read` (`[SKIP RUN MONOPHASE]`, `COMMIT_SHA=READ_ONLY`) : `0` mutation Git, `0` exécution `make etl`, `0` `AUTO_PLAN_MANIFEST`.
<!-- <<< [TARGET_RUNS_END] -->
