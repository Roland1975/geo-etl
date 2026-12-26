# docs/missions/006_read_medium_audit_sante_file_kv_et_quotas.md
# Mission 006 [READ_ONLY] — Audit Diagnostique Santé File Batch, Télémétrie KV-Cache & Quotas AGY
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_read -->

## Contexte
- **Périmètre** : audit diagnostique lecture seule pur dans `target: orchestrator` (`orchestrator/`, `requires_etl_replay: false`, `docker_container: null`, `MUTATIONS: FORBIDDEN`, `0` mutation disque hors `final_report.md`, `0` manifeste requis (`0` auto-spawn)).
- **Question directrice** : la file batch, la télémétrie KV-cache, les diagnostics d'échec/reprise (`failure_diagnosis.json`, `resume_context.md`, `self_heal_events.jsonl`, `dequeue_error.md`) et l'hygiène des quotas AGY (`[ORCH-BATCH-01]` / `[ORCH-AGY-01]` / `[TOOL-DEVEX-16]` / `[TOOL-DEVEX-17]`) sont-ils sains, cohérents et exempts d'anomalies bloquantes ?

## Faits & Mesures
- Périmètre audité en lecture seule : `data/batches/batch_queue.parquet`, absence ou état de `data/batches/batch_active.pid`, propreté de `data/batches/` (`_archive/`), `kv_telemetry.json`, `self_heal_events.jsonl`, `dequeue_error.md`, `failure_diagnosis.json`, `resume_context.md`, `config/ini/orchestrator.ini` et `tmp/repo_tree.txt`.
- Sécurité & visibilité synoptique `:ro` : lecture seule autorisée sur les 3 `repo_tree.txt` et `git -C /app status -sb` / `log` (`0` commande Git mutante, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3, `0` suppression de conversation ou d'artefact).

## Rapports Sources
- N/A

## Objectif & Invariants
- Produire un diagnostic factuel vérifié sur disque dans `final_report.md` (`0` modification du dépôt, `0` manifeste requis (`0` auto-spawn), `0` commande Git mutante, `0` accès `~/.aws/*` ni `AWS_*`, `0` mutation AWS/S3).
- Invariants à contrôler : intégrité de `data/batches/batch_queue.parquet` et absence de PID orphelin (`batch_active.pid`), unicité monotone `bNNNN`, résolution `TYPE` JIT multi-cibles, fenêtre `RUNNING`-anchored `batch-status` (`<= 4 096 B`), compatibilité duale des capsules `b{rank:04d}-lotY.Z__*` et `ISO_*`, stabilité `pfx_hash` et ratio KV-cache (`kv_telemetry.json`, préfixe statique `> 85 %` avant `\n- BUILD=`, phases Tier-1/Tier-2 `heal_t1`/`heal_t2_*` et repli `PASSES` sur `turns` / `heal_attempt*.log`), ventilation `failure_diagnosis.json` (`pre_boot_harness` vs `runtime_qa`, arrêt Fail-Fast strict au 1er `FAILED`), étanchéité cible + fraîcheur `mtime >= started_at` de `resume_context.md` (`0` fuite cross-bloc `tmp/last_error_report.txt`), traçabilité `self_heal_events.jsonl` et `dequeue_error.md`, quotas/usage AGY et hygiène `brain/` / `keep_recent` (`tools/agy_hygiene_helpers.py`, `mixin_agy_usage_hygiene.py`, simulation `make batch-agy-clean dry_run=1 prune_orphans=1` uniquement, `0` suppression), propreté de `data/batches/` (`_archive/`), et santé QA (`make budget`, `make check-q`).

## Pistes d'Exploration
- Fichiers candidats : `tools/batch_scheduler.py`, `tools/batch_heal_helpers.py`, `tools/build_id_utils.py`, `tools/agy_hygiene_helpers.py`, `tools/mixins/batch_scheduler/mixin_{agy_usage_hygiene,batch_control,batch_dequeue_diag,batch_kv_telemetry,batch_queue,batch_reports,batch_resume_recovery,batch_self_heal_runner,batch_telemetry,batch_worker}.py`, `config/ini/orchestrator.ini`.
- Commandes lecture seule : `make batch-status`, `make batch-agy-clean dry_run=1 prune_orphans=1`, `make budget`, `make check-q`, `git -C /app status -sb`.

## Validation
- `make batch-status`, `make batch-agy-clean dry_run=1 prune_orphans=1`, `make budget`, `make check-q`, contrôle `git -C /app status -sb` d'absence totale de mutation disque hors `final_report.md` et `0` manifeste requis (`0` auto-spawn).
