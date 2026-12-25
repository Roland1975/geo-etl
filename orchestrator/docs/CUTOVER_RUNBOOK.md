<!-- docs/CUTOVER_RUNBOOK.md -->
# Runbook Opérationnel de Cutover Strangler Fig (`geo-etl` -> `orchestrator/`)

> **Exécution opérateur humain uniquement** (strictement hors file autonome 24h).
> Spécifications SSOT actives : `[ORCH-ARC-01]`, `[ORCH-BATCH-01]`, `[ORCH-AGY-01]`.

---

## 1. Pré-vol Opérateur

1. **Confiance des workspaces AGY (`trustedWorkspaces`)** :
   - Vérifier que `~/.gemini/antigravity-cli/settings.json` contient dans `trustedWorkspaces` les trois chemins exacts :
     - `/app`
     - `/app/modules/isfyou-builder`
     - `/app/orchestrator`
   - Contrôle lecture seule (sans muter `~/.gemini/`) :
     ```bash
     python3 -c "import json, pathlib; p = pathlib.Path.home()/'.gemini/antigravity-cli/settings.json'; print(json.loads(p.read_text())['trustedWorkspaces'])"
     ```
   - Rappel des gardes runtime actives (`orchestrator/tools/agy_run.py`) :
     - Pre-flight `verify_workspace_trusted()` bloque en Fail-Fast (`[TRUSTED_WORKSPACE_MISSING]`) avant lancement PTY si la cible manque.
     - Détection PTY temps réel sur `"Do you trust"` / `"trust this workspace"` (`PTY_WORKSPACE_TRUST_MARKER`) pour prévenir tout gel headless.

2. **File inactive, workspace Git propre & tag de sauvegarde pré-cutover** :
   ```bash
   cd /app
   make batch-status
   test ! -f data/batches/batch_active.pid && echo "OK: no active worker PID"
   test -z "$(git status --porcelain)" && echo "OK: clean git working tree"
   git tag -a pre-orchestrator-cutover -m "Pre-cutover snapshot before switching root harness to orchestrator/"
   ```

3. **Rappel sécurité AWS (`[TOOL-DEVEX-07]` / `[ORCH-AGY-01]`)** :
   - Aucune lecture, affichage, copie ou exfiltration de `~/.aws/credentials`, `~/.aws/config`, `*accessKeys*.csv`, `*credentials*.csv`, `*.pem`, `*.key` ou de variables `AWS_*`.
   - Aucune commande AWS/S3 mutante ou destructive (`cp`, `sync`, `mv`, `rm`, `rb`, `mb`, `put-*`, `delete-*`).

---

## 2. Certification Pré-Bascule Strangler Fig

1. **Tollgate QA autonome `orchestrator/`** :
   ```bash
   make -C /app/orchestrator sync-headers \
     && make -C /app/orchestrator tree \
     && make -C /app/orchestrator budget \
     && make -C /app/orchestrator check-q
   ```
   Critères bloquants : `EXIT 0`, `0 OVER`, `0` import `geo-etl`/`modules`/`core`/`executors`/`boto3`/`botocore`/`awscli`, `0` évasion `sys.path`, `3/3` specs actives (`ORCH-ARC-01`, `ORCH-BATCH-01`, `ORCH-AGY-01`) et `12` suites hermétiques `PASS`.

2. **Isolation bidirectionnelle côté racine (`geo-etl`)** :
   ```bash
   cd /app && pytest tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py
   ```

3. **Smokes CLI non-mutants** :
   ```bash
   make -C /app/orchestrator batch-status
   make -C /app/orchestrator om-lint target=orchestrator
   PYTHONPATH=/app/orchestrator python3 /app/orchestrator/tools/batch_scheduler.py check-scope --target orchestrator
   ```
   Attendu : `[SCOPE OK] target=orchestrator (0 dirty file(s))` et `EXIT 0` sur les `3` commandes.

---

## 3. Procédure de Bascule du Worker & des Makefiles Racine

1. **Arrêt propre du worker historique** (si actif) :
   ```bash
   cd /app && make batch-stop && test ! -f data/batches/batch_active.pid
   ```

2. **Bascule déclarative des Makefiles racine** :
   - **`/app/makefiles/05_batch.mk`** : rediriger toutes les cibles `batch-*` (`batch-plan`, `batch-resume`, `batch-cancel`, `batch-stop`, `batch-update`, `batch-delete`, `batch-archive`, `batch-status`, `batch-export-reports`, `batch-tail`, `batch-agy-clean`) vers `PYTHONPATH=/app/orchestrator python3 orchestrator/tools/batch_scheduler.py` (ou `make -C orchestrator ...`), en ajoutant la propagation `om_targets=` (`--om-targets "$(om_targets)"`) et `no_start=1` (`--no-start`) dans `batch-plan`.
   - **`/app/makefiles/00_helpers.mk` (`L417-469`)** : rediriger les `4` cibles `om-read`, `om-plan`, `om-write`, `om-lint` vers `PYTHONPATH=/app/orchestrator python3 orchestrator/tools/om_manager.py` (ou `make -C orchestrator om-*`).

3. **Invariants de couplage entrant préservés (ne PAS déplacer)** :
   - `tools/publish_ssot.py` **reste dans `geo-etl`** (importé par `tools/export_common_release.py` et invoqué par `orchestrator/` exclusivement via le hook CLI déclaratif `ssot_publish_command` dans `orchestrator/config/agent_harness_contract.yaml`).
   - `tools/mixins/live_status/mixin_proc_and_batch_probe.py` **reste découplé** dans `geo-etl` (lecture disque pure de `data/batches/` sans import du harnais).

4. **Validation par lot pilote supervisé `READ_ONLY`** (avant tout retrait du harnais racine) :
   - Planifier un lot `READ_ONLY` mono-mission ciblé (`make batch-plan ids="<id_ro>" target=orchestrator bg=0`), vérifier `batch-status`, `final_report.md`, la télémetrie KV-cache (`> 85 %`) et `git status --porcelain` vide.

---

## 4. Adaptation des Verrous QA Racine (`geo-etl`) lors du Retrait du Harnais Racine

Une fois le lot pilote validé, retirer le harnais dupliqué de la racine `/app` dans un commit dédié et mettre à jour les `3` verrous QA racine :

1. **Suppression des fichiers du harnais racine migrés** :
   - Retirer les `4` outils : `tools/agy_run.py`, `tools/batch_scheduler.py`, `tools/batch_spawn_plan.py`, `tools/om_manager.py`.
   - Retirer les `2` répertoires de mixins : `tools/mixins/batch_scheduler/` et `tools/mixins/om_manager/`.

2. **`tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_workspace_integrity.py`** :
   - Décrémenter la partition `tools/*.py` de **`44 -> 40`** :
     - `_AGENT_HARNESS_FILES` : `15 -> 11` (retirer `agy_run`, `batch_scheduler`, `batch_spawn_plan`, `om_manager`).
     - `_AGENT_HARNESS_DIRS` : retirer `batch_scheduler` et `om_manager`.
   - Nettoyer `ALLOWLIST_BATCH_RUNS_TO_CORE_DOMAIN` si devenu obsolète, et vérifier que le wrapper `makefiles/05_batch.mk` reste couvert par `make_help.makefile_sections`.

3. **`tests/tool/agent_governance/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py`** :
   - Retirer ou adapter `assert len(batch_mixins) == 26` (`L46-47`) ainsi que les imports `tools.agy_run` et `tools.mixins.batch_scheduler` (la couverture correspondante est désormais assurée par les `12` suites hermétiques sous `orchestrator/tests/`).

4. **`config/audit_rules.yaml`** :
   - Retirer `batch_scheduler` et `om_manager` de `stray_scanner.tool_mixin_subdirs`.

5. **Double validation bloquante** :
   ```bash
   cd /app && make check-q && make -C /app/orchestrator check-q
   ```

---

## 5. Compatibilité Duale `data/batches/` (`bXXXX-lotY.Z__*` + `ISO_*_lot*`)

- **Schémas Parquet intacts** : `BATCH_QUEUE_SCHEMA` (`29` colonnes) et `BATCH_STATE_SCHEMA` (`13` colonnes) identiques bit-à-bit.
- **Double lecture transparente** : `orchestrator/tools/batch_scheduler.py` lit et ordonne simultanément le nouveau format Option 1 `b{rank:04d}-lotY.Z__{target}__{YYYYMMDD_HHMMSS}` et l'historique `ISO_YYYYMMDD_HHMMSS_lotN[.M]` à travers `data/batches/`, `data/batches/_archive/` et `data/batches/archived/`.
- **Commits Option 1 compatibles** : format `bXXXX-lotY.Z: [{target}] {slug}` lisible par les parseurs `geo-etl` existants (`resolve_current_build_id`).
- **Observabilité `batch-status`** : affichage de la colonne `TARGET` avec garde Stop-Loss `<= 4 096 B` sur le rendu terminal.

---

## 6. Préservation Cryptographique `(v1.03, b747-lot320.5)` et `latest -> v1.03.01`

Après la bascule, vérifier l'immuabilité stricte sur disque des pins de release et l'absence totale d'impact sur `modules/isfyou-builder` (`0 %` de diff) :

| Pin | Fichier | Champs immuables attendus |
| :--- | :--- | :--- |
| `v1.03` | `data/pins/v1.03/release.json` | `ssot_build_id=b747-lot320.5`, `ssot_bundle_sha256=1cc1ef2457bc66bbc8483c8931f393afea7dccbb61061da20fb8462e572374f0`, `common_export_rel=common/v1.03_b747-lot320.5`, `common_bundle_sha256=a5671b11751cd74721216964af69b5713c51f565173d66653443a65c09604423` |
| `latest` (`v1.03.01`) | `data/pins/latest/release.json` | `release_id=v1.03.01`, `ssot_build_id=b775-lot327.2`, `common_export_rel=common/v1.03.01_b775-lot327.2`, `common_bundle_sha256=4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489` |

Commandes de contrôle :
```bash
cd /app && make pins
git -C /app diff --stat pre-orchestrator-cutover -- modules/isfyou-builder/ data/pins/
```
Attendu : `make pins` à `100 % OK` et `0` modification sous `modules/isfyou-builder/` ni `data/pins/`.

---

## 7. Procédure de Rollback Déterministe

En cas d'anomalie pendant ou après la bascule :

1. **Arrêter le worker `orchestrator/` et vérifier l'absence de PID actif** :
   ```bash
   make -C /app/orchestrator batch-stop
   test ! -f /app/data/batches/batch_active.pid && echo "OK: stopped"
   ```
2. **Restaurer le harnais et les Makefiles racine** (choisir `git revert` en priorité pour préserver l'historique, ou le tag de sauvegarde) :
   ```bash
   cd /app
   git revert --no-edit <cutover_commits>
   # Alternative d'urgence si branche locale non poussée :
   # git reset --hard pre-orchestrator-cutover
   ```
3. **Réconcilier `data/batches/batch_queue.parquet`** (schéma `29` colonnes entièrement réversible) :
   ```bash
   cd /app && make batch-stop && make batch-status
   ```
4. **Re-valider la santé globale racine et l'intégrité des pins** :
   ```bash
   cd /app && make check-q && make pins
   ```
