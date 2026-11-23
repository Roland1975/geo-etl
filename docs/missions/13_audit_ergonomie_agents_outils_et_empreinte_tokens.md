# docs/missions/13_audit_ergonomie_agents_outils_et_empreinte_tokens.md
# Audit Générique 13 — Ergonomie des Outils Agents (agy / Gemini), Empreinte Tokens & Alignement SSOT

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Mode audit récurrent FinOps & DevEx agents (lecture seule sur `data/batches/`, `tools/`, `makefiles/`, `docs/prompts/`, `docs/v1.60/prompt_initio.txt`, `docs/v1.60/yaml/specs/tool/` et `docs/guides/` ; aucune modification du code de production ni des données).
<!-- <<< [TARGET_RUNS_END] -->

## Contexte & Distinction avec les Missions Existantes
- **Positionnement dédié** :
  - `07_audit_agy_forensics_et_guardrails.md` vérifie la *conformité aux protocoles et garde-fous* d'`agy` (isolation du prompt dans la capsule batch, absence de mutation dans Git).
  - `10_audit_regles_tool_et_corrections.md` contrôle la *conformité normative* des règles `[TOOL-DEVEX-*]`.
  - **Cette mission (`13_`) cible exclusivement l'efficacité opérationnelle des agents (`agy` / Gemini), la réduction de l'empreinte tokens / KV-cache et l'alignement SSOT des outils mis à leur disposition.**
- **Invariants architecturaux** :
  - `make batch-plan` est le point d'entrée unique (`make agy-inv` et `make agy-run` standalone étant supprimés).
  - Chaque capsule de séquence (`data/batches/<BATCH_ID>/<seq>__<slug>/`) fonctionne comme un **îlot auto-suffisant** regroupant `draft.md`, `prompt_initio.txt`, `repo_tree.txt`, `meta_prompt.yaml`, `inv.txt`, `run.txt`, les journaux `inv_*.log` / `run_*.log` et le rapport final.
  - `/app/tmp/` est strictement limité à `tmp/repo_tree.txt` généré par `make tree`.

## Axes d'Audit Empirique (5 Volets)
1. **Télémétrie Empirique des Lots Récents (`data/batches/batch_queue.parquet` & Capsules)** :
   - Extraire sur les 5 à 10 derniers lots terminés (`STATUS = DONE`) : durée `INV` vs `RUN`, taille des journaux `inv_raw.log`, `inv_thinking.log`, `run_raw.log`, `run_thinking.log`, nombre de tours et fréquence des commandes exploratoires répétitives (`rg`/`grep` multi-passes, scripts DuckDB ad hoc, relectures multiples des mêmes fichiers).
   - Identifier les goulots d'étranglement responsables des pics de tokens ou de temps mur en phase `INV` et `RUN`.
2. **Audit d'Usage, Densité & ROI des Outils d'Investigation (`FinOps / Stop-Loss`)** :
   - Évaluer l'adoption réelle et la densité de sortie (ratio signal/bruit en octets) des outils mis à disposition des agents (`make tree`, `make budget`, `make check-q`, `make sql-probe`, `make capsule-inspect`, et futurs outils `make impact`, `make schema-probe`, `make probe-query`, `make check-fast`, `context_bundle.md`).
   - Appliquer le critère **Stop-Loss anti-contre-productivité** : signaler tout artefact de contexte pré-assemblé ou sortie CLI trop verbeuse (`> 8 Ko` sans réduction mesurée des tours) ou tout outil mort/sous-utilisé à simplifier ou retirer.
3. **Isolation Îlot Capsule & Hygiène `/app/tmp/`** :
   - Vérifier qu'aucune exécution batch n'écrit de logs, brouillons ou rapports doublons dans `/app/tmp/` ou dans l'arbre Git suivi (`docs/v1.60/prompt_initio.txt` vierge de tout *Mission Brief*).
   - Contrôler que `tmp/repo_tree.txt` reste compact, fidèle et bien copié dans chaque capsule de séquence.
4. **Alignement SSOT & Documentation des Outils Agents** :
   - Vérifier que chaque outil CLI / cible `Makefile` destiné aux agents est fidèlement déclaré dans `docs/v1.60/yaml/specs/tool/TOOL_DEVEX_*.yaml` (`<= 45L`), documenté dans `docs/guides/23_workflow_batch_scheduler_agy.md` et référencé de manière cohérente dans `docs/v1.60/prompt_initio.txt`, `docs/prompts/inv.txt` et `docs/prompts/run.txt` (zéro référence morte à `agy-inv` / `agy-run` ou `tmp/agy_logs/`).
5. **Recommandations Priorisées par Gain Net (Tokens & Temps Mur)** :
   - Proposer 3 à 5 actions concrètes, chiffrées en gain attendu (réduction de tours `INV`, économie de tokens en entrée, accélération boucle courte `RUN`) et directement formulables en ordres de mission atomiques.

## Livrable Attendu
Produire le rapport d'audit structuré (dans la capsule de lot et/ou `tmp/audit_report_audit_ergonomie_agents_outils_et_empreinte_tokens.md`) comprenant :
1. Tableau de métriques empiriques des lots récents (`DURATION_S`, tailles `inv_raw`/`run_raw`, appels exploratoires).
2. Matrice d'efficacité & ROI par outil agent (adoption, taille moyenne de sortie, verdicts `CONSERVER` / `CONDENSER` / `SUPPRIMER`).
3. Checklist de conformité Îlot Capsule, `/app/tmp/` et alignement SSOT (`YAML_SPEC` / `Makefile` / `guides` / `prompts`).
4. Plan d'action priorisé par ROI net.

## Contraintes Non-Négociables
- **Audit pur en lecture seule** : ne modifier aucun fichier suivi dans Git (`tools/`, `core/`, `config/`, `Makefile`, `docs/`).
- **Respect strict des conventions `v1.60`** (`[TOOL-DEVEX-04]`, `[GLOBAL-ARC-31]`).
