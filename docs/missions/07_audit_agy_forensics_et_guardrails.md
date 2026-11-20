# docs/missions/07_audit_agy_forensics_et_guardrails.md
# VERSION ID: 01
# Demande Récurrente 07 — Forensique AGY, Économie de Thinking Tokens & Renforcement des Guardrails DevEx

## Contexte & Objectif
Analyser méthodiquement les traces d'exécution récentes d'Antigravity CLI (`data/batches/*/*/{inv,run}_{thinking,raw}.log` et `tmp/agy_logs/*.{thinking,raw}.log`) ainsi que les rapports `tmp/audit_report_*.md` afin de quantifier les frictions réelles (recherches exploratoires redondantes, boucles d'`AUTO-CONTINUATION`, échecs intermédiaires de `make check-q`, dépassements de budget fractal) et de durcir les outils d'assistance (`tools/agy_run.py`, `tools/batch_scheduler.py`, `tools/mixins/export_codebase/mixin_tree_walker.py`, `tools/mixins/audit_workspace/*.py`, `meta_prompt.yaml`, `docs/prompts/{inv,run}.txt`) pour réduire la durée des sessions et préserver le quota de Thinking Tokens.

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et vérifier `make budget` avant toute modification dans `tools/` (`TOOL <= 212/250L` hors zone `NEAR`).
- **`SINGLE_MODEL_SESSION_LOCK`** : Maintenir le verrou mono-modèle (`gemini-4-argon-high`, `effort=high`) et l'architecture d'édition directe sur disque sans lots `.zip` intermédiaires.

## Périmètre d'Inspection & Actions
1. **Autopsie Quantitative des Traces `inv_thinking.log` & `run_thinking.log`** :
   - Inspecter les journaux des derniers lots sous `data/batches/` et `tmp/agy_logs/` pour mesurer :
     - la durée murale par phase (`inv` vs `run`) et la consommation de quota (`/usage` début vs fin) ;
     - le nombre et la cause exacte des déclenchements de `[AUTO-CONTINUATION #k/3]` dans `tools/agy_run.py` ;
     - les appels d'outils évitables (`grep` / `read_file` multiples sur des fichiers dont la signature ou les métadonnées auraient pu figurer dans `tmp/repo_tree.txt` ou `meta_prompt.yaml`) ;
     - les erreurs récurrentes lors du Tollgate `make check-q` (`1. WORKSPACE`, `2. FRACTAL`, `3. MYPY`, `4. PYTEST`).
2. **Enrichissement Préventif de `tmp/repo_tree.txt`, `meta_prompt.yaml` & `docs/prompts/{inv,run}.txt`** :
   - Si un angle mort de navigation a provoqué des lectures exploratoires dans les runs récents, enrichir `ExportTreeWalkerMixin.summarize_repo_file_ast()` (`tools/mixins/export_codebase/mixin_tree_walker.py`) ou les sections `spec_routing_index` / `known_pitfalls` de `meta_prompt.yaml`.
3. **Durcissement du Runner PTY (`tools/agy_run.py`, `mixin_night_pty_filter.py`) & des Auditeurs Rapides** :
   - Vérifier la détection des tâches de fond (`/proc` et TUI redraws dans `NightPtyFilterMixin`), la vérification des livrables `_is_mission_deliverable_ready()` et la clarté des messages d'erreur de `tools/audit_workspace.py`, `tools/audit_fractal.py`, `tools/inspect_capsule.py` et `tools/sql_probe.py`.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Rédiger le rapport complet (incluant le tableau forensique des lots analysés, le Top des frictions mesurées et les améliorations appliquées) dans `tmp/audit_report_<om_slug>.md`.
