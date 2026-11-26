# docs/missions/008_fix_regles_global_arc.md
# Mission 08 [WRITE_COMMIT] — Audit & Remédiation des Règles Architecturales (`GLOBAL-ARC`, `GLOBAL-CFG`, `GLOBAL-DEF`)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, puis rejeu iso-périmètre conditionnel au code pipeline (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` et comparaison `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) en phase `run` (repli `uccle_churchill` / `brussels` / `arlon_luxembourg` uniquement si `target_runs` est vide).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Passer au crible l'ensemble du socle normatif architectural (`docs/v${VERSION}/yaml/specs/global_arc/*.yaml`) pour garantir qu'aucune règle transverse n'a dérivé entre sa spécification YAML, son application dans le code de production/outillage et ses verrous statiques ou tests unitaires (`tests/global_arc/**`).

## Invariants & Critères de Succès
- **Couverture intégrale du répertoire `global_arc/`** : 100 % des spécifications présentes dans `docs/v${VERSION}/yaml/specs/global_arc/` (`GLOBAL-ARC-*`, `GLOBAL-CFG-*`, `GLOBAL-DEF-*`) sont alignées avec le code réel, disposent de `perimeters` exacts et sont verrouillées par un `test_binding` réellement discriminant (zéro faux positif ou test tautologique).
- **Verrouillage des invariants structurels critiques (`v1.62`)** : Confinement DuckDB (`ConnectionTracker`), projection métrique paramétrique `metric_crs` (`EPSG:3812` pour BE national, `EPSG:3035` pour corridors multi-pays/transfrontaliers, `always_xy = true`, zéro `EPSG:4326`, `[GLOBAL-ARC-10]`), interdiction d'`UNNEST` sur les étapes plates, fail-fast configuration/exceptions (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`), souveraineté `26/26 CSV` (`enabled` obligatoire, sentinelles `NONE`/`*`/`INHERIT`/`ALL_DAY`, BBOX SSOT `perimeters_toi_cfg.csv`, `[GLOBAL-ARC-30]`), Data Lake Silver (`[GLOBAL-ARC-32]`), CLI `stages=` (`[GLOBAL-ARC-35]`), parallélisme `spawn` LPT, throttling Parquet ZSTD, vues virtuelles Zero-RAM, macros bitwise H3, tri Z-Order, garde-fou anti-Cross-Join (`[GLOBAL-ARC-51]`) et gouvernance *N*-DAG `iso`/`infra`/`overture` (`[GLOBAL-ARC-52]`).

## Pistes d'Exploration (phase `inv`)
- Énumérer dynamiquement tous les YAML de `docs/v${VERSION}/yaml/specs/global_arc/` et croiser chaque règle avec son implémentation, son auditeur AST dans `tools/mixins/audit_workspace/*.py` et son test dans `tests/global_arc/**` pour repérer toute règle contournable ou test trop permissif.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`, `TAG_DRIVEN_TRACEABILITY` & `[GLOBAL-ARC-28]`** : Utiliser uniquement des tags SSOT valides (ou suffixe `-X`) et construire toutes les données de test via `self.given_table(...)`, `self.given_parquet(...)` ou `ContractMockBuilder` (zéro `CREATE TABLE` / `COPY` brut).
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), plus `make sql-probe` et rejeu iso-périmètre des triplets de `target_runs` (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`) si du code DAG/SQL est modifié.
- Livrable dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
