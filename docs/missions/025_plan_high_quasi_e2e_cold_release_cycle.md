# docs/missions/025_plan_high_quasi_e2e_cold_release_cycle.md
# Mission 025 [READ_ONLY_PLAN] — Cycle générique Quasi-E2E Cold Release (audit, exécution, GO/NO-GO, bump mineur & nettoyage)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N vers `AUTO_PLAN_MANIFEST` (0 mutation Git, 0 ETL en phase parent) orchestrant de bout en bout un cycle générique de release **quasi-E2E cold** sur `benelux_fr_de` : on conserve les sources locales `OSM`, `GTFS` et `OVERTURE raw` (`0` téléchargement) et on reconstruit en cold tout l'aval (`OVERTURE 10-60` -> `INFRA 0-30/40-55` -> `ISO 0-100` -> `EXPORTS 10-40` + Stage 40 `geo-sandbox`).
- **Réutilisabilité** : ce gabarit `025` est conçu pour les releases à **incrément mineur** (`v1.0X` -> `v1.0(X+1)`) et servira de socle à un futur `026` dédié au vrai E2E avec mise à jour des sources `OSM`, `GTFS` et `OVERTURE`.
- **Dérogation explicite `HANDS_OFF_INI`** : pour la phase d'audit préalable et de déblocage uniquement, l'opérateur **autorise explicitement** les corrections strictement ciblées et justifiées dans `config/ini/*.ini` afin d'éliminer tout bloquant avant l'exécution du quasi-E2E.

## Faits & Mesures
- Éléments structurels du dépôt à vérifier dynamiquement (sans figer d'identifiants obsolètes) :
  - Version catalogue active et calcul de l'incrément mineur suivant (`v1.0X` -> `v1.0(X+1)`).
  - Baseline épinglée courante sous `data/pins/` (`overture`, `infra`, `iso`, `exports`) et santé de `make pins`.
  - Scripts `reproduce_forward.sh` de chaque DAG et dernière capsule quasi-E2E cold de référence (chronométrie, pics RAM/Spill/Valhalla, `duckdb_spill_mb` vs `app_chunks_mb`).
  - Plafonds mémoire des profils `.ini` (ex. `exports_aggressive.max_memory_global`), `mem_limit` Docker Valhalla (`docker-compose.yml`), espace disque (`df -h`), et état de `make cockpit`.
- Règle de timeout pour l'exécution du quasi-E2E : prévoir **`timeout=50400` (14 h)** via `make batch-plan` et respecter `[OPS-TIMEOUT-GUARD]` (`make metrics-forecast`).

## Rapports Sources
- Derniers rapports `exec_quasi_e2e_*` et `audit_quasi_e2e_*` sous `data/batches/` (à découvrir dynamiquement sur le `HEAD` courant).

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant le cycle complet en sous-lots `WRITE_COMMIT` / `READ_ONLY` atomiques et séquentiels :
  0. **Préambule — Auto-vérification de l'OM `025`** : confronter cet OM générique aux évolutions récentes du dépôt (cibles Make, profils DAG, schémas de télémétrie, structure des scripts `reproduce_forward.sh`, outils de purge). Si des dérives existent, inclure un sous-lot initial mettant à jour `docs/missions/025_plan_high_quasi_e2e_cold_release_cycle.md`.
  1. **Phase 1 — Audit préalable & déblocage (`HANDS_OFF_INI` autorisé)** : vérifier tous les bloquants potentiels avant de lancer ~8 h de calcul (plafonds mémoire `.ini`, `mem_limit` Valhalla, sources locales `OSM`/`GTFS`/`OVERTURE raw`, espace disque, `make cockpit`, `make pins`). Si un bloquant est détecté, générer le sous-lot correctif minimal ciblé (avec dérogation `.ini` justifiée, tests et validation rapide) avant d'enchaîner.
  2. **Phase 2 — Exécution Quasi-E2E Cold (`timeout=50400`)** : détecter la version active `v1.0X`, calculer la candidate `v1.0(X+1)` (incrément mineur), enchaîner les scripts `reproduce_forward.sh` de chaque DAG en conservant les sources locales (`0` téléchargement), avec `valhalla-restart` de sécurité avant `infra-promote`, `valhalla-stop` avant `ISO`, Stage 40 `geo-sandbox`, et persistance atomique des Run IDs et métriques de la release.
  3. **Phase 3 — Audit final `GO / NO-GO`** : comparer `v1.0(X+1)` à la baseline épinglée `v1.0X` via `make capsule-inspect` (delta lignes et valeurs `N=100`), `make audit-parquet-meta`, `make diff-brands-stratum`, et `run_metrics` / `stage_metrics` (durées, pics RAM, `duckdb_spill_mb` vs `app_chunks_mb`). Produire un verdict explicite **`GO`** ou **`NO-GO`** et afficher les commandes `make pin` prêtes à copier-coller (sans exécuter `make pin` automatiquement).
  4. **Phase 4 — Clôture conditionnelle (uniquement si `GO`)** :
     - **Bump mineur** : incrémenter la version catalogue par défaut vers `v1.0(X+1)` (tests et sync SSOT alignés, `make check-q` `4/4 OK`).
     - **Nettoyage des runs superflus** : exécuter d'abord une passe `dry-run` vérifiée puis la purge réelle des runs non épinglés/superflus (dry-runs, rejeux sentinelles de lots, essais intermédiaires).
     - **Règle de rétention stricte** : protéger (a) pour chaque DAG (`overture`, `infra`, `iso`, `exports`), tous les runs rattachés à un E2E valide et épinglé dans `data/pins/`, et (b) les runs de la nouvelle release `v1.0(X+1)` fraîchement validée en `GO` (en attendant l'exécution manuelle des `make pin`).
     - En cas de **`NO-GO`** : `0` bump, `0` purge, `0` mutation Git (`NO_CHANGES`).
- Invariants de cadrage :
  - `0` téléchargement externe, `0` accès AWS, `0` modification automatique de `data/pins/`.
  - Hors phase 1 (déblocage pré-flight explicitement autorisé), `HANDS_OFF_INI` redevient strict.
  - Respect de la matrice SSOT de rejeu sur les sous-lots correctifs hors exécution quasi-E2E.
  - `make budget` `0 OVER`, `make audit-dead-refs` `strict_dead=0`, `make check-q` `4/4 OK` sur tout sous-lot modifiant du code ou du SSOT.

## Pistes d'Exploration
- `config/ini/global_dags.ini`, `docker-compose.yml`
- `data/pins/` (tous les aliases et métadonnées de provenance)
- `data/metrics/run_metrics.parquet` et `data/metrics/stage_metrics.parquet`
- Scripts `reproduce_forward.sh` / `reproduce_e2e_*.sh` et outils de nettoyage (`tools/clean_datalake.py` ou cibles Make équivalentes)
- Commandes lecture seule : `make budget`, `make tree`, `make audit-dead-refs`, `make pins`, `make infra-cache-status`, `make metrics-forecast`, `df -h`

## Validation
- `git status --short && make budget`
