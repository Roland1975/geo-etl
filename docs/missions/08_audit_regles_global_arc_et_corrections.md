# docs/missions/08_audit_regles_global_arc_et_corrections.md
# VERSION ID: 01
# Demande Récurrente 08 — Audit Exhaustif des Règles Architecturales (`GLOBAL-ARC`, `GLOBAL-CFG`, `GLOBAL-DEF`) & Corrections

## Contexte & Objectif
Passer en revue l'intégralité des spécifications architecturales et de configuration transverses situées sous `docs/v${VERSION}/yaml/specs/global_arc/` (`GLOBAL_ARC_*.yaml`, `GLOBAL_CFG_01.yaml`, `GLOBAL_CFG_02.yaml`, `GLOBAL_DEF_TOI.yaml`), vérifier leur application effective dans le code de production (`main.py`, `config/`, `core/`, `executors/`, `tools/`) ainsi que la puissance discriminante de leurs tests (`tests/global_arc/**`), et corriger immédiatement toute dérive, faux négatif ou angle mort.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et exécuter `make budget` (`PROD <= 297/350L`, `TOOL/TEST <= 212/250L`, `YAML_SPEC <= 38/45L`).
- **`TAG_DRIVEN_TRACEABILITY`** : Utiliser exclusivement des identifiants SSOT réels (ex. `[GLOBAL-ARC-25]`, `[GLOBAL-CFG-2]`, `[GLOBAL-DEF-TOI]`) ou le suffixe générique officiel `-X` (`[GLOBAL-ARC-X]`, `[GLOBAL-CFG-X]`) — ne jamais écrire de suffixe générique hors norme.
- **`[GLOBAL-ARC-28]`** : Dans `tests/global_arc/**`, utiliser exclusivement `self.given_table(...)`, `self.given_parquet(...)` ou `ContractMockBuilder` (interdiction absolue de `CREATE TABLE` ou `COPY` SQL bruts).

## Périmètre d'Inspection & Actions
1. **Revue Systématique du Corpus `docs/v${VERSION}/yaml/specs/global_arc/*.yaml`** :
   - Pour chacune des spécifications (`GLOBAL-ARC-1`, `GLOBAL-ARC-4`, `GLOBAL-ARC-10` à `GLOBAL-ARC-15`, `GLOBAL-ARC-20`, `GLOBAL-ARC-22` à `GLOBAL-ARC-25`, `GLOBAL-ARC-27` à `GLOBAL-ARC-31`, `GLOBAL-ARC-33` à `GLOBAL-ARC-40`, `GLOBAL-ARC-42` à `GLOBAL-ARC-46`, `GLOBAL-ARC-48` à `GLOBAL-ARC-51`, `GLOBAL-CFG-1`, `GLOBAL-CFG-2`, `GLOBAL-DEF-TOI`) :
     - vérifier la fidélité de `title`, `description`, `perimeters`, `implementation` et `test_binding` vis-à-vis du code actuel ;
     - contrôler l'alignement bidirectionnel des `perimeters` pour les règles à périmètre d'étapes (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-11]`, `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-20]`, `[GLOBAL-ARC-22]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-36]`, `[GLOBAL-ARC-37]`, `[GLOBAL-ARC-38]`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-48]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).
2. **Audit de Profondeur des Auditeurs Statiques & Meta-Tests (`tests/global_arc/**` & `tools/mixins/audit_workspace/*.py`)** :
   - Vérifier que chaque règle architecturale critique est verrouillée sans échappatoire :
     - confinement DuckDB `get_duckdb_connection`, `ConnectionTracker` et nettoyage des spills (`[GLOBAL-ARC-1]`, `[GLOBAL-ARC-23]`, `[GLOBAL-ARC-42]`) ;
     - interdiction statique de `EPSG:4326`, obligation du 4e argument `always_xy = true` sur `ST_Transform`, syntaxe `(lambda x: ...)` et absence de `UNNEST` dans les étapes plates (`[GLOBAL-ARC-10]`, `[GLOBAL-ARC-33]`, `[GLOBAL-ARC-45]`) ;
     - configuration stricte `StrictConfig` sans `.get()`, zéro commentaire INI en ligne et exceptions 100 % taguées (`[GLOBAL-ARC-25]`, `[GLOBAL-ARC-27]`) ;
     - pools `spawn` LPT, throttling Parquet `ROW_GROUP_SIZE`, vues virtuelles Zero-RAM, macros bitwise H3 C++, tri Z-Order et garde-fou anti-Cross-Join (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`, `[GLOBAL-ARC-51]`).
3. **Remédiation In-Place** :
   - Corriger immédiatement sur disque toute lacune détectée dans `core/`, `executors/`, `tools/`, `docs/v${VERSION}/yaml/specs/global_arc/` ou `tests/global_arc/`.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Si le code d'exécution DAG ou SQL a été touché, exécuter `make sql-probe` puis `make activate aliases="0-100" toi=uccle_churchill dataset=uccle_churchill && make etl` suivi de `make capsule-inspect`.
3. Rédiger le rapport complet dans `tmp/audit_report_<om_slug>.md`.
