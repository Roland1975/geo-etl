# docs/missions/013_audit_ergonomie_agents_outils_et_empreinte_tokens.md
# Mission 13 [READ_ONLY] — Ergonomie des Outils Agents (INV / RUN), Empreinte Tokens & Alignement SSOT
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-08]`)
<!-- >>> [TARGET_RUNS_START] -->
- Mode audit récurrent FinOps & DevEx agents en lecture seule sur les `8` à `10` derniers lots `DONE` de `data/batches/` (`batch_queue.parquet`, `batch_state.parquet`, `*_raw.log`, `*_thinking.log`, `final_report.md`), `tools/`, `makefiles/`, `docs/prompts/`, `docs/v1.62/prompt_initio.txt`, `meta_prompt.yaml`, `docs/v1.62/yaml/specs/tool/` et `docs/guides/` (`0` mutation de code, de données ni de specs SSOT ; rejeu ETL sauté légitimement).
<!-- <<< [TARGET_RUNS_END] -->

## Positionnement & Invariants Post-`v1.62` (`OM 095` / `OM 096` / `OM 119` / `OM 120` / `OM 121`)
- **Distinction claire avec `007_` et `010_`** :
  - `007_audit_agy_forensics_et_guardrails.md` contrôle le respect des protocoles et l'isolation capsule ;
  - `010_fix_regles_tool.md` audite la conformité normative des règles `[TOOL-DEVEX-*]` ;
  - **Cette mission (`013_`) mesure empiriquement l'efficacité opérationnelle des agents (`agy` / Gemini), la consommation de tokens / KV-cache / quota 5h et le ROI net des outils d'investigation.**
- **Invariants de référence** :
  - `make batch-plan` est le point d'entrée unique (`agy-inv` / `agy-run` standalone supprimés) ; chaque séquence (`data/batches/<BATCH_ID>/<seq>__<id>_<slug>/`, identifiant OM sur 3 chiffres) est un îlot auto-suffisant, et `/app/tmp/` est limité à `tmp/repo_tree.txt`, `tmp/last_error_report.txt` et `tmp/batch_reports_last_<N>.txt`.
  - Budget bootstrap sous contrôle : `docs/v1.62/prompt_initio.txt` vierge `<= 35 L` (`< 3 500 B`) et `tmp/repo_tree.txt` (`1 121` lignes / `794` fichiers) lu par tranches parallèles de `200` lignes jusqu'à EOF, chaque tranche `< 46 080 B` préfixe `f"{lineno}: "` inclus.

## Axes d'Audit Empirique (5 Volets)
1. **Autopsie Quantitative `INV` vs `RUN` (`data/batches/` & Journaux PTY)** :
   - Extraire sur les `8` à `10` derniers lots `DONE` : durée mur `INV` vs `RUN`, temps de réflexion (`Thought for`), consommation réelle du quota `Five Hour Limit Remaining` via `/usage` (en ignorant la fenêtre glissante `Weekly Limit`), et volume des journaux `*_raw.log` / `*_thinking.log`.
   - Décomposer les appels d'outils (`● Explored`, `● Ran`, `● Edited`) et identifier les **5 schémas de gaspillage les plus coûteux** (cascades `grep`/`python3 -c`, relectures redondantes entre `INV` et `RUN`, relances multiples de `make check-q` complet au lieu de `make check-fast`).
2. **Audit du Budget Fixe de Bootstrap & Pagination `repo_tree.txt`** :
   - Mesurer la taille réelle en octets/tokens de `docs/v1.62/prompt_initio.txt`, `meta_prompt.yaml`, `docs/prompts/{inv,run}.txt` et `tmp/repo_tree.txt`.
   - Vérifier l'absence de troncature `read_file` (`> 46 080 B` avec préfixe de numéro de ligne) sur toutes les tranches de `200` lignes jusqu'à EOF (actuellement `1 121` lignes / `794` fichiers) et l'absence de matrice historique morte dans `prompt_initio.txt`.
3. **Évaluation ROI & Critère *Stop-Loss* de l'Outillage Agent** :
   - Mesurer l'adoption, la latence (`< 5 s` synchrone sous le seuil `10 s` de bascule tâche de fond `agy`) et la densité de sortie des commandes :
     - `make check-fast [files="..."] [k="..."]` vs `make check-q` (`<= 1,3` exécution complète par mission) ;
     - `make impact target=<path|symbol|TAG>` (`<= 4 096 B`) vs `grep` / AST inline ;
     - `make schema-probe [run=...] [dag=...] stage=<id>` (`<= 4 096 B`, metadata/LIMIT 0 uniquement) vs `python3 -c` DuckDB ;
     - `make capsule-inspect` global compact (`~7,8 Ko`, `R2_SubSteps` masqué par défaut hors `stage=` ou `full=1`).
   - Appliquer le critère **Stop-Loss** : recommander la compaction (`CONDENSER`) ou le retrait (`SUPPRIMER`) de tout outil verbeux (`> 4 Ko` sans gain mesuré de tours) ou mort.
4. **Alignement SSOT & Documentation des Outils Agents** :
   - Vérifier la synchronisation bidirectionnelle entre `makefiles/*.mk` (`make help`), `tools/*.py`, `docs/v1.62/yaml/specs/tool/TOOL_DEVEX_*.yaml` (`<= 45 L`), `meta_prompt.yaml`, `docs/prompts/{inv,run}.txt` et `docs/guides/01_bare_metal_and_dood.md` (zéro référence morte à `agy-inv`, `agy-run`, `4x225`, `rg`, ni aux wrappers Makefile dépréciés, cibles à underscore et anciennes syntaxes CLI/INI purgées en `OM 120`/`OM 121`).
5. **Feuille de Route d'Optimisation Priorisée par ROI Net** :
   - Formuler dans `final_report.md` `1` à `2` propositions d'OM atomiques (`050`–`999`) avec périmètre fichiers exact, budgets fractals prévisionnels (`0 OVER / 0 NEAR`) et gains chiffrés (`%` tokens d'entrée, tours `INV`, secondes `RUN`).

## Livrable Attendu (`final_report.md` dans la Capsule Batch)
1. Tableau maître des métriques empiriques `INV` vs `RUN` (`DURATION_S`, `Δ5h`, volumes logs, appels `check-q` / `check-fast` / `impact` / `schema-probe`).
2. Audit du budget fixe de bootstrap (`prompt_initio.txt` + tranches `repo_tree.txt`).
3. Matrice ROI & *Stop-Loss* par outil (`CONSERVER` / `CONDENSER` / `COMPLÉTER` / `SUPPRIMER`) et écarts SSOT.
4. Plan d'action priorisé prêt à empiler.

## Contraintes Non-Négociables
- **Audit pur en lecture seule** : ne modifier aucun fichier suivi dans Git ni aucune donnée sous `data/`.
- **Respect strict des conventions `v1.62`** (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-08]`, `[GLOBAL-ARC-31]`).
