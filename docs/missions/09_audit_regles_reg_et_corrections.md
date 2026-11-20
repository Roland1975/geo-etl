# docs/missions/09_audit_regles_reg_et_corrections.md
# VERSION ID: 02
# Demande Récurrente 09 — Audit Exhaustif des Règles Métier & Géospatiales (`REG-*`)

## Esprit & Problème à Résoudre
Vérifier de bout en bout la fidélité algorithmique, géométrique et statistique de toutes les règles métier du domaine (`docs/v${VERSION}/yaml/specs/reg/*.yaml`) face aux processeurs (`core/logic_*.py`, `core/mixins/**/*.py`), requêtes SQL (`core/sql/**/*.sql`), UDFs (`core/udfs/*.py`), référentiels CSV et tests de non-régression (`tests/reg/**`).

## Invariants & Critères de Succès
- **Fidélité complète du corpus `reg/`** : Chaque règle présente dans `docs/v${VERSION}/yaml/specs/reg/` (ingestion Data Lake/GTFS, hiérarchie administrative `L1..L5`, densification/indexation H3, déduplication anti-stacking Res 15, filtrage sémantique & sauvetage marques, Super Magnet Store Res 12, pyramide NMS, routage Valhalla K-NN anti-shadowing, matrice KPIs et tables larges Res 12) est implémentée sans écart et testée sur ses cas limites.
- **Sécurité des plans SQL & UDFs** : Aucune régression de performance ni violation `EXPLAIN` sous plafond `4GB` (`make sql-probe`).

## Pistes d'Exploration (`agy-inv`)
- Parcourir dynamiquement toutes les spécifications `docs/v${VERSION}/yaml/specs/reg/*.yaml` par famille fonctionnelle, comparer les formules, seuils et jointures décrits dans les YAML avec le code SQL/Python effectif et vérifier que les tests `tests/reg/**` exercent bien les cas limites (vides, doublons, frontières de strates, quotas saturés).

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]`, `[META-DRY-BENCHMARK]` & `[GLOBAL-ARC-28]`** : Respecter les plafonds fractals (`PROD <= 297/350L`, `SQL <= 101/120L`, `TEST <= 212/250L`, `YAML_SPEC <= 38/45L`), valider toute retouche SQL/UDF via `make sql-probe`, et bannir le SQL DDL/DML brut dans `tests/reg/**`.
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`), plus smoke-run ETL + `make capsule-inspect` si une logique métier est modifiée, et rapport dans `tmp/audit_report_<om_slug>.md`.
