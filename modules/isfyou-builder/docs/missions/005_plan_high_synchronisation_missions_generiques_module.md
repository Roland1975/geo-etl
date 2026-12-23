# docs/missions/005_plan_high_synchronisation_missions_generiques_module.md
# Mission 005 [READ_ONLY_PLAN] — Audit Pre-Flight & Synchronisation des OM Génériques 001..005
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : auditer et aligner le catalogue pérenne d'OM génériques `docs/missions/001..005_*.md` vis-à-vis des gabarits `docs/prompts/om_{read,plan,write}.txt`, du contrat `config/agent_harness_contract.yaml` (`[BUILDER-DEVEX-01]` / `[TOOL-DEVEX-07]`) et des évolutions récentes du module.

## Faits & Mesures
- Catalogue générique suivi : `docs/missions/001..005_*.md` (`001`, `002`, `003`, `005` en `om_plan` / `READ_ONLY_PLAN` ; `004` en `om_read` / `READ_ONLY`), vérifié par `tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py`.
- Contraintes : `0` commande `git`, `0` accès AWS, `0` outil `geo-etl`, lecture `/app/tmp/repo_tree.txt`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant la synchronisation du catalogue générique `001..005` en sous-lots `WRITE_COMMIT` atomiques (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par sous-lot).
- Invariants de cadrage : en-tête canonique 4 lignes conforme à `om_plan`/`om_read`, `6` sections exactes dans l'ordre (`Contexte`, `Faits & Mesures`, `Rapports Sources`, `Objectif & Invariants`, `Pistes d'Exploration`, `Validation`), `0` commande `git`, `0` accès AWS, `0` altération des gabarits immuables `docs/ssot/prompt_initio.txt` et `docs/prompts/*`.

## Pistes d'Exploration
- Fichiers candidats : `docs/missions/001..005_*.md`, `docs/prompts/om_{read,plan,write}.txt`, `config/agent_harness_contract.yaml`, `tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py`.
- Commandes lecture seule : `make help`, `make check-q`, lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, vérification `make check-q` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
