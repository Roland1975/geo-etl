# docs/missions/004_audit_ssot_angles_morts_et_regles.md
# Mission 04 [READ_ONLY] — Audit Critique du Corpus Normatif SSOT, Angles Morts Scale-Up & Gouvernance
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection en **lecture seule** (`make capsule-inspect run=<ref_run>`, `make schema-probe`, `make impact`) en phases `inv` et `run` (`0` mutation de fichier suivi dans Git, rejeu `make etl` sauté légitimement).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Challenger de manière critique le corpus normatif lui-même (`docs/v${VERSION}/yaml/**`, `config/contracts/**`, `docs/guides/*.md`, `meta_prompt.yaml`, `docs/prompts/{inv,run}.txt`) pour combler les angles morts architecturaux, supprimer les directives obsolètes et verrouiller par des garde-fous mécaniques les risques liés au passage à l'échelle nationale (`belgium`) et aux périmètres multi-pays (`arlon_luxembourg`, `perimeters_toi_cfg.csv`).

## Invariants & Critères de Succès
- **Zéro angle mort non gardé** : Tout invariant critique identifié (stabilité des tris Z-Order `[GLOBAL-ARC-50]`, prévention des explosions combinatoires `[GLOBAL-ARC-51]`, résilience aux territoires ruraux/frontaliers `0` ligne `[GLOBAL-ARC-14]`/`[GLOBAL-ARC-38]`, contrats de télémétrie `[GLOBAL-ARC-46]`) doit être adossé à un garde-fou statique ou un test discriminant.
- **Gouvernance mécanique de la souveraineté CSV (`SSOT_YAML_AND_CSV_COMPLIANCE`)** : Formaliser dans les spécifications SSOT et renforcer dans les auditeurs statiques (`tools/mixins/audit_workspace/`) l'alignement sur `26/26 CSV` (`enabled` obligatoire), les `4` sentinelles canoniques (`NONE`, `*`, `INHERIT`, `ALL_DAY`), la convention `<stem>_csv`, le SSOT BBOX unique `perimeters_toi_cfg.csv`, la vérification `make check-footprint` (`I1..I9`), ainsi que l'interdiction des colonnes CSV orphelines, des valeurs par défaut silencieuses à la lecture des `config/csv/*_cfg.csv` et du codage en dur de règles métier dans le code Python/SQL.
- **Cohérence documentaire absolue** : Aucune instruction de `meta_prompt.yaml`, `docs/prompts/*.txt` ou `docs/guides/*.md` ne doit contredire l'architecture actuelle, référencer un chemin disparu ou citer un plafond fractal périmé.

## Pistes d'Exploration (phase `inv`)
- Confrontation croisée entre `meta_prompt.yaml` (`spec_routing_index`, `known_pitfalls`), les auditeurs AST/workspace (`tools/mixins/audit_workspace/*.py`), les `28` étapes multi-DAG (`20` ISO, `5` INFRA, `3` OVERTURE), les `26` CSV (`v1.62`) et les guides `docs/guides/*.md` pour repérer les règles implicites non encore formalisées ou les règles formelles dépourvues de vérification automatique.
- Évaluer la couverture des garde-fous statiques sur les référentiels `config/csv/*_cfg.csv` (vérification de couverture des colonnes lues, détection AST des `.get(..., default)` sur les dictionnaires issus des CSV et détection des littéraux métier non externalisés).

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]` & `SSOT_YAML_AND_CSV_COMPLIANCE`** : Maintenir impérativement chaque fiche `docs/v${VERSION}/yaml/specs/**/*.yaml` sous `<= 38/45L` (`Total OVER: 0 | NEAR >= 85%: 0`) et synchroniser simultanément `test_binding` et `meta_prompt.yaml`.
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`), puis rapport complet dans `${STEP_DIR}/final_report.md`.
- **`MODE: READ_ONLY` (Audit pur en lecture seule)** : Ne modifier, créer ou supprimer aucun fichier suivi dans Git ni aucune donnée sous `data/` (`0` commit attendu) ; sauter le rejeu `make etl` et formuler les corrections proposées sous forme de spécifications d'OM atomiques (`050`–`999`, `[TOOL-DEVEX-04]`) dans `${STEP_DIR}/final_report.md` (en-tête 1 ligne `<!-- ${STEP_DIR}/final_report.md -->`).
