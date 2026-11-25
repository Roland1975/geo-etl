# docs/missions/008_fix_regles_global_arc.md
# Mission 08 [WRITE_COMMIT] — Audit & Remédiation des Règles Architecturales (`GLOBAL-ARC`, `GLOBAL-CFG`, `GLOBAL-DEF`)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, puis rejeu iso-périmètre `make activate aliases="0-100" release=<r> dataset=<d> toi=<t> && make etl` et comparaison `make capsule-inspect run=<new_run> compare=<ref_run>` (`Delta_Rows = +0`) en phase `run` (repli `uccle_churchill` uniquement si `target_runs` est vide).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Passer au crible l'ensemble du socle normatif architectural (`docs/v${VERSION}/yaml/specs/global_arc/*.yaml`) pour garantir qu'aucune règle transverse n'a dérivé entre sa spécification YAML, son application dans le code de production/outillage et ses verrous statiques ou tests unitaires (`tests/global_arc/**`).

## Invariants & Critères de Succès
- **Couverture intégrale du répertoire `global_arc/`** : 100 % des spécifications présentes dans `docs/v${VERSION}/yaml/specs/global_arc/` (`GLOBAL-ARC-*`, `GLOBAL-CFG-*`, `GLOBAL-DEF-*`) sont alignées avec le code réel, disposent de `perimeters` exacts et sont verrouillées par un `test_binding` réellement discriminant (zéro faux positif ou test tautologique).
- **Verrouillage des invariants structurels critiques** : Confinement DuckDB (`ConnectionTracker`), projection métrique unique (`EPSG:3812`, `always_xy = true`), interdiction d'`UNNEST` sur les étapes plates, fail-fast configuration/exceptions (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`), parallélisme `spawn` LPT, throttling Parquet ZSTD, vues virtuelles Zero-RAM, macros bitwise H3, tri Z-Order et garde-fou anti-Cross-Join (`[GLOBAL-ARC-51]`).

## Pistes d'Exploration (phase `inv`)
- Énumérer dynamiquement tous les YAML de `docs/v${VERSION}/yaml/specs/global_arc/` et croiser chaque règle avec son implémentation, son auditeur AST dans `tools/mixins/audit_workspace/*.py` et son test dans `tests/global_arc/**` pour repérer toute règle contournable ou test trop permissif.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`, `TAG_DRIVEN_TRACEABILITY` & `[GLOBAL-ARC-28]`** : Utiliser uniquement des tags SSOT valides (ou suffixe `-X`) et construire toutes les données de test via `self.given_table(...)`, `self.given_parquet(...)` ou `ContractMockBuilder` (zéro `CREATE TABLE` / `COPY` brut).
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), plus `make sql-probe` et rejeu iso-périmètre des triplets de `target_runs` (`make activate aliases="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`) si du code DAG/SQL est modifié.
- Livrable dans `${STEP_DIR}/final_report.md`.
