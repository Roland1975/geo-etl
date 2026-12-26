# docs/missions/001_plan_high_synchronisation_missions_generiques_module.md
# Mission 001 [READ_ONLY_PLAN] — Audit Pre-Flight & Synchronisation des OM Génériques 001..007
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : auditer et aligner le catalogue pérenne d'OM génériques `docs/missions/001..007_*.md` vis-à-vis des gabarits `docs/prompts/om_{read,plan,write}.txt`, du contrat `config/agent_harness_contract.yaml` (`[BUILDER-DEVEX-01]` / `[TOOL-DEVEX-07]`) et des évolutions récentes du module.

## Faits & Mesures
- Catalogue générique suivi : `docs/missions/001..007_*.md` (`001`, `002`, `003`, `005`, `006`, `007` en `om_plan` / `READ_ONLY_PLAN` ; `004` en `om_read` / `READ_ONLY`), vérifié par `tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py` et `tests/devex_contract_helpers.py` ; couple amont actif en lecture seule (`:ro`) : `(v1.03.01, b775-lot327.2)`.
- Filtrage monocible piloté par `orchestrator/` (alignement miroir `001` sur les `3` périmètres `geo-etl`, `modules/isfyou-builder`, `../isfyou-site`) : paramètre optionnel `om_targets="003,004"` pour restreindre l'audit et la planification aux OM désignés ; `om_targets="all"` (ou omis) auto-exclut automatiquement la mission appelante `001` pour auditer effectivement `002..007`, tandis que le ciblage explicite `om_targets="001"` (ou l'inclusion explicite de `001` dans une liste) reste maintenu, avec auto-spawn libre de missions atomiques `WRITE_COMMIT` par OM ciblé dans le bloc `isfyou-builder`.
- Contraintes : `0` commande `git`, `0` accès AWS, `0` outil parent `geo-etl`, lecture `/app/tmp/repo_tree.txt`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant la synchronisation du catalogue générique `001..007` (`002..007` par défaut via auto-exclusion automatique de la mission appelante `001` lorsque `om_targets="all"` ou omis, `001` inclus uniquement sur ciblage explicite `om_targets="001"` ou mention dans la liste `om_targets`) en missions atomiques `WRITE_COMMIT` (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par mission atomique, auto-spawn libre par OM ciblé dans le bloc `isfyou-builder`).
- Invariants de cadrage : contrôle de parité du couple amont actif `(v1.03.01, b775-lot327.2)` contre `config/ini/portal_build.ini`, `AGENTS.md` et `meta_prompt.yaml` (`0` couple obsolète), `0` outil parent `geo-etl`, cohérence des `11` cibles Makefile autonomes (dont `make audit-public`), en-tête canonique 4 lignes conforme à `om_plan`/`om_read`, `6` sections exactes dans l'ordre (`Contexte`, `Faits & Mesures`, `Rapports Sources`, `Objectif & Invariants`, `Pistes d'Exploration`, `Validation`), `0` commande `git`, `0` accès AWS, et `0` altération des gabarits immuables `docs/ssot/prompt_initio.txt` et `docs/prompts/*`.

## Pistes d'Exploration
- Fichiers candidats : `docs/missions/001..007_*.md`, `docs/prompts/om_{read,plan,write}.txt`, `config/agent_harness_contract.yaml`, `AGENTS.md`, `meta_prompt.yaml`, `config/ini/portal_build.ini` (`:ro`), `docs/ssot/yaml/specs/BUILDER_DEVEX_01.yaml`, `docs/guides/devex_qa_and_harness.md`, `tests/devex_contract_helpers.py`, `tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py`.
- Commandes lecture seule : `make help`, `make check-q`, lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, vérification `make check-q` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
