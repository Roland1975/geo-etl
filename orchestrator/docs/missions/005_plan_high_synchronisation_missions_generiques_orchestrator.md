# docs/missions/005_plan_high_synchronisation_missions_generiques_orchestrator.md
# Mission 005 [READ_ONLY_PLAN] — Audit Pre-Flight & Synchronisation des OM Génériques 001..006
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `docker_container: null`, `0` mutation disque hors `final_report.md`).
- **Enjeu d'architecture** : auditer en pre-flight et synchroniser périodiquement le catalogue pérenne `docs/missions/001..006_*.md` (miroir de `018` dans `geo-etl` et `005` dans `modules/isfyou-builder`) vis-à-vis des gabarits `docs/prompts/om_{read,plan,write}.txt`, de `config/agent_harness_contract.yaml`, d'`AGENTS.md`, de `meta_prompt.yaml` et du `Makefile` (`[ORCH-BATCH-01]` / `[ORCH-ARC-01]`).

## Faits & Mesures
- Catalogue générique suivi : `docs/missions/001..006_*.md` (`001..005` en `om_plan` / `READ_ONLY_PLAN` ; `006` en `om_read` / `READ_ONLY`), surface CLI `Makefile` (`20` cibles), contrat `config/agent_harness_contract.yaml` et linter `tools/mixins/om_manager/*.py`.
- Sécurité & visibilité synoptique `:ro` : lecture seule autorisée sur les 3 `repo_tree.txt` et `git -C /app status -sb` / `log` (`0` commande Git mutante, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3).

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant la synchronisation du catalogue générique `001..006` en sous-lots `WRITE_COMMIT` atomiques (`target: orchestrator`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q`, 1 axe technique par sous-lot, ou `status: NO_OP_CLEAN`).
- Invariants de cadrage : en-tête canonique 4 lignes conforme à `om_plan`/`om_read`, `6` sections exactes dans l'ordre (`Contexte`, `Faits & Mesures`, `Rapports Sources`, `Objectif & Invariants`, `Pistes d'Exploration`, `Validation`), `make om-lint target=orchestrator id={id}` à `0` issue sur `001..006`, notation `{var}` sans chevron (`{id}`, `{slug}`, `{target}`, `{lot}`, `{batch_id}`), `0` commande ETL bannie, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3, et `0` altération des gabarits immuables `docs/ssot/prompt_initio.txt` et `docs/prompts/*`.

## Pistes d'Exploration
- Fichiers candidats : `docs/missions/001..006_*.md`, `docs/prompts/om_{read,plan,write}.txt`, `config/agent_harness_contract.yaml`, `AGENTS.md`, `meta_prompt.yaml`, `Makefile`, `docs/ssot/yaml/specs/ORCH_BATCH_01.yaml`, `tools/mixins/om_manager/*.py`.
- Commandes lecture seule : `make help`, `make om-lint target=orchestrator id={id}`, `make budget`, `make check-q`, `git -C /app status -sb`.

## Validation
- `make help`, contrôle `make om-lint target=orchestrator id={id}` (`001..006`), `make check-q`, `git -C /app status -sb` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
