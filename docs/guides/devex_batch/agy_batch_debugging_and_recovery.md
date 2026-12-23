# docs/guides/devex_batch/agy_batch_debugging_and_recovery.md

# Guide Opérationnel — Diagnostic, Déblocage et Reprise des Batches AGY

Ce runbook décrit la procédure complète d'observation, de triage, de déblocage chirurgical et de reprise des lots autonomes `agy` orchestrés par `tools/batch_scheduler.py` et `tools/agy_run.py` dans le conteneur `geo-etl` (`[TOOL-DEVEX-04]`, `[TOOL-DEVEX-07]`, `[TOOL-DEVEX-09]`, `[TOOL-DEVEX-10]`, `[TOOL-DEVEX-16]`, `[GLOBAL-ARC-46]`).

---

## 1. Enjeux Opérationnels & Retour d'Expérience (`lot159.2` -> `lot160.0`)

### Pourquoi ne jamais tuer aveuglément `geo-etl`, `batch_scheduler.py` ou `agy`
Lorsqu'un lot autonome semble « au repos » (`CPU < 3 %`, `run_thinking.log` silencieux), un arrêt brutal (`docker restart geo-etl`, `kill -9` sur le worker ou `agy`) expose à quatre risques majeurs :
1. **Perte de progression saine** : un téléchargement multi-Go (`sources-fetch`, Overture), une fusion `osmium` ou un build `valhalla_build_tiles` en cours de vidage disque peut afficher un CPU proche de `0 %` tout en progressant normalement.
2. **Désynchronisation d'état** : laisser `data/batches/batch_active.pid`, `batch.pid` et `batch_state.parquet` en statut `RUNNING` / `RUNNING_RUN`, ce qui bloque la file tant que la réconciliation n'est pas exécutée.
3. **Artefacts partiels orphelins** : fichiers temporaires `.<cible>.tmp.<PID>` ou conteneurs DooD (`osmium` / `valhalla_build_tiles`) toujours actifs sur l'hôte Docker.
4. **Arbre Git sale (`git status -sb`)** : `plan_batch()` et `run_worker_loop()` exigent un arbre Git propre avant de démarrer un nouveau lot (`[TOOL-DEVEX-07]`).

### Retour d'expérience réel : incident `lot159.2` (OM 294) & durcissement `lot160.0`
- **Incident (`lot159.2`, commit `75cb5faf`)** : lors de `make sources-fetch target_drop=2026-12-04`, `agy` attendait passivement une tâche de fond (`python tools/discover_sources.py --fetch`) figée sur un socket TCP muet à `67 MB` sur le 12e fichier OSM (`nl_noord_brabant`), alors que `2.8 GB` (`11/14` fichiers) étaient déjà validés. Les 3 conteneurs (`geo-etl`, `valhalla`, `valhalla-2`) affichaient `< 3 %` CPU et `run_thinking.log` n'avançait plus.
- **Résolution chirurgicale** : l'inspection `/proc/<PID>/fd`, `/proc/<PID>/io`, `/proc/<PID>/wchan` et `ss -tpn` a isolé le sous-processus Python bloqué. Un `kill -9 <PID_ENFANT>` ciblé + suppression du fichier partiel `.<cible>.tmp.<PID>` a renvoyé `exit code 137` au shell parent, réveillé instantanément la boucle réactive d'`agy`, et déclenché une reprise incrémentale automatique (`ALREADY_FETCHED` vérifié par taille/MD5/SHA-256) sans perdre les `2.8 GB` déjà acquis.
- **Durcissement (`lot160.0`, commit `8452caa5`)** : `tools/mixins/discover_sources/mixin_sources_fetch.py` applique désormais `_MAX_CONNECT_TIMEOUT_SEC = 15.0`, `_MAX_READ_TIMEOUT_SEC = 45.0`, `raw_sock.settimeout(r_to)`, un garde-fou d'inactivité inter-chunks, `3` retries à backoff exponentiel, la purge atomique des orphelins `.<target>.tmp.*` avant écriture et en `try/finally`, ainsi qu'un log de progression tous les `50 MB` ou `20s` (`[TOOL-DEVEX-10]`, `[GLOBAL-ARC-32]`).
- **Risque résiduel** : un gel silencieux reste possible sur d'autres workloads longs (conteneurs DooD `osmium` ou `valhalla_build_tiles`, requêtes HTTP tierces, contention de verrou `fcntl.flock`, ou stall TUI/PTY d'`agy`).

---

## 2. Architecture d'Exécution & Chaîne de Processus (`PGID` / PTY / DooD)

### Hiérarchie réelle des processus dans `geo-etl`
```text
make batch-plan ids="..."                          [CLI utilisateur — s'arrête dès l'enfilement]
 └─ python3 tools/batch_scheduler.py worker        [PGID 1, start_new_session=True]
     │  écrit: data/batches/batch_active.pid, batch_worker.log | verrou: batch_worker.lock
     └─ bash data/batches/<BATCH_ID>/run_batch.sh  [PGID 2, BATCH_SUPERVISED=1]
         │  écrit: <BATCH_DIR>/batch.pid, batch_master.log
         └─ python3 tools/agy_run.py inv|run       [PTY 200x220, install_sighup_shield()]
             │  UNIQUE écrivain de inv_thinking.log / run_thinking.log (+ *_raw.log)
             └─ /usr/local/bin/agy --dangerously-skip-permissions  [PGID 3, start_new_session=True]
                 └─ bash -c "<commande outil>"     [Sous-tâche / background task]
                     ├─ python3 tools/discover_sources.py | tools/prepare_infra_sources.py | main.py
                     ├─ pytest / mypy / duckdb
                     └─ docker run ... (via /var/run/docker.sock -> DooD éphémère sur l'hôte)
                         └─ osmium / valhalla_build_tiles (conteneur frère hors arbre /proc de geo-etl)
```

### Anatomie des fichiers d'état (Parquet ZSTD atomiques) & verrous POSIX `fcntl.flock`
Le scheduler n'utilise **ni SQLite ni JSON mutable** pour sa file : toute persistance est **Parquet ZSTD atomique** (écriture `.tmp.<PID>` + `os.replace`) protégée par `fcntl.flock` (`[TOOL-DEVEX-07]`, `[GLOBAL-ARC-52]`) :

| Artefact / Verrou | Rôle exact | Producteur / Garde-fou |
| :--- | :--- | :--- |
| `data/batches/batch_queue.parquet` (`29` col.) | File globale des lots (`QUEUED`, `RUNNING`, `DONE`, `FAILED`, `ABORTED`, `CANCELLED`, `ARCHIVED`), `queue_rank`, `build_id`, `commit_sha`, métadonnées JIT (`enqueued_paths`, `enqueued_sha256`, `materialized`, `parent_report`, `parent_seq`) | `tools/mixins/batch_scheduler/mixin_batch_queue.py` sous `data/batches/batch_queue.lock` |
| `data/batches/<BATCH_ID>/batch_state.parquet` (`13` col.) | État par mission (`PENDING`, `RUNNING_INV`, `RUNNING_RUN`, `DONE`, `FAILED`, `ABORTED`, `exit_code`, `duration_s`, `commit_sha`) | `tools/batch_scheduler.py` (`write_state_parquet_atomic`) |
| `data/batches/<BATCH_ID>/batch_plan.yaml` & `batch_plan_command.txt` | Métadonnées figées du lot (`inv_model`, `run_model`, `timeout`, `idle_timeout`) et commande canonique de rejeu (matérialisés à `t1` au dépilage JIT) | `tools/mixins/batch_scheduler/mixin_batch_materializer.py` (`materialize_batch`) |
| `data/batches/<BATCH_ID>/LOT_CONTEXT.md` | Fiche O(1) d'auto-découverte (`batch_id`, `build_id`, `lot<N>.<M>`, `spawn_depth`, `parent_batch_id`, `parent_report`, table missions) | `tools/mixins/batch_scheduler/mixin_batch_hierarchy.py` |
| `data/batches/batch_active.pid` & `<BATCH_DIR>/batch.pid` | PID du worker superviseur (propriété exclusive `BatchWorkerMixin`) et PID de `run_batch.sh` | `tools/mixins/batch_scheduler/mixin_batch_worker.py` |
| `data/batches/batch_worker.lock` & `batch_spawn.lock` | Verrous exclusifs mono-worker et d'idempotence auto-spawn `(parent_batch_id, seq)` | `tools/mixins/batch_scheduler/mixin_batch_worker.py`, `mixin_batch_auto_spawn.py` |
| `<BATCH_DIR>/self_heal_events.jsonl` & `<STEP_DIR>/heal_attempt<k>.log` | Journal atomique JSONL (`fcntl.flock`) des passes `[AUTO-HEAL TIER-1]` / `[AUTO-HEAL TIER-2]` et journaux isolés Tier-2 (respect absolu du Single-Writer sur `run_thinking.log`) | `tools/mixins/batch_scheduler/mixin_batch_exit_classifier.py`, `tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py` |
| `.infra_swap.lock`, `.cache_write.lock`, `.overture_swap.lock` | Verrous `fcntl.flock` protégeant les swaps atomiques `data/infra/`, le cache Valhalla H3 Res 6 et `data/in/overture/` | `core/utils/execution/exec_infra_locks.py`, `core/utils/execution/exec_overture_locks.py` |

---

## 3. Matrice de Triage : Distinguer les 4 États d'un Lot Apparent « Au Repos »

Avant toute intervention, lancer `make status` (sonde live unifiée en lecture seule) puis classifier systématiquement la situation dans l'un des **4 états** ci-dessous :

| État | Symptômes observés (CPU / Logs) | Preuve Noyau (`/proc`) & Docker | Verdict | Action recommandée |
| :--- | :--- | :--- | :--- | :--- |
| **1. I/O lent mais sain** | `geo-etl` CPU `0–5 %`, `run_thinking.log` silencieux pendant plusieurs minutes | `/proc/<PID>/io` (`rchar`/`wchar`/`write_bytes`) incrémente entre `t` et `t+15s` ; `.tmp.<PID>`, `data/temp_spill/` ou `valhalla_tiles` grossit ; socket `ESTABLISHED` actif ; ou conteneur DooD actif dans `docker stats` | **SAIN — NE PAS TUER** | Laisser terminer. Vérifier la progression périodiquement via `stat` / `docker stats`. |
| **2. Enfant bloqué (socket muet / deadlock / DooD figé)** | CPU `~0 %`, `run_thinking.log` figé, aucune nouvelle ligne sur `> 60 s` | `/proc/<PID>/io` strictement identique sur `30–60 s` ; `.tmp.<PID>` figé à l'octet près ; `/proc/<PID>/wchan` bloqué sur `tcp_recvmsg`, `futex`, `flock_lock_inode_wait` ou `pipe_read` ; `ss -tpn` figé ; ou conteneur DooD bloqué | **ENFANT BLOQUÉ** | **Protocole chirurgical (§5)** : `kill -9 <PID_ENFANT>` (ou `docker rm -f <dood_id>`) + purge de `.<cible>.tmp.<PID>`. Ne pas tuer `agy`. |
| **3. Limite harness / stall PTY / blocage `agy` ou `agy_run.py`** | Tâche de fond coupée après `~30 min`, ou TUI bloqué sur slash-menu/modal, ou `agy` sans sous-processus actif ni sortie PTY | Aucun enfant workload actif dans `ps -ef --forest` ; `*_raw.log` montre un prompt/modal figé ou un timeout `idle_timeout_sec` (`1800s`) / `max_timeout_sec` (`43200s`) dépassé | **SESSION AGY FIGÉE** | Vérifier d'abord le **Self-Healing PTY** (§3.1). Si persistant : **Escalade propre (§6)** (`make batch-stop` -> `make batch-resume` / `make batch-plan resume=1`). |
| **4. Lot déjà terminé ou arrêté** | Aucun worker actif, logs terminés par `[TÉLÉMÉTRIE FIN]` ou code retour non nul | `make batch-status` affiche `DONE`, `FAILED`, `ABORTED` ou `CANCELLED` ; `batch_state.parquet` et `final_report.md` reflètent l'issue | **TERMINÉ / EN ATTENTE** | Consulter `final_report.md`, `batch_master.log`, `git status -sb`. Relancer via `make batch-resume` (ou `make batch-plan resume=1`) si `FAILED`/`ABORTED`. |

### 3.1 Garde-fous internes automatiques de `tools/agy_run.py`
Avant d'intervenir sur un **État 3**, vérifier que les garde-fous intégrés ne sont pas déjà en train de récupérer la session :
- **Timeouts paramétriques (`config/ini/global_dags.ini` `[batch]`)** : `max_timeout_sec = 43200.0` (`12h`) et `idle_timeout_sec = 1800.0` (`30 min`). Tant que `AgyPtyFilterMixin.has_active_background_or_child_task()` (`tools/mixins/batch_scheduler/mixin_agy_pty_filter.py`) détecte dans `/proc` un enfant actif correspondant à `_CHILD_WORKLOAD_RE` (`make`, `pytest`, `mypy`, `duckdb`, `python3`, `docker`, `osmium`, `valhalla*`, `curl`, `bash`, `sh`, `tar`, `gzip`, `pigz`, `rsync`, `ogr2ogr`, `main.py`, `tools/`), le compteur d'inactivité `last_data_ts` est rafraîchi en continu.
- **Self-Healing PTY au démarrage (`tools/mixins/batch_scheduler/mixin_batch_pty_healing.py`)** :
  - `sanitize_pty_prompt_payload()` neutralise les prompts commençant par `/` pour éviter l'ouverture du slash-menu TUI.
  - Palier 1 (`t=15s` si slash-menu détecté) et Palier 2 (`t=45s` si stall silencieux) : envoi automatique de `ESC+Enter` (`[BATCH SELF-HEALING]`).
  - Palier 3 (`t=75s`, `DEFAULT_STARTUP_STALL_TIMEOUT`) : levée `[PTY_STARTUP_STALL]`, archivage du log brut dans `*.aborted_attempt<N>.log` et relance transparente (`DEFAULT_MAX_STARTUP_RETRIES = 3`) sur le même budget global `max_timeout_sec`.
- **Auto-continuations (`MAX_AUTO_CONTINUATIONS = 3`) & protection anti-wipe** : si `agy` rend la main avant d'avoir produit `final_report.md` (avec `AUTO_PLAN_MANIFEST_START..END` en `READ_ONLY_PLAN`) et `=== RAPPORT DE CLÔTURE ===`, `tools/agy_run.py` réinjecte automatiquement jusqu'à `3` invites de clôture (résolution prioritaire de `--draft-file` devant `draft.md` local pour le routage du mode). Un stall startup (`[PTY_STARTUP_STALL]`) durant une `AUTO-CONTINUATION` est intercepté de manière non destructive (`[BATCH SELF-HEALING]` + `break`) afin de préserver les journaux et le workspace sans relancer la phase ni effacer `run_thinking.log` (un timeout non-startup est propagé tel quel avec tag `[TOOL-DEVEX-07]`).
- **Filtrage chrome TUI `agy 1.5.30`** : `AgyPtyFilterMixin._CHROME_RE` (`(?:Press\s+)?esc to interrupt`) et `BatchPtyHealingMixin._STARTUP_CHROME_RE` (`(?:Press\s+)?esc to interrupt|Model Selection`) neutralisent les fragments de tips/modales `agy 1.5.30` pour éviter toute pollution de `*_thinking.log` et tout désarmement prématuré du watchdog startup.
- **Isolation environnement AWS headless (`[TOOL-DEVEX-07]`)** : `tools/agy_run.py` construit l'environnement du sous-processus `agy` via `build_isolated_agy_env()`, qui supprime toute variable `AWS_*` et injecte `AWS_SHARED_CREDENTIALS_FILE=/dev/null`, `AWS_CONFIG_FILE=/dev/null` et `AWS_EC2_METADATA_DISABLED=true` (en préservant `os.environ` et les shells interactifs opérateur ; voir les interdictions autonomes dans `AGENTS.md`).
- **Redaction déterministe des secrets AWS (`[TOOL-DEVEX-07]`)** : `redact_aws_secrets()` masque automatiquement les clés `AKIA`/`ASIA` (`[REDACTED_AWS_ACCESS_KEY_ID]`) et les affectations `aws_secret_access_key`/`aws_session_token` (`[REDACTED_AWS_SECRET]`) dans `_emit_dual()` (avant écriture dans `log_f`, `raw_f` et `stdout`) ainsi que sur le flux PTY brut `raw_handle` dans `_read_until_prompt_ready()`.

### 3.2 Self-Healing Multi-Niveaux & Couche 3 Auto-Resume Worker `1×` (`[TOOL-DEVEX-16]`)
Lorsque `run_batch.sh` détecte un exit prématuré sur `phase=run`, `phase=qa` (`WRITE_COMMIT`) ou `phase=spawn` (`READ_ONLY_PLAN`/`READ_ONLY`), il délègue automatiquement à `python3 tools/batch_scheduler.py heal` (`BatchExitClassifierMixin` + `BatchSelfHealRunnerMixin`), puis le superviseur `BatchWorkerMixin` applique la Couche 3 Auto-Resume (`BatchResumeRecoveryMixin`) :
- **Taxonomie fermée `EXIT_CATEGORIES`** :
  - `fatal` (`tier=0`, `0` retry) : garde anti-récursion `BATCH_SELF_HEAL_ACTIVE=1`, `git status --porcelain` non vide en `READ_ONLY`/`READ_ONLY_PLAN` (Fail-Fast absolu sans auto-heal), signaux d'arrêt (`-15`, `130`, `137`, `143`), dépassement `max_timeout_sec`/`idle_timeout_sec` hors startup, `max_spawn_depth` dépassé ou quota épuisé.
  - `recoverable_deterministic` (`[AUTO-HEAL TIER-1]`, `0` appel LLM) : assainissement atomique des placeholders chevrons (`{var}` / `${VAR}`) et sections canoniques OM manquantes/vides (`tools/mixins/batch_scheduler/mixin_batch_exit_classifier.py`, câblé aussi dans `tools/batch_spawn_plan.py`), ou resynchronisation `sync_all_headers` + `sync_repo_tree` en dérive QA mécanique.
  - `recoverable_llm` (`[AUTO-HEAL TIER-2]`, boucle LLM headless bornée) : invocation non-interactive `agy --print --disable-slash-commands` recevant le diagnostic tronqué (`stderr`, `tmp/last_error_report.txt` en `qa`, erreur `extract_auto_plan_manifest` / `om-lint` en `spawn`/`om_lint`), avec `BATCH_SELF_HEAL_ACTIVE=1` dans l'environnement enfant et journal isolé `<STEP_DIR>/heal_attempt<k>.log` (jamais d'écriture dans `run_thinking.log` ni `inv_thinking.log`).
- **Couche 3 Auto-Resume Worker `1×` (`BatchResumeRecoveryMixin`, `tools/mixins/batch_scheduler/mixin_batch_resume_recovery.py`)** :
  - Déclenchée dans `BatchWorkerMixin.run_worker_loop()` uniquement après échec non nul de `run_batch.sh`, **strictement avant** de dépiler le lot `QUEUED` suivant (`lotN.2`, `lot(N+1).0`).
  - **Contexte diagnostique KV-safe (`<STEP_DIR>/resume_context.md`, `<= 2 500` car.)** : écrit atomiquement avant la troncature des logs par `run_batch.sh` (métadonnées d'échec, `5` derniers événements `self_heal_events.jsonl`, `git status --short`/`git diff --stat` `<= 20` L, extrait d'erreur `<= 1 500` car., directives direct-fix ou `head=1`/`after=`). Injecté en **suffixe terminal** par `AgyPromptContractMixin.build_consolidated_prompt()` uniquement quand `BATCH_RESUME=1` (`0 B` ajouté en run nominal, préfixe KV-cache `> 85 %` invariant), puis purgé automatiquement à `rc == 0`.
  - **Garde-fous anti-boucle & zéro contournement tollgate** : anti-récursion `BATCH_AUTO_RESUME_ACTIVE=1`, exclusions fatales (`-15`/`130`/`137`/`143`, `git_dirty`/`read_only_git_dirty`, `phase_timeout`, `max_spawn_depth_exceeded`, quota épuisé), empreinte SHA-256 `duplicate_failure_signature` (`SAME_ERROR_STOP`), conservation du `build_id` figé et `log_mode="a"` sur `batch_master.log`.
- **Confinement strict `READ_ONLY` / `READ_ONLY_PLAN`** : `run_self_heal_recovery()` vérifie `git status --porcelain` **avant** et **après** chaque passe Tier-2 ; toute mutation d'un fichier suivi Git bascule immédiatement en `FATAL` (`reason=read_only_plan_confinement_breach`, code retour `1`).
- **Observabilité JSONL & `make batch-status`** : chaque passe ajoute une ligne atomique (`fcntl.flock` + `fsync`) dans `<BATCH_DIR>/self_heal_events.jsonl` (`ts_brussels`, `seq`, `phase`, `mode`, `tier` `1`/`2`/`3`, `category`, `reason`, `action`, `attempt`, `max_attempts`, `duration_s`, `verdict`, `changes`). `make batch-status` (`tools/mixins/batch_scheduler/mixin_batch_control.py`) affiche alors sous `[BATCH DETAIL]` la ligne synthétique `🔧 [SELF-HEAL] lot<major>.<minor>: T1=<ok>/<tot> T2=<ok>/<tot>[ AR=<ok>/<tot>] (<verdict>)` (segment `AR=` conditionnel si `tier == 3`) sans modifier `BATCH_QUEUE_SCHEMA` (`29` col.) ni `BATCH_STATE_SCHEMA` (`13` col.).
- **Tuning INI Fail-Fast (`config/ini/global_dags.ini` `[batch]`)** : `max_self_heal_attempts = 2` (`0` désactive Tier-2), `self_heal_timeout_sec = 900.0` (surcharge `AGY_SELF_HEAL_TIMEOUT` ou `--timeout`) et `max_auto_resume = 1` (`0` désactive Couche 3 ; surcharge `AGY_MAX_AUTO_RESUME`).

---

## 4. Arsenal Complet de Diagnostic (Supervision, Noyau Linux, Réseau & DooD)

### 4.1 Supervision Live Status, Scheduler & Logs de Capsule
```bash
# Sonde live unifiée lecture seule (multi-tableaux ASCII SUMMARY/PLAN vertical/ACTIVE <= 48 L / 6 KB par défaut, hôte tuxedo2 /proc + conteneur geo-etl)
# Détecte en direct RUNNING_HEAL (Tier-2), RUNNING_AUTO_RESUME (Couche 3) et applique le garde-fou 99% spawn
make status
make status lot=286.2
make status run=ISO_20261220T110152_2026-11-18.0_benelux_border_corridor_arlon_luxembourg
make status compact=1  # Rendu compact 4 blocs legacy (<= 16 L, <= 2 KB)
make status json=1     # Payload JSON structuré complet

# Vue synthétique de la file (10 derniers lots, colonne RANK, LOT, STATUS, DURATION_M, EXIT)
make batch-status
make batch-status lot=161

# Suivi temps réel du journal maître du lot actif (ou d'un lot ciblé)
make batch-tail
make batch-tail lot=161.0

# Export consolidé des rapports finaux d'un ou plusieurs lots
make batch-export-reports lot=161

# Lecture ciblée des artefacts de la capsule active (ex. depuis l'hôte ou dans geo-etl)
cat data/batches/<BATCH_ID>/LOT_CONTEXT.md
tail -n 80 data/batches/batch_worker.log
tail -n 100 data/batches/<BATCH_ID>/batch_master.log
tail -n 100 data/batches/<BATCH_ID>/<SEQ>__<ID>_<SLUG>/run_thinking.log
tail -n 100 data/batches/<BATCH_ID>/<SEQ>__<ID>_<SLUG>/run_raw.log
```

### 4.2 Inspection Noyau Linux (`/proc`), Disque, Verrous & Réseau
```bash
# 1. Arbre complet des processus avec PID, PPID, PGID, état, durée (s), CPU/RAM et fonction noyau (wchan)
ps -ef --forest
ps -eo pid,ppid,pgid,stat,etimes,pcpu,pmem,wchan:24,args --sort=start_time

# 2. Descripteurs de fichiers ouverts par le PID suspect (repérer .tmp.<PID>, sockets, pipes)
ls -l /proc/<PID>/fd

# 3. Preuve objective de progression I/O : comparer 2 relevés à 15 s d'intervalle
cat /proc/<PID>/io && sleep 15 && cat /proc/<PID>/io

# 4. État noyau précis (ex. tcp_recvmsg, futex_wait_queue, flock_lock_inode_wait, pipe_read)
cat /proc/<PID>/wchan
grep -E '^(Name|State|Pid|PPid|Threads|VmRSS|voluntary_ctxt_switches|nonvoluntary_ctxt_switches):' /proc/<PID>/status

# 5. Sockets TCP actives (vérifier Recv-Q / Send-Q et pair distant)
ss -tpn

# 6. Vérifier la croissance réelle d'un fichier partiel ou du spill DuckDB
stat -c '%s %y %n' <chemin_fichier_tmp>
ls -lh data/temp_spill/

# 7. Détecter une contention de verrou POSIX fcntl.flock (batch_*.lock, .infra_swap.lock, .overture_swap.lock)
lslocks 2>/dev/null || cat /proc/locks
```

### 4.3 Contrôle Docker & Conteneurs DooD (`osmium`, `valhalla_build_tiles`)
```bash
# Inventaire de tous les conteneurs (incluant DooD éphémères lancés via docker.sock)
docker ps -a --format 'table {{.ID}}\t{{.Image}}\t{{.Status}}\t{{.Names}}'

# Instantané CPU / RAM / Net I/O / Block I/O des 3 services principaux (+ tout conteneur DooD actif)
docker stats --no-stream geo-etl valhalla valhalla-2

# Journaux d'un conteneur principal ou d'un conteneur DooD éphémère bloqué
docker logs --tail 100 <container_id_or_name>

# Santé des profils INFRA et des serveurs Valhalla
make infra-status
make infra-check
```

---

## 5. Protocole Chirurgical de Déblocage d'un Enfant Bloqué (Sans Casser `agy`)

Appliquer **uniquement** pour un **État 2** confirmé (sous-processus feuille bloqué, session `agy` saine en attente).

### Checklist en 4 étapes strictes
1. **Isoler le PID feuille exact** : via `ps -ef --forest`, repérer le processus feuille enfant du shell d'`agy` (ex. `python3 tools/discover_sources.py --fetch ...`).
   - **INTERDICTION ABSOLUE** de cibler le PID `1` du conteneur, `tools/batch_scheduler.py worker`, `run_batch.sh`, `tools/agy_run.py` ou `/usr/local/bin/agy`.
2. **Confirmer l'immobilité sur `30–60 s`** :
   - `rchar`/`wchar`/`write_bytes` dans `/proc/<PID>/io` strictement constants ;
   - taille du fichier `.<cible>.tmp.<PID>` (identifié via `ls -l /proc/<PID>/fd`) figée à l'octet près ;
   - `ss -tpn` immobile ou conteneur DooD à `0.00 %` CPU / `0 B` Block I/O dans `docker stats`.
3. **Tuer chirurgicalement le seul enfant bloqué** :
   ```bash
   # Cas A : sous-processus local dans geo-etl
   kill -9 <PID_ENFANT>

   # Cas B : conteneur DooD éphémère bloqué (ex. osmium ou valhalla_build_tiles)
   docker rm -f <DOOD_CONTAINER_ID>
   ```
4. **Purger uniquement le fichier temporaire partiel associé** :
   ```bash
   # Exemple : ne supprimer QUE le .tmp.<PID> du fichier interrompu
   rm -f <dossier>/.<nom_fichier_cible>.tmp.<PID_ENFANT>
   ```
   Ne **jamais** supprimer les fichiers déjà promus et validés dans le dossier cible (ils seront réutilisés en `ALREADY_FETCHED` ou ré-exploités par idempotence).

### Mécanisme exact de réveil réactif d'`agy`
1. `kill -9 <PID_ENFANT>` termine le sous-processus avec le code retour **`137`** (`128 + 9`).
2. Le shell parent géré par `agy` récupère immédiatement `Command exited with code 137`.
3. Le sous-processus disparaît de `/proc`, ce qui libère aussi le watchdog `/proc` de `tools/agy_run.py`.
4. Le harness `agy` injecte la notification de fin de tâche (avec `exit code 137`) dans le tour de raisonnement suivant.
5. `agy` constate l'interruption réseau/subprocess et relance la commande de manière idempotente (les artefacts déjà validés par MD5/SHA-256 ou manifeste sont sautés automatiquement).

---

## 6. Procédures d'Escalade & Récupération Propre (`agy_run.py` / `batch_scheduler.py`)

Si la session `agy` elle-même est figée (**État 3**) ou si l'utilisateur souhaite interrompre proprement le lot en cours :

### 6.1 Arrêt propre privilégié : `make batch-stop`
```bash
# Arrêter le worker actif et le lot RUNNING en cours (cascade QUEUED -> CANCELLED sur sa famille)
make batch-stop

# Cibler uniquement une famille ou un sous-lot précis (protège tout worker tiers non propriétaire)
make batch-stop lot=161
make batch-stop lot=161.1
```
**Protocole anti-deadlock en 3 phases (`tools/mixins/batch_scheduler/mixin_batch_control.py`)** :
1. **Phase 1 (sous `batch_queue.lock`)** : lecture de `batch_queue.parquet`, résolution de la famille ciblée et vérification de propriété `active_pid`, puis libération immédiate `LOCK_UN`.
2. **Phase 2 (hors verrou)** : snapshot `/proc` de tous les descendants (`PGID 2` / `PGID 3` + `batch.pid`) **avant** tout signal, envoi de `SIGTERM` au groupe de processus, attente active `2.0 s` avec détection des zombies (`State == Z` / `os.waitpid(WNOHANG)`), escalade `SIGKILL` anti-orphelins sur `desc_pgids` / `desc_pids`, puis suppression de `data/batches/batch_active.pid`.
3. **Phase 3 (sous `batch_queue.lock`)** : réconciliation atomique `RUNNING -> ABORTED` (`exit_code=-15`), appel idempotent de `reconcile_aborted_batch_state()` sur `batch_state.parquet` (`RUNNING_INV`/`RUNNING_RUN`/`PENDING -> ABORTED`, tout en préservant `DONE`/`FAILED`/`ABORTED`), nettoyage de `batch.pid`, cascade `QUEUED -> CANCELLED` sur les descendants avec impression `🔁 [REPLAY COMMAND]`.

### 6.2 Inspection post-incident & assainissement avant reprise
```bash
# 1. Vérifier l'état de la file et du lot arrêté
make batch-status

# 2. Vérifier l'arbre Git (DOIT être propre avant tout nouveau lot ; en mode batch-resume / resume=1, inspecter les edits partiels et resume_context.md)
git status -sb
git diff --stat

# 3. Vérifier l'absence de PID résiduel ou de conteneur DooD orphelin
ls -la data/batches/batch_active.pid 2>/dev/null || echo "OK: no active PID file"
docker ps -a

# 4. Optionnel : purger tmp/.check_qa_stamp.json (préserve tmp/repo_tree.txt)
make clean
```
> **Note** : si `batch_active.pid` contient un PID mort (crash brutal hors `make batch-stop`), un simple `make batch-stop` le réconcilie automatiquement (`error_reason = stale_pid_reconciled`) sans tuer de processus tiers.

### 6.3 Reprise (`make batch-resume` / `resume=1`), Contexte Diagnostique & Administration de la File
```bash
# Commande canonique ergonomique (unifiée avec make batch-plan resume=1) :
# reprend le dernier lot FAILED/ABORTED (ou ciblé), saute DONE ([SKIP DONE]),
# réutilise prompt_initio.txt ([REUSE BRIEF]) et injecte <STEP_DIR>/resume_context.md (KV-safe)
make batch-resume
make batch-resume lot=161.0

# Forcer une ré-investigation complète (phase INV + phase RUN) ou exécution avant-plan
make batch-resume lot=161.0 reinv=1 bg=0

# Surcharger les timeouts ou modèles pour le lot repris (scopé strictement au 1er tour use_ov)
make batch-resume lot=161.0 timeout=43200 idle_timeout=3600 run_model=gemini-4-neon-medium

# Alias rétro-compatible strictement équivalent :
make batch-plan resume=1 lot=161.0

# Workflow lot correctif sans casser l'ordre QUEUED :
# - Pendant qu'un lot N.1 tourne (RUNNING) : insérer avant N.2 via head=1 ou after=N.1
make batch-plan ids="296" head=1             # Insertion prioritaire en tête de file QUEUED
make batch-plan ids="296" after=161.1        # Insertion immédiatement après le lot 161.1
# - Si le lot N.1 est FAILED et le worker IDLE : replacer N.1 en QUEUED puis insérer le correctif en tête
make batch-update lot=161.1 status=QUEUED && make batch-plan ids="296" head=1

# Administration de file (sélecteur unifié 1-à-N : N, N.M, A-B, N,)
make batch-cancel lot=162.1                  # Annule un lot QUEUED (+ descendants) et affiche REPLAY COMMAND
make batch-update lot=161.0 status=FAILED    # Corrige un statut (supporte ARCHIVED avec déplacement physique)
make batch-delete lot=162.1                  # Supprime un lot non actif après affichage REPLAY COMMAND
make batch-archive lot=155-160 dry_run=1     # Prévisualise l'archivage vers data/batches/_archive/ (+ gzip *_raw.log)
```

---

## 7. Astuces Internes d'`agy`, du Scheduler (`INV` vs `RUN`) & Matrice d'Idempotence

### 7.1 Diagnostiquer `INV` (`gemini-4-neon-high`) vs `RUN` (`gemini-4-neon-medium`)
- **Auto-découverte O(1)** : lire `<BATCH_DIR>/LOT_CONTEXT.md` pour obtenir `lot<major>.<minor>`, `build_id`, `spawn_depth`, `parent_batch_id` et `parent_report` sans parcourir le disque.
- **Logs nettoyés vs bruts** :
  - `inv_thinking.log` / `run_thinking.log` : flux dédupliqué contenant `=== [PROMPT CONSOLIDÉ ENVOYÉ] ===`, `--- [USAGE DÉBUT] ---`, milestones (`Thought`, `Ran`, `Edited`), `[BATCH SELF-HEALING]`, `[AUTO-CONTINUATION #k/3]`, `--- [USAGE FIN] ---`, `=== RAPPORT DE CLÔTURE ===` et `=== [TÉLÉMÉTRIE FIN] ===`. **Contrat Single-Writer** : `tools/agy_run.py` en est l'unique écrivain via PTY.
  - `inv_raw.log` / `run_raw.log` : flux PTY brut complet (séquences ANSI, spinners, modales `/usage`, slash-menu éventuel). En cas de retry startup, consulter également `*.aborted_attempt<N>.log`.
- **Gardes post-run de `run_batch.sh` (`tools/mixins/batch_scheduler/mixin_batch_runs.py`)** :
  - Vérification non tautologique de `final_report.md` non vide + présence de `=== RAPPORT DE CLÔTURE ===` (ou `[TÉLÉMÉTRIE FIN]`).
  - Garde `READ_ONLY` / `READ_ONLY_PLAN` : vérification que `git status --porcelain` est vide (`COMMIT_SHA=READ_ONLY` ou `READ_ONLY_PLAN`).
  - Court-circuit QA `[SKIP QA STAMP]` : `python3 tools/check_qa.py --check-stamp` vérifie `tmp/.check_qa_stamp.json` pour éviter de relancer `make check-q` si aucun fichier suivi Git n'a bougé depuis le dernier `4/4 OK`.
  - Auto-spawn Plan-and-Execute : `tools/batch_spawn_plan.py` extrait `AUTO_PLAN_MANIFEST_START..END` (avec Tier-1 déterministe intégré hors `--dry-run`) et enfile les sous-lots `WRITE_COMMIT` (`lot<N>.1..K`).
  - Self-healing post-exit (`[TOOL-DEVEX-16]`) : en cas d'échec `run`, `qa` ou `spawn`, `run_batch.sh` appelle `tools/batch_scheduler.py heal` (journalisé dans `self_heal_events.jsonl` et `heal_attempt<k>.log`, résumé dans `make batch-status`), tout en maintenant un Fail-Fast absolu sans auto-heal sur le garde `READ_ONLY` Git dirty.
- **Mode monophase `om-read` / `om-plan` (`[SKIP RUN MONOPHASE]`)** : branche `IS_READ_ONLY=1` dans `tools/mixins/batch_scheduler/mixin_batch_runs.py` (`BATCH_INV_MODEL`, `docs/prompts/inv_read.txt` / `docs/prompts/inv_plan.txt`, `--report-file final_report.md`, journal unique `inv_thinking.log` Single-Writer, saut `RUN`, `git status --porcelain` vide, `COMMIT_SHA=READ_ONLY|READ_ONLY_PLAN`, auto-spawn `tools/batch_spawn_plan.py` en `READ_ONLY_PLAN`, self-healing `[TOOL-DEVEX-16]` préservant `BATCH_INV_MODEL`/`INV_EFFORT_ARGS`).
- **Relevé `/usage` JSON `agy 1.5.30` (`0` PII, deadline cumulé unique)** : `AgyUsageHygieneMixin.capture_usage_json()` (`tools/mixins/batch_scheduler/mixin_agy_usage_hygiene.py`, `agy usage --output-format json`, repli `-p /usage`, repli PTY interactif dans `tools/agy_run.py`) applique un deadline wall-clock cumulé unique (`deadline = time.monotonic() + eff_to`, coupure si `rem_to < 0.5s`) afin que la somme des deux sondes ne dépasse jamais `eff_to`, avec variables `AGY_CLI_HIDE_ACCOUNT_INFO=1`, `AGY_CLI_DISABLE_LATEX=1`, `AGY_CLI_DISABLE_AUTO_UPDATE=1` (`docker-compose.yml`) et sortie `Quota Summary (JSON)`.
- **Hygiène du stockage conversations (`make batch-agy-clean`)** : `make batch-agy-clean [keep_recent=100] [compact=1] [dry_run=1]` (`tools/batch_scheduler.py agy-clean` -> `run_conversations_hygiene()`), `conversations clean --keep-recent <N> --dry-run|--yes` + `conversations compact --dry-run` (prévisualisation `dry_run=1`) vs `--yes --delete-backups` (exécution réelle `dry_run=0`), dégradation propre `UNSUPPORTED_AGY_VERSION` si `< 1.5.15`. Routine de maintenance périodique recommandée dès que `~/.gemini/antigravity-cli/conversations` dépasse `100` entrées : exécuter `make batch-agy-clean keep_recent=100 compact=1 dry_run=1` puis `make batch-agy-clean keep_recent=100 compact=1`.
- **Matérialisation JIT (`t0` léger -> `t1` au dépilage)** : `plan_batch(..., materialize=False)` par défaut enfile une ligne légère (`materialized=False`, `enqueued_paths`, `enqueued_sha256`, `parent_report`, `parent_seq`) dans `batch_queue.parquet` (`29` col.) sans créer de dossier capsule à `t0`. Au dépilage `t1`, `BatchMaterializerMixin.materialize_batch()` (`tools/mixins/batch_scheduler/mixin_batch_materializer.py`) recharge les OM depuis `HEAD` (log `🔄 [JIT REFRESH]` si SHA-256 mis à jour) et applique `3` gardes Fail-Fast non-bloquants (`missing_mission_at_dequeue`, `mission_path_drift_at_dequeue`, `om_lint_failed_at_dequeue` -> passage `FAILED`, `exit_code=1`, `0` capsule créée, puis le worker poursuit sur le lot `QUEUED` suivant). Avant matérialisation, `make batch-status` affiche `⏳ [JIT QUEUED|FAILED]` sous `[BATCH DETAIL]` et `make batch-tail` renvoie une erreur `[TOOL-DEVEX-07]` explicite indiquant que `batch_master.log` n'est pas encore créé.

### 7.2 Matrice d'Idempotence & Reprise Incrémentale du Pipeline
| Brique / Commande | Mécanisme d'idempotence & reprise | Artefact de contrôle / Commande utile |
| :--- | :--- | :--- |
| **`make sources-fetch`** (`tools/mixins/discover_sources/mixin_sources_fetch.py`) | Reprise fichier par fichier via taille + MD5 + SHA-256 (`ALREADY_FETCHED`) ; purge auto `.<target>.tmp.*` avant écriture et en `try/finally` | Options `only=osm\|gtfs`, `keys="k1,k2"`, `dry_run=1`, `force=1` |
| **`make infra-prepare`** (`tools/prepare_infra_sources.py`) | Saut si `infra_prepared_manifest.json` (`infra_prepared_v1`) correspond à `pbf_inputs_sha256`, `pbf_output_sha256` et `gtfs_inputs_sha256` | `make infra-sources-status` ; opt-out `force=1` |
| **`infra_build_valhalla_graph`** (`core/logic_infra_build_valhalla_graph.py`) | Idempotence PBF fusionné via `.sha256` et graphe Valhalla via `valhalla_tiles_manifest.json` (`tiles_hash`) + `valhalla_tiles.tar` + `valhalla.json` | `[REG-VAL-10]`, `[REG-VAL-11]` ; opt-out `force_rebuild_valhalla=true` |
| **`infra_build_isochrones_res9`** (`core/logic_infra_build_isochrones_res9.py`) | Reprise incrémentale par **partition H3 Res 6** sous `data/infra/valhalla_cache/...` (`h3_res6_v3/` : `shared_isochrones/` & `profiles/.../transit_isochrones/`) : seules les tuiles `missing` sont calculées | `make infra-cache-status`, `make infra-cache-purge` (`[REG-VAL-12]`) |
| **`make etl` / `make iso`** (`main.py`, `tools/toggle_aliases.py`) | Reprise granulaire par plage de stages (`make iso-activate stages="15-52"`, `make infra-activate`, `make overture-activate`) via résolution automatique des stages amont (`0` appel HTTP Valhalla en ISO — consommation hors-ligne du cache `h3_res6_v3/` produit par INFRA `S40`/`S45`/`S50`/`S55`) | `make capsule-inspect [run=...] [compare=...]` (`[GLOBAL-ARC-46]`) |

---

## 8. Bonnes Pratiques de Découpage des Missions & Gestion des Quotas

1. **Granulométrie `< 30 min` par commande bloquante** : découper les opérations longues en étapes idempotentes distinctes (`make sources-fetch` -> `make infra-prepare` -> `make infra-activate stages="0-30" && make infra` -> `make infra-activate stages="40" && make infra` -> `make iso` par palier TOI crescendo) afin de rester sous les seuils d'inactivité et de capitaliser chaque checkpoint disque.
2. **Orchestration Plan-and-Execute (`READ_ONLY_PLAN` -> `WRITE_COMMIT`)** : privilégier les missions génériques `001..049` en `READ_ONLY_PLAN` qui émettent un `AUTO_PLAN_MANIFEST` 1-à-N scindé en sous-lots atomiques `WRITE_COMMIT` (`lot<N>.1..K`, `spawn_depth = 1`, cible normative `<= 12` fichiers hors `docs/`, `0 OVER` (`NEAR >= 85%` informatif), plafond Fail-Fast `15` `[TOOL-DEVEX-07]`).
3. **Pilotage des quotas 5h & hebdomadaires** :
   - Lire systématiquement les blocs `--- [USAGE DÉBUT] ---` et `--- [USAGE FIN] ---` dans `inv_thinking.log` / `run_thinking.log` (`Five Hour Limit Remaining` et `Weekly Limit Remaining`).
   - Conserver le découplage mono-modèle par phase (`inv_model=gemini-4-neon-high` pour l'investigation architecturale, `run_model=gemini-4-neon-medium` pour l'exécution chirurgicale) afin de préserver le KV-Cache et l'enveloppe de quota (`[TOOL-DEVEX-04]`).
   - Pour les runs lourds Palier 3 (`benelux_fr_de`, ~`1h35` warm / ~`6h35` cold `[TOOL-DEVEX-09]`), vérifier ou ajuster explicitement `timeout=` et `idle_timeout=` dès `make batch-plan`.

---

## 9. Publication SSOT Versionnée (`data/ssot/{build_id}/`) & Contrat Consommateur Externe

### 9.1 Gouvernance SSOT Maître (`geo-etl`) vs Consommateur Externe
- **SSOT maître unique (`geo-etl`)** : le harnais agentique, les templates de prompts et les spécifications normatives sont publiés sous forme de snapshots **immuables** dans `data/ssot/{build_id}/` (`[TOOL-DEVEX-17]`, `[GLOBAL-ARC-31]`).
- **SSOT local par dépôt consommateur** : un dépôt externe peut héberger ses propres missions (`docs/missions/`) et règles (`--rules-path` vers un `config/audit_rules.yaml` dédié) tout en consommant un snapshot maître en lecture seule via `--root-dir` + `--ssot-dir` (ou `GEO_ETL_SSOT_DIR`).
- **Immuabilité stricte** : aucun outil CLI (`tools/batch_scheduler.py`, `tools/agy_run.py`, `tools/om_manager.py`) n'écrit ni ne mute le répertoire `ssot_dir` ; tout actif manquant dans un `ssot_dir` explicite déclenche un `FileNotFoundError` Fail-Fast (`[TOOL-DEVEX-07]` / `[GLOBAL-ARC-31]`, `0` repli silencieux vers `/app`).

### 9.2 Publication Manuelle (`make ssot-publish`) & Hook Automatique Post-Lot
```bash
# Prévisualiser puis publier un snapshot (scope=full par défaut, ou scope=portable)
make ssot-publish dry_run=1
make ssot-publish scope=full
make ssot-publish scope=portable

# Lister les snapshots publiés (table ASCII triée du plus récent au plus ancien)
make ssot-publish list=1

# Vérifier l'intégrité complète (0 orphelin, 0 symlink, SHA-256 par fichier + bundle_sha256)
make ssot-publish verify=b703-lot306.2
make ssot-publish verify=b703-lot306.2 expected_sha256=<bundle_sha256>
make ssot-publish verify=b703-lot306.2 pin_file=/chemin/externe/.ssot-pin.json

# Générer ou mettre à jour le fichier d'épinglage consommateur .ssot-pin.json
make ssot-publish verify=b703-lot306.2 write_pin=/chemin/externe/.ssot-pin.json
```
- **Précédence `build_id` & indexation (`tools/publish_ssot.py`, `tools/mixins/publish_ssot/mixin_ssot_index_and_verify.py`)** : garde arbre Git propre, précédence `--build-id` > préfixe `bN-lotX.Y` du sujet `HEAD` > `GEO_ETL_BUILD_ID` (sans lecture `batch_queue.parquet`), reconstruction atomique de `data/ssot/INDEX.md` et **`0` symlink mutable `active`** (idempotence `already_published`, rejet Fail-Fast sur divergence).
- **Hook automatique post-lot (`tools/mixins/batch_scheduler/mixin_batch_ssot_publish.py`)** : câblé dans `BatchWorkerMixin.run_worker_loop()` (`tools/mixins/batch_scheduler/mixin_batch_worker.py`) après `sync_queue_commit_sha()`. Capture `pre_lot_head` pré-lot, agrège le diff `pre_lot_head..HEAD` (`1` seule publication finale sur lots multi-missions `K>1`), filtre selon `ssot_publication_contract` dans `config/agent_harness_contract.yaml` (exclut `READ_ONLY`, `READ_ONLY_PLAN`, `NO_CHANGES`, commits non-SSOT, arbre dirty ou lot `FAILED`), reste non-bloquant sur un lot `DONE` et supporte l'opt-out `BATCH_AUTO_PUBLISH_SSOT=0`.

### 9.3 Scopes `full` vs `portable` & Workflow Consommateur Externe
| Scope | Classes incluses (`scope_class`) | Usage cible |
| :--- | :--- | :--- |
| **`portable`** | `portable_contract` + `harness_template_mixed` (`config/agent_harness_contract.yaml`, `meta_prompt.yaml`, `AGENTS.md`, `docs/ssot/prompt_initio.txt`, `docs/prompts/*.txt`) | Dépôts consommateurs externes autonomes (harnais AGY sans règles métier `geo-etl`) |
| **`full`** (défaut) | `portable` + `geo_etl_schema_example` (`config/audit_rules.yaml`) + `geo_etl_domain` (`docs/ssot/yaml/specs/**/*.yaml`, `docs/ssot/yaml/pipeline/*.yaml`) | Audit complet, traçabilité SSOT et référence interne `geo-etl` |

Workflow type côté dépôt consommateur :
1. **Épingler** un snapshot vérifié dans `.ssot-pin.json` (`8` champs obligatoires : `schema_version`, `source_repo`, `build_id`, `source_scope`, `bundle_sha256`, `git_commit`, `snapshot_rel_path`, `pinned_at_utc`).
2. **Valider** le snapshot avant exécution (`python3 tools/publish_ssot.py --verify <snap_dir> --pin-file .ssot-pin.json`).
3. **Orchestrer** les lots sur le dépôt externe via `BatchSchedulerTool(root_dir=..., ssot_dir=...)`, `tools/batch_scheduler.py --ssot-dir <snap_dir>` ou `GEO_ETL_SSOT_DIR=<snap_dir>` : `BatchMaterializerMixin` (`tools/mixins/batch_scheduler/mixin_batch_materializer.py`) copie les prompts, `meta_prompt.yaml` et `prompt_initio.txt` depuis le snapshot, et `BatchRunsMixin` (`tools/mixins/batch_scheduler/mixin_batch_runs.py`) injecte `BATCH_SSOT_DIR` / `SSOT_ARGS=(--ssot-dir "${BATCH_SSOT_DIR}")` vers `tools/agy_run.py` et exporte `GEO_ETL_SSOT_DIR` vers les sous-appels.

### 9.4 Isolation Git, Audits Code & Protection Disque (`make datalake-clean`)
- **Git & audits code** : `data/ssot/` est gitignoré (`.gitignore`) et exclu des scans code/headers/arbre (`tools/audit_fractal.py`, `tools/sync_headers.py`, `tools/export_codebase.py`).
- **Protection disque absolue** : `data/ssot/` est strictement hors périmètre de `make datalake-clean` (`tools/mixins/clean_datalake/mixin_clean_scanner.py`), y compris avec `apply=1 include_archives=1` — aucun snapshot SSOT publié ne peut être purgé accidentellement par la maintenance du datalake.

---

## 10. Orchestration Multi-Cibles (`1 lot = 1 cible`) & Routage Conteneur Docker

### 10.1 Contrat `workspace_targets` & Périmètre `MODULE_ONLY`
- **Déclaration SSOT (`config/agent_harness_contract.yaml`)** : la section `workspace_targets` déclare `geo-etl` (défaut, `root_rel: "."`, `forbidden_git_prefixes: ["modules/"]`) et les modules autonomes tels que `isfyou-builder` (`root_rel: "modules/isfyou-builder"`, `allowed_git_prefixes: ["modules/isfyou-builder/"]`, `supports_etl_replay: false`) (`[TOOL-DEVEX-07]`).
- **Périmètre `MODULE_ONLY` (`[TOOL-DEVEX-17]`)** : prioritaire sur les regex pipeline `geo-etl` (`requires_etl_replay: false`, `0` ETL, validation `qa_command` / `make check-q`) ; `BatchSsotPublishMixin.maybe_auto_publish_ssot()` (`tools/mixins/batch_scheduler/mixin_batch_ssot_publish.py`) saute systématiquement la publication SSOT (`reason='module_target'`) sur tout lot non-`geo-etl`.
- **Auto-spawn cross-périmètres** : un plan parent `READ_ONLY_PLAN` peut enchaîner en Depth-First des sous-lots `geo-etl -> isfyou-builder -> geo-etl` (allocation d'ID par cible, prompts module avec repli orchestrateur, confinement strict par lot).

### 10.2 Commandes Opérationnelles & Garde Pré-Commit
```bash
# Créer, valider et planifier une mission ciblant un module (JIT)
make om-plan slug=audit_module target=isfyou-builder
make om-write slug=fix_module target=isfyou-builder
make om-lint id=050 target=isfyou-builder
make batch-plan ids="050" target=isfyou-builder

# Vérifier le confinement Git de la cible avant commit ou diagnostic
python3 tools/batch_scheduler.py check-scope --target isfyou-builder
make batch-status
```

### 10.3 Routage Pré-Conteneur vs Conteneur Docker Actif & Self-Heal
- **Mode pré-conteneur (`docker_container: null`)** : `tools/agy_run.py` et `run_batch.sh` exécutent AGY, la génération `make tree` cible et la QA module localement avec `cwd=target_root` et `PYTHONPATH` isolé (`build_isolated_agy_env()`, purge `AWS_*`).
- **Mode conteneur actif (`docker_container: "<name>"`)** : `run_batch.sh` valide Fail-Fast `docker inspect` avant tout step, puis `AgyDockerExecMixin` (`tools/mixins/batch_scheduler/mixin_agy_docker_exec.py`) route AGY et `qa_command` via `docker exec` (purge `AWS_*`, marqueur `AGY_DOCKER_SESSION_ID`, cleanup déterministe `SIGTERM -> SIGKILL` anti-orphelins).
- **Confinement & Self-Heal (`[TOOL-DEVEX-16]`)** : la QA cible est suivie de `python3 tools/batch_scheduler.py check-scope --target "${TARGET_NAME}"` avant `git add -A && git commit` ; en cas d'échec, le self-heal Tier-2 (`tools/mixins/batch_scheduler/mixin_batch_self_heal_runner.py`) route vers le conteneur ou `target_root`, et toute fuite hors périmètre déclenche `target_scope_confinement_breach` (`FATAL`).
