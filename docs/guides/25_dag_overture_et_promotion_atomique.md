# docs/guides/25_dag_overture_et_promotion_atomique.md

# Guide 25 — DAG Bronze `OVERTURE` (`v1.62`), Contrat `overture_v1`, Garde Pré-Vol & Promotion Atomique (`[REG-DL-03]`)

Ce guide constitue le runbook opérationnel complet du **3e DAG `OVERTURE`** (`config/ini/overture_dag.ini`, `[GLOBAL-ARC-52]`, `[REG-DL-03]`) qui gouverne l'acquisition, la validation contractuelle, l'audit différentiel et la promotion atomique révocable des releases **Overture Maps** consommées par le DAG analytique `ISO`.

---

## 1. Architecture `overture_v1` Hors Git & Résolution Dynamique `overture_release = active`

Contrairement aux versions antérieures où la release Overture était épinglée en dur dans `config/ini/iso_ingest_overture_transit.ini`, **`v1.62`** active par défaut **`overture_release = active`** (`[GLOBAL-CFG-1]`, `[REG-DL-03]`). À l'exécution, `resolve_active_overture_release(config)` (`core/utils/execution/exec_overture_locks.py`) résout dynamiquement ce mot-clé depuis `data/in/overture/manifests/overture_manifest.json` (et vérifie la cohérence avec le symlink relatif `data/in/overture/active -> <release>`). Le `run_id` des capsules `ISO_*` reçoit toujours la release concrète résolue (ex. `ISO_<TS>_2026-10-21.0_brussels_brussels`, jamais le littéral `"active"`).

### 1.1. Arborescence Disque `data/in/overture/` (`overture_v1`)

```text
data/in/overture/
├── active -> 2026-10-21.0                          # Symlink relatif atomique (swappé sous LOCK_EX)
├── .overture_swap.lock                             # Verrou POSIX fcntl.flock (chaîné après infra_swap_lock)
├── .staging/                                       # Zone tampon isolée des téléchargements en cours
├── manifests/
│   ├── overture_manifest.json                      # Pointeur actif (schema_version="overture_v1", active_release, revision_id)
│   ├── releases/
│   │   └── 2026-10-21.0.json                       # Inventaire consolidé de tous les datasets de la release
│   └── revisions/
│       └── OVERTURE_REV_<TS>_2026-10-21.0.json     # Snapshot immuable de révision (bootstrap ou promotion) pour rollback O(1)
└── 2026-10-21.0/
    └── <dataset>/
        ├── dataset_manifest.json                   # Inventaire O(1) des Parquets, hash de schémas & statut contract_compatible
        ├── overture_diff_report.json               # Rapport d'audit différentiel (mode, baseline, severity, promotion_eligible)
        └── raw_<theme>_<type>.parquet              # 15 Parquets Bronze natifs (8 actifs Stage 00 + 7 passifs)
```

### 1.2. Inventaire Disque de la Release Bootstrappée `2026-10-21.0`

Le bootstrap non-destructif (`make overture-bootstrap release=2026-10-21.0`, `producer_run_id = "BOOTSTRAP"`) indexe **`8` datasets**, **`120` Parquets** (`15` schémas/dataset : `8` actifs Stage 00 + `7` passifs) et **`12 173 578` lignes totales** sans aucun re-téléchargement réseau :

| Dataset (`global.toi_<dataset>`) | Schémas | Lignes Totales | Contrats Stage 00 (`8` actifs) | Codec Physique Natif |
| :--- | :---: | :---: | :---: | :--- |
| `arlon` | `15` | `102 477` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| `brussels` | `15` | `2 305 504` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| `colfontaine_commune` | `15` | `54 605` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| `hainaut` | `15` | `8 665 242` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| `leuven` | `15` | `361 017` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| `namur` | `15` | `249 215` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| `uccle_churchill` | `15` | `40 057` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| `uccle_commune` | `15` | `395 461` | `OK` | `SNAPPY` (`NONE` si `0` ligne) |
| **Total (`2026-10-21.0`)** | **`120`** | **`12 173 578`** | **`8/8 OK`** | `SNAPPY` / `NONE` (ex. `base_bathymetry` à `0` ligne) |

> **Spécificité physique Bronze** : Les fichiers téléchargés par le CLI `overturemaps` conservent leur codec natif (`SNAPPY`, ou `NONE` lorsque `num_rows == 0` comme sur le schéma passif `base_bathymetry` sans relief bathymétrique en zone continentale). L'audit physique $O(1)$ (`pyarrow.parquet.ParquetFile`) accepte `SNAPPY`, `NONE` et `ZSTD`, tout en tolérant en `INFO` un schéma passif à `0` ligne.

---

## 2. Les 3 Étapes du DAG `OVERTURE` (`config/ini/overture_dag.ini`)

Le DAG `OVERTURE` (capsules Time Capsule partitionnées sous `data/runs/overture/OVERTURE_<datetime>_<release>_<dataset>/`) découple strictement la **`candidate_release`** (`config/ini/overture_fetch_raw.ini`) de l'**`active_release`** en production : tant que `make overture-promote` n'a pas été exécuté, aucune exécution `ISO` n'est impactée.

| `idx` | Identifiant (`id`) | Logique & Exécuteur | Responsabilité Souveraine |
| :---: | :--- | :--- | :--- |
| `00` | `overture_fetch_raw` | `core/logic_overture_fetch_raw.py` / `executors/exec_overture_fetch_raw.py` | Télécharge dans `.staging/` les `15` schémas Overture (ou `8` actifs si `lean_mode = True`) sur la double enveloppe **`compute_halo_bbox(dataset_bbox, ds_spec["halo_buffer_km"])`** (`+15.0 km` pour un corridor transfrontalier comme `arlon_luxembourg`, `+0.0 km` pour BE), audite en $O(1)$ chaque Parquet via PyArrow (`SNAPPY`/`NONE`/`ZSTD`), déplace atomiquement vers `data/in/overture/<candidate_release>/<candidate_dataset>/` sous `overture_swap_lock(exclusive=True)`, écrit `dataset_manifest.json` et le rapport ASCII. |
| `10` | `overture_validate_contracts` | `core/logic_overture_validate_contracts.py` / `executors/exec_overture_validate_contracts.py` | Vérifie en $O(1)$ les `8` actifs / `7` passifs, contrôle la BBOX effective vs `global.toi_<dataset>` (`bbox_tolerance_deg = 0.02°`), et exécute un **dry-probe SQL strict `LIMIT 0`** contre les `8` contrats YAML actifs Stage 00 (`config/contracts/ingest_overture_transit/`). Un champ `names.common` absent avec repli `names.primary` valide émet un `WARN` ; toute expression SQL cassée émet un `BREAKING` (`contract_compatible = False`, bloquant si `fail_on_contract_break = True`). |
| `20` | `overture_diff_and_audit` | `core/logic_overture_diff_and_audit.py` / `executors/exec_overture_diff_and_audit.py` | Compare le candidat à la baseline (`active_release` ou `baseline_release_override`, ou mode `BOOTSTRAP` si aucune baseline) : diff de schéma Arrow $O(1)$, deltas de volume et BBOX, stats sémantiques DuckDB (`null_rate`, Top-10 catégories) sur les `8` actifs, calcul de la sévérité globale et persistance de `overture_diff_report.json` + rapport ASCII. |

### Fallback Persistant (`persistent_fallback_dir`)
Chaque `.ini` du DAG `OVERTURE` déclare :
```ini
persistent_fallback_dir = "{global.overture_base_dir}/{overture_fetch_raw.candidate_release}/{overture_fetch_raw.candidate_dataset}"
```
Ce mécanisme permet d'activer uniquement `aliases="10,20"` (`make overture-activate stages="10,20" release=2026-10-21.0 dataset=brussels && make overture`) pour revalider et auditer un dataset déjà présent sur disque **sans aucun appel réseau** (`0` re-téléchargement).

---

## 3. Matrice de Sévérité (`INFO` / `WARN` / `BREAKING`) & Seuils INI

Les seuils de décision sont externalisés dans `config/ini/overture_diff_and_audit.ini` et `config/ini/overture_validate_contracts.ini` :

| Sévérité | Critères Déclencheurs | Effet sur `make overture-promote` |
| :---: | :--- | :--- |
| **`INFO`** | `contract_compatible = True`, `0` finding bloquant, deltas volume / nulls / BBOX sous les seuils (inclut les schémas passifs à `0` ligne comme `base_bathymetry`). | Promotion atomique autorisée directement (`promotion_eligible = True`). |
| **`WARN`** | `names.common` absent avec repli `names.primary` valide ; chute de volume `>= warn_row_drop_pct` (`10.0%` si baseline `>= min_rows_for_drop_guard = 50`) ; hausse de nulls `>= warn_null_rate_delta_pct` (`5.0` pts) ; rétrécissement BBOX `>= warn_bbox_shrink_deg` (`0.01°`) ou dépassement `bbox_tolerance_deg` (`0.02°`). | Bloquée par défaut ; autorisée uniquement avec l'acquittement explicite **`force_warn=1`** (`force_warn_allowed = True`). |
| **`BREAKING`** | Parquet actif Stage 00 manquant ou corrompu ; rupture SQL `LIMIT 0` sur un contrat actif ; chute de volume `>= breaking_row_drop_pct` (`25.0%`) ; hausse de nulls critique `>= breaking_null_rate_delta_pct` (`20.0` pts). | **Strictement bloquée** (`promotion_eligible = False`), même si `force_warn=1` est fourni. |

---

## 4. Garde Pré-Vol `OVERTURE -> ISO` & Hiérarchie Globale de Verrous POSIX

1. **Verrous sans deadlock (`main.py`, `core/utils/execution/exec_infra_locks.py`, `core/utils/execution/exec_overture_locks.py`)** :
   - Avant d'exécuter une étape `ISO`, `main.py` acquiert toujours les verrous partagés (`LOCK_SH`) dans l'ordre canonique **`infra_swap_lock -> overture_swap_lock`** (`infra_read_lock` puis `overture_read_lock`), libérés automatiquement en sortie de `ExitStack`.
   - Aucun processus ne prend jamais `overture_swap_lock` avant `infra_swap_lock`, éliminant structurellement tout risque de deadlock circulaire.
2. **Garde Pré-Vol Fail-Fast (`core/utils/dag/overture_preflight_guard.py`)** :
   - `verify_overture_preflight(config, active_stages)` valide : la présence et le contrat `schema_version = "overture_v1"` de `overture_manifest.json`, la cohérence du symlink `data/in/overture/active`, la présence des `8` Parquets actifs Stage 00 du `overture_source_dataset`, et leur intégrité physique $O(1)$ (`SNAPPY` | `NONE` | `ZSTD`).
   - En cas d'anomalie, le pipeline s'interrompt immédiatement avant toute ouverture DuckDB avec une exception taguée `[GLOBAL-ARC-14] [REG-DL-03]`. En Stage 00 (`executors/exec_ingest_overture_transit.py`), tout Parquet actif manquant lève également un `FileNotFoundError` Fail-Fast (zéro contournement silencieux).

---

## 5. Contrôle Pré-Vol Distant STAC + Arrow $O(1)$ (`make overture-schema-check`) & Runbook CLI (`[TOOL-DEVEX-10]`, `[REG-DL-03]`)

Avant tout téléchargement réseau massif via `overture_fetch_raw`, **`make overture-schema-check`** (`tools/discover_sources.py`, `OverturePreflightSchemaMixin`) vérifie à distance la compatibilité contractuelle de la release candidate sans rapatrier de données :

- **Résolution STAC + Footer Parquet S3 $O(1)$** : interroge le catalogue STAC (`overturemaps.core.{get_available_releases, _get_files_from_stac}` avec `BBox`) sur les **`15` schémas** déclarés dans `config/sources_catalog.yaml` (`6` `CRITICAL_STAGE00`, `3` `CRITICAL_STAGE30_40`, `6` `PASSIVE`), puis lit uniquement le footer Parquet distant via `pyarrow.fs.S3FileSystem(anonymous=True, region="us-west-2")` + `pq.ParquetFile.schema_arrow`.
- **Diff Arrow Récursif & Dry-Probe SQL DuckDB `LIMIT 0`** : compare l'arbre complet (`STRUCT`/`MAP`/`LIST`) contre les Parquets locaux de la baseline (`active` ou release explicite) via `OvertureSchemaDiffMixin.flatten_arrow_schema_paths()`, puis exécute un dry-probe `LIMIT 0` sur table Arrow vide (`v_remote_probe`, via `get_duckdb_connection()` `[GLOBAL-ARC-23]`, avec repli `names.common -> WARN`) contre les `6` contrats YAML Stage 00 et les colonnes requises Stage 30/40 (`stage30_40_required_columns`).
- **Codes de sortie, Support `datalake` & Rapport Atomique** : retourne **`EXIT 0`** pour `COMPATIBLE` / `WARN_SCHEMA_DRIFT` et **`EXIT 2`** pour `BREAKING_SCHEMA_CHANGE` (rupture dry-probe ou erreur STAC/S3 sur un des `9` schémas critiques). Résout nativement `dataset=datalake` / `regional_datalake` via `global.overture_datalake_bbox` (en cohérence avec `tools/toggle_aliases.py`). En mode intégré (`make sources-discover`), le rapport JSON `overture/overture_preflight_schema_report.json` est persisté atomiquement dans le drop cible.
- **Couplage bloquant par défaut dans `make overture-activate`** : `makefiles/01_dag_overture.mk` exécute automatiquement `python tools/discover_sources.py --overture-schema-check` avant `tools/toggle_aliases.py`. Sur `BREAKING_SCHEMA_CHANGE` (`EXIT 2`), la propagation `|| exit $$?` interrompt immédiatement l'activation et empêche toute génération d'`override/OVERTURE_*_override.ini`. Le contournement explicite **`skip_schema_check=1`** (`1|true|TRUE|yes` ; strictement booléen : `skip_schema_check=0` maintient le contrôle) reste disponible, notamment pour la revalidation locale hors ligne (`stages="10,20"`).

```bash
# 0. Contrôle pré-vol distant STAC + footer S3 O(1) + dry-probe DuckDB LIMIT 0 (0 téléchargement de données)
make overture-schema-check
make overture-schema-check release=latest dataset=brussels baseline=active
make overture-schema-check release=latest dataset=datalake baseline=active

# 1. Bootstrap initial non-destructif d'une release existante sur disque (0 téléchargement réseau)
make overture-bootstrap release=2026-10-21.0 dry_run=1
make overture-bootstrap release=2026-10-21.0

# 2. Acquisition, validation contractuelle & audit différentiel d'une release candidate (pré-vol distant bloquant actif par défaut)
make overture-activate stages="0-20" release=2026-11-18.0 dataset=brussels [baseline=active] [lean=1]
make overture-activate stages="0" release=2026-11-18.0 dataset=datalake lean=1
make overture

# 2 bis. Revalidation + diff local sur disque sans appel réseau (opt-out explicite skip_schema_check=1 + fallback persistant Stage 00)
make overture-activate stages="10,20" release=2026-10-21.0 dataset=brussels skip_schema_check=1
make overture

# 3. Diagnostic, vérification pré-vol & synthèse du diff
make overture-status
make overture-check
make overture-diff release=2026-10-21.0 dataset=brussels

# 4. Promotion atomique (swap symlink 'active' + overture_manifest.json + snapshot OVERTURE_REV_*)
# Bonne pratique multi-datasets : omettre dataset= afin de préserver l'ensemble des datasets existants dans overture_manifest.json !
make overture-promote release=2026-11-18.0 [force_warn=1] [sync_ini=1]

# 5. Rollback O(1) vers la révision précédente ou une révision explicite
make overture-rollback [rev=OVERTURE_REV_20261125T185722_2026-10-21.0] [sync_ini=1]
```

> **Double enveloppe halo & garde-fou symétrique `[TOOL-DEVEX-05]`** : un dataset transfrontalier téléchargé via `overture_fetch_raw` (`core/logic_overture_fetch_raw.py`) inclut nativement son `halo_buffer_km` (`compute_halo_bbox`). En cohérence, `make iso-activate` (`tools/mixins/toggle_aliases/mixin_cli_actions.py`) valide `compute_halo_bbox(toi_bbox, toi_halo_km) <= compute_halo_bbox(dataset_bbox, ds_halo_km)`, autorisant directement `dataset=arlon_luxembourg` pour `toi=arlon_luxembourg` tout en rejetant les datasets trop étroits. Voir [Guide 26](docs/guides/26_activation_multi_pays_transfrontaliere.md).

### Dépréciation de `make fetch-overture` & Rôle de `make audit-overture` (`[TOOL-DEVEX-03]`)
- **`make fetch-overture`** (`tools/fetch_overture.py`) est conservé comme **wrapper de compatibilité déprécié** qui délègue directement le téléchargement en staging atomique à `OvertureFetchRawLogic` (`core/logic_overture_fetch_raw.py`). Pour tout nouveau téléchargement gouverné, privilégier `make overture-activate stages="0-20" ... && make overture`.
- **`make audit-overture`** (`tools/audit_overture.py`) reste l'auditeur vertical ASCII détaillé (`audit_schema_overture_<dataset>.txt` + `audit_samples_overture_<dataset>.txt`, `[TOOL-AUDIT-00]`) pour l'inspection fine des colonnes et échantillons hydratés d'un dataset brut ; il résout désormais automatiquement `overture_release = active` via `resolve_active_overture_release(config)` lorsqu'aucun `release=` n'est forcé.
