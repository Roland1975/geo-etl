# docs/missions/99_ajouter_parametre_model_batch_scheduler.md
# VERSION ID: 01
# Demande Ponctuelle 99 — Support du Paramètre Optionnel `model=` dans `make batch-plan` et `make batch-run`

## Contexte & Objectif
Permettre de sélectionner le modèle LLM (`gemini-4-argon-high`, `claude-sonnet-5-5-high`, `claude-opus-5-5-medium`, etc.) au moment de la planification (`make batch-plan ids="..." [model=...]`) et/ou au lancement (`make batch-run id=... [model=...]`), tout en maintenant strictement les plafonds fractals (`TOOL <= 212/250L`, `TEST <= 212/250L`, `YAML_SPEC <= 38/45L`, `0 NEAR >= 85%`).

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et exécuter `make budget` avant toute édition afin de vérifier la marge exacte de `tools/batch_scheduler.py` (`<= 212/250L`, seuil `NEAR` à `212L`). Si `tools/batch_scheduler.py` approche `212L`, factoriser proprement les helpers communs (ex. résolution de chemin/PID ou constantes) sans créer de nouveau fichier hors SSOT.
- **`[TOOL-DEVEX-04]` & `[GLOBAL-ARC-31]`** : Maintenir l'alignement strict entre `makefiles/01_pipeline_devex.mk`, `tools/batch_scheduler.py`, `docs/v${VERSION}/yaml/specs/tool/TOOL_DEVEX_04.yaml` et `tests/tool/night_auditor/test_TOOL_DEVEX_04_batch_scheduler.py` (`1 def test_*`).

## Périmètre d'Inspection & Actions
1. **CLI & Génération `run_batch.sh` (`tools/batch_scheduler.py`)** :
   - Ajouter l'argument optionnel `--model` (défaut `DEFAULT_AGY_MODEL = "gemini-4-argon-high"`) au sous-parseur `plan` (et optionnellement `run`) dans `tools/batch_scheduler.py`.
   - Dans `BatchSchedulerTool.render_run_batch_script()` :
     - définir `BATCH_MODEL="${BATCH_MODEL:-<model_planifie>}"` en tête de `run_batch.sh` (permettant une surcharge à chaud via variable d'environnement `BATCH_MODEL=...` lors de `make batch-run id=... model=...`) ;
     - propager `model="${BATCH_MODEL}"` aux deux appels synchrones `env -u MAKEFLAGS -u MFLAGS make agy-inv ... model="${BATCH_MODEL}" bg=0` et `env -u MAKEFLAGS -u MFLAGS make agy-run ... model="${BATCH_MODEL}" bg=0`.
2. **Cibles Makefile (`makefiles/01_pipeline_devex.mk`)** :
   - Dans `batch-plan`, transmettre `$(if $(model),--model "$(model)",)` à `python3 tools/batch_scheduler.py plan`.
   - Dans `batch-run`, exporter `$(if $(model),BATCH_MODEL="$(model)",)` dans l'environnement du runner afin de permettre l'override au lancement même si le batch a été planifié avec le modèle par défaut.
3. **Spécification SSOT & Test Unitaire (`[TOOL-DEVEX-04]`)** :
   - Mettre à jour `docs/v${VERSION}/yaml/specs/tool/TOOL_DEVEX_04.yaml` (`<= 38/45L`) pour documenter `model=<model_id>` sur `make batch-plan` et `make batch-run` (défaut `gemini-4-argon-high`).
   - Étendre *in-place* `tests/tool/night_auditor/test_TOOL_DEVEX_04_batch_scheduler.py` (`<= 212/250L`, `1 def test_*`) pour vérifier que `--model claude-sonnet-5-5-high` injecte `BATCH_MODEL="${BATCH_MODEL:-claude-sonnet-5-5-high}"` et `model="${BATCH_MODEL}"` dans `run_batch.sh`, et que `makefiles/01_pipeline_devex.mk` câble `$(model)` sur `batch-plan` et `batch-run`.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Rédiger le rapport complet dans `tmp/audit_report_<om_slug>.md`.
