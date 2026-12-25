# docs/missions/002_plan_high_durcissement_scheduler_et_self_heal.md
# Mission 002 [READ_ONLY_PLAN] — Durcissement Scheduler Multi-Cibles, Self-Healing & Backlog 5A/5B
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `docker_container: null`, `0` mutation disque hors `final_report.md`).
- **Enjeu d'architecture** : auditer et durcir le moteur d'orchestration `[ORCH-BATCH-01]` / `[TOOL-DEVEX-16]` (`tools/batch_scheduler.py`, `tools/om_manager.py`, `tools/batch_spawn_plan.py` et leurs mixins) sur la résilience T1/T2/Auto-Resume, le confinement multi-cibles 5A/5B, `om-lint` multi-blocs et le diagnostic JIT.

## Faits & Mesures
- Contrats & budgets actifs : `config/ini/orchestrator.ini` (`max_self_heal_attempts = 2`, `self_heal_timeout_sec = 900.0`, `max_auto_resume = 1`), `config/agent_harness_contract.yaml` (`geo-etl`, `isfyou-builder`, `orchestrator`), `tools/mixins/batch_scheduler/*.py`, `tools/mixins/om_manager/*.py` et `tests/test_ORCH_BATCH_01_*.py`.
- Sécurité & visibilité synoptique `:ro` : lecture seule autorisée sur les 3 `repo_tree.txt` et `git -C /app status -sb` / `log` (`0` commande Git mutante, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3).

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant le durcissement du scheduler, d'`om_manager` et du self-healing en sous-lots `WRITE_COMMIT` atomiques (`target: orchestrator`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: python3 tools/sync_headers.py --no-tree && make tree && make budget && make check-q`, 1 axe technique par sous-lot, ou `status: NO_OP_CLEAN`).
- Invariants de cadrage : récupération bornée T1/T2/Auto-Resume (`SAME_ERROR_STOP`, `self_heal_events.jsonl`, retry `EPERM` 1x, anti-récursion, confinement `READ_ONLY`/`READ_ONLY_PLAN`, `0` heal/resume sur workspace sale), garde 5A `HEAD_BEFORE` et `check-scope`, nomenclature 5B Option 1 (`b{rank:04d}-lotY.Z`, unicité monotone `bNNNN` via `tools/build_id_utils.py` / `allocate_next_build_seq`, colonne `TARGET`, fenêtre `RUNNING`-anchored `batch-status` avec stop-loss `<= 4 096 B`), résolution `TYPE` JIT multi-cibles anti-contamination (`resolve_om_type()`), sélecteur `om_targets="002,004|all"` (résolution JIT `all` sur `001..049` et rejet Fail-Fast si mélangé/vide/dupliqué), statut `NO_OP_CLEAN`, durcissement `om-lint` multi-blocs (`OmBlockPolicyMixin`, double notation `{var}`), fallback JIT par préfixe unique `0XX` et diagnostic atomique `dequeue_error.md` (`mixin_batch_dequeue_diag.py`).

## Pistes d'Exploration
- Fichiers candidats : `tools/batch_scheduler.py`, `tools/om_manager.py`, `tools/batch_spawn_plan.py`, `tools/build_id_utils.py`, `tools/mixins/batch_scheduler/*.py`, `tools/mixins/om_manager/*.py`, `config/agent_harness_contract.yaml`, `tests/test_ORCH_BATCH_01_*.py`.
- Commandes lecture seule : `make help`, `make budget`, `make check-q`, `git -C /app status -sb`, lecture `tmp/repo_tree.txt`.

## Validation
- `make help`, `make budget`, `make check-q`, `git -C /app status -sb` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
