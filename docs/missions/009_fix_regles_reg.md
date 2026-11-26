# docs/missions/009_fix_regles_reg.md
# Mission 09 [WRITE_COMMIT] — Audit & Remédiation des Règles Métier & Géospatiales (`REG-*`)
<!-- MODE: WRITE_COMMIT | MUTATIONS: ALLOWED | DELIVERABLE: CODE_SPECS_TESTS_AND_REPORT -->

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `inv`, puis rejeu iso-périmètre conditionnel au code pipeline (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` et comparaison `make capsule-inspect run=<new_run> compare=<ref_run>`, `Delta_Rows = +0`) en phase `run` (repli `uccle_churchill` / `brussels` / `arlon_luxembourg` uniquement si `target_runs` est vide).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Vérifier de bout en bout la fidélité algorithmique, géométrique et statistique de toutes les règles métier du domaine (`docs/v${VERSION}/yaml/specs/reg/*.yaml`) face aux processeurs (`core/logic_*.py`, `core/mixins/**/*.py`), requêtes SQL (`core/sql/**/*.sql`), UDFs (`core/udfs/*.py`), référentiels CSV et tests de non-régression (`tests/reg/**`).

## Invariants & Critères de Succès
- **Fidélité complète du corpus `reg/` (`v1.62`)** : Chaque règle présente dans `docs/v${VERSION}/yaml/specs/reg/` (ingestion Data Lake Silver `2026-11-26` & élection de date P90 `[REG-GEN-DAT-01]`/`[REG-GTFS-01]`, double enveloppe halo multi-pays `[REG-DL-02]`, DAG Bronze Overture `[REG-DL-03]`, hiérarchie administrative `L1..L5` multi-pays `BE + LU` actifs et `division_levels_cfg.csv` avec `enabled`, densification/indexation H3, déduplication anti-stacking Res 15, filtrage sémantique & sauvetage marques, Super Magnet Store Res 12, pyramide NMS, cache incrémental `H3 Res 6` & isochrones offline `Res 9` `[REG-VAL-10]` à `[REG-VAL-12]`, routage hybride 2 régimes Discret K-NN + Pôles NMS anti-shadowing, matrice KPIs et tables larges Res 12) est implémentée sans écart et testée sur ses cas limites.
- **Sécurité des plans SQL & UDFs** : Aucune régression de performance ni violation `EXPLAIN` sous plafond `4GB` (`make sql-probe`).

## Pistes d'Exploration (phase `inv`)
- Parcourir dynamiquement toutes les spécifications `docs/v${VERSION}/yaml/specs/reg/*.yaml` par famille fonctionnelle, comparer les formules, seuils et jointures décrits dans les YAML avec le code SQL/Python effectif et vérifier que les tests `tests/reg/**` exercent bien les cas limites (vides, doublons, frontières de strates, quotas saturés).

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`, `[META-DRY-BENCHMARK]` & `[GLOBAL-ARC-28]`** : Respecter les plafonds fractals (`PROD <= 297/350L`, `SQL <= 101/120L`, `TEST <= 212/250L`, `YAML_SPEC <= 38/45L`), valider toute retouche SQL/UDF via `make sql-probe`, et bannir le SQL DDL/DML brut dans `tests/reg/**`.
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), plus rejeu iso-périmètre des triplets de `target_runs` (`make etl-activate stages="0-100" release=<r> dataset=<d> toi=<t> && make etl` + `make capsule-inspect run=<new_run> compare=<ref_run>`) si une logique métier est modifiée, et rapport dans `${STEP_DIR}/final_report.md`.
- **`MODE: WRITE_COMMIT` (Diagnostic & Remédiation Directe)** : Corriger directement dans le dépôt les écarts détectés (code, specs YAML, tests, docs), valider via `make check-q` (`4/4 OK`) et commiter le résultat ; ne laisser sous forme de proposition d'OM dans `${STEP_DIR}/final_report.md` que les chantiers hors périmètre ou nécessitant un arbitrage architectural.
