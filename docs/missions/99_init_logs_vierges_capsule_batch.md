# docs/missions/99_init_logs_vierges_capsule_batch.md
# VERSION ID: 01
# Demande Ponctuelle 99 — Intégrité & Isolation des Journaux d'Exécution dans les Capsules Batch (`[TOOL-DEVEX-04]`)

## 1. Problème Observé & Symptômes
Dans le cycle de vie actuel des lots séquentiels (`make batch-plan` / `make batch-run`), la gestion des 4 journaux d'exécution d'une étape (`inv_raw.log`, `inv_thinking.log`, `run_raw.log`, `run_thinking.log`) souffre d'un défaut d'isolation et de lisibilité :
- Au moment de la planification (`make batch-plan`), la capsule d'étape `<batch_dir>/<seq>__<id>_<slug>/` n'est pas systématiquement initialisée avec ses 4 journaux vierges, ou bien des artefacts issus d'exécutions antérieures / globales (`tmp/agy_logs/` ou tentatives précédentes) polluent ou parasitent la capsule.
- La frontière de responsabilité entre l'initialisation de la capsule par le planificateur, la remise à zéro lors d'une reprise (`resume=1`) et l'alimentation directe des flux bruts et filtrés par `agy` (`make agy-inv` / `make agy-run`) manque d'étanchéité.

## 2. Invariants & Résultat Attendu
1. **Provisionnement vierge dès la planification** : Dès qu'une capsule d'étape est créée par `make batch-plan`, les 4 fichiers (`inv_raw.log`, `inv_thinking.log`, `run_raw.log`, `run_thinking.log`) doivent exister dans `<step_dir>/` et être strictement vierges (`0` octet), sans aucune copie depuis d'anciens journaux existants.
2. **Alimentation directe exclusive par `agy`** : Durant l'exécution (`make batch-run`, y compris en cas de relance avec `resume=1`), `agy` doit alimenter directement ces 4 fichiers de la capsule au fil de l'eau, sans transit ni recopie depuis des journaux historiques résiduels.
3. **Cohérence SSOT & Non-régression** : Les spécifications (`TOOL_DEVEX_04.yaml`) et la suite de tests (`test_TOOL_DEVEX_04_batch_scheduler.py`) doivent garantir durablement ces invariants.

## 3. Périmètre d'Exploration & Garde-Fous Méthodologiques
- **Investigation autonome (`agy-inv`)** : Explorer l'ensemble de la chaîne d'orchestration (`tools/batch_scheduler.py`, `tools/agy_run.py`, `tools/mixins/night_auditor/*`, `makefiles/01_pipeline_devex.mk`) pour identifier tous les points où ces journaux sont créés, référencés, copiés, tronqués ou redirigés, et révéler d'éventuels défis techniques (gestion de `resume=1`, mode unitaire `make agy-inv` hors batch vs mode batch, permissions/buffers PTY).
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` et exécuter `make budget` avant toute modification afin de préserver `Total OVER: 0 | NEAR >= 85%: 0` (attention à la marge réduite de `tools/batch_scheduler.py` et `tools/agy_run.py` sous le plafond `212/250L`).
- **`[GLOBAL-ARC-31]` & Tollgate** : Maintenir `1 def test_*` dans les fichiers de test impactés et valider via `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`), complété par une vérification empirique sur une capsule générée par `make batch-plan`.
