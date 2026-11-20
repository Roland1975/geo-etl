# docs/missions/99_enrichir_batch_tail_tableau_etat_parquet.md
# VERSION ID: 01
# Demande Ponctuelle 99 — Ajout de `make batch-status`, Enrichissement de `make batch-tail`, Purge des Logs & Nettoyage de la Zone Custom `prompt_initio.txt`

## Contexte & Objectif
Apporter quatre améliorations d'ergonomie et d'isolation au système de batch (`make batch-status` / `make batch-tail` / `make batch-run` / `agy-inv`) tout en maintenant strictement tous les budgets fractals (`TOOL <= 212/250L`, `TEST <= 212/250L`, `YAML_SPEC <= 38/45L`, `0 NEAR >= 85%`) :
1. Créer la cible **`make batch-status [id=<batch_id_or_path>]`** qui affiche instantanément (sans `tail -f` bloquant) l'état du processus runner (`🟢` / `⚪`) et le tableau d'état ASCII (`format_ascii_table`) lu depuis `batch_state.parquet`.
2. Afficher ce même bilan `batch-status` en tête de **`make batch-tail [id=<batch_id_or_path>]`** juste avant le suivi live de `batch_master.log`.
3. Garantir des fichiers de logs strictement vierges avant chaque phase (`inv` et `run`) dans `run_batch.sh` (y compris lors d'une reprise `resume=1`).
4. Purger automatiquement l'ancien brief situé entre les balises `DÉBUT ZONE CUSTOM : MISSION BRIEF` et `FIN ZONE CUSTOM : MISSION BRIEF` dans `docs/v${VERSION}/prompt_initio.txt` au démarrage de la phase `inv`.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et exécuter `make budget` avant toute modification afin de garantir `Total OVER: 0 | NEAR >= 85%: 0` (`tools/batch_scheduler.py` est à `208/250L`, `tools/agy_run.py` est à `200/250L`, seuil `NEAR` à `212L`).
- **`[TOOL-DEVEX-04]` & `[GLOBAL-ARC-31]`** : Maintenir l'alignement strict entre `makefiles/01_pipeline_devex.mk`, `tools/batch_scheduler.py`, `tools/agy_run.py`, `docs/v${VERSION}/yaml/specs/tool/TOOL_DEVEX_04.yaml` et `tests/tool/night_auditor/test_TOOL_DEVEX_04_batch_scheduler.py` (`1 def test_*`).

## Périmètre d'Inspection & Actions
1. **Ajout de `make batch-status [id=<batch_id_or_path>]` & Intégration dans `make batch-tail` (`makefiles/01_pipeline_devex.mk`)** :
   - Déclarer `.PHONY: batch-status` dans `makefiles/01_pipeline_devex.mk` (et le documenter dans `make help` si présent).
   - Résoudre le répertoire cible du batch : si `id=<batch_id_or_path>` est fourni, résoudre `data/batches/<id>` ou `<id>` ; sinon sélectionner automatiquement le dernier répertoire `data/batches/ISO_*_lot*`. Si aucun batch n'existe, afficher un message explicite sans traceback.
   - Afficher l'état du runner (`🟢 [BATCH STATUS] Active batch runner PID=<pid> (RUNNING)` si `<batch_dir>/batch.pid` ou `data/batches/batch_active.pid` est vivant, sinon `⚪ [BATCH STATUS] Batch <batch_id> (IDLE / FINISHED)`), suivi immédiatement du tableau formaté via `format_ascii_table` (`core.utils.utils_stats`) lu depuis `<batch_dir>/batch_state.parquet` avec les colonnes en majuscules (`SEQ`, `ID`, `SLUG`, `STATUS`, `STARTED_AT`, `ENDED_AT`, `DURATION_S`, `COMMIT`, `EXIT`), en formatant `duration_s` à 2 décimales (`f"{v:.2f}"`).
   - Dans `batch-tail`, invoquer la même logique d'affichage (ou `@$(MAKE) --no-print-directory batch-status id="$(id)"`) juste avant `📡 Tailing ...` et le `tail` de `batch_master.log`.
2. **Purge Explicite des Logs Avant Chaque Phase dans `run_batch.sh` (`tools/batch_scheduler.py`)** :
   - Dans `BatchSchedulerTool.render_run_batch_script()`, garantir que chaque tentative (y compris en mode `resume=1`) démarre sur des fichiers de logs vierges :
     - avant `make agy-inv` : `rm -f "${STEP_DIR}/inv_thinking.log" "${STEP_DIR}/inv_raw.log"` ;
     - avant `make agy-run` : `rm -f "${STEP_DIR}/run_thinking.log" "${STEP_DIR}/run_raw.log" "${STEP_DIR}/final_report.md"`.
3. **Purge Automatique de la Zone Custom de `docs/v${VERSION}/prompt_initio.txt` Avant `agy-inv`** :
   - Inspecter `docs/v${VERSION}/prompt_initio.txt` pour relever le format exact des deux lignes délimiteurs contenant `DÉBUT ZONE CUSTOM : MISSION BRIEF` et `FIN ZONE CUSTOM : MISSION BRIEF`.
   - Au démarrage de la phase `inv` (dans `tools/agy_run.py` ou `tools/run_om_agy.py`, en maintenant strictement `< 212/250L`), purger intégralement tout le texte compris entre ces deux lignes de délimitation tout en **conservant les deux lignes délimiteurs intactes** (remplacer le contenu interne par une ligne vide).
4. **Spécification SSOT & Tests Unitaires (`[TOOL-DEVEX-04]`)** :
   - Mettre à jour `docs/v${VERSION}/yaml/specs/tool/TOOL_DEVEX_04.yaml` (`<= 38/45L`) pour documenter `make batch-status`, le tableau d'état dans `make batch-tail`, la purge des logs par phase dans `run_batch.sh` et la purge de la zone custom de `prompt_initio.txt` avant `inv`.
   - Étendre *in-place* `tests/tool/night_auditor/test_TOOL_DEVEX_04_batch_scheduler.py` (`<= 212/250L`, `1 def test_*`) pour vérifier :
     - la cible `batch-status` et l'appel à `format_ascii_table` sur `batch_state.parquet` dans `makefiles/01_pipeline_devex.mk` ;
     - la présence des `rm -f` de logs avant `agy-inv` et `agy-run` dans le `run_batch.sh` généré ;
     - l'effacement effectif de l'ancien contenu entre `DÉBUT ZONE CUSTOM : MISSION BRIEF` et `FIN ZONE CUSTOM : MISSION BRIEF` tout en préservant les deux balises délimiteurs.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Tester en conditions réelles `make batch-status` et `timeout 2 make batch-tail || true` sur le dernier lot présent dans `data/batches/` pour vérifier le rendu visuel du tableau ASCII.
3. Rédiger le rapport complet dans `tmp/audit_report_<om_slug>.md`.
