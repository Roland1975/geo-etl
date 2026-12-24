# docs/guides/devex_batch/pins_cockpit_et_reproductibilite_e2e.md

# Guide Opérationnel — Pins `vX.XX.YY`, `common-export`, Cockpit HTML, Reproductibilité E2E & Nettoyage Datalake

Ce guide de référence couvre le cycle complet de gouvernance des releases du Data Lake `geo-etl` : épinglage Git-like des `5` DAGs (`data/pins/`), publication immuable du bundle commun Option A (`make common-export` + `make ssot-publish`), observabilité hors ligne (`make cockpit`), génération de scripts de rejeu E2E (`make reproduce-script`) et purge sécurisée sous whitelist V3 (`make datalake-clean`) (`[GLOBAL-ARC-30]`, `[TOOL-DEVEX-03]`, `[TOOL-DEVEX-12]`, `[TOOL-DEVEX-13]`, `[TOOL-DEVEX-14]`, `[TOOL-DEVEX-17]`).

---

## 1. Socle Git-like `data/pins/` & Patch Releases `vX.XX.YY` (`[TOOL-DEVEX-14]`)

### 1.1 Arborescence, schéma `release_pin_v1` & index auto-reconstruit
Le socle `data/pins/` adopte une discipline de références immuables couvrant les **`5` DAGs** (`overture_raw`, `overture`, `infra`, `iso`, `exports`), sans aucun dossier `_meta/` ni symlink legacy hors gouvernance :

```text
data/pins/
├── INDEX.md                              # Index auto-reconstruit (4 sections, colonne Origin après Mode)
├── latest -> v1.03.01                    # Pointeur officiel trié par 3-uplet semver (major, minor, patch)
├── sentinels/
│   └── <sentinel_name> -> ../../runs/iso/ISO_...   # Symlinks relatifs confinés sous data/
├── v1.03/
│   ├── release.json                      # Schéma release_pin_v1 (5 DAGs, provenance, verdict GO)
│   ├── overture_raw -> ...               # Symlink relatif confiné sous data/
│   ├── overture -> ...
│   ├── infra -> ...
│   ├── iso -> ...
│   └── exports -> ...
├── v1.03.01/                             # Patch release officielle (parent RELEASE requis)
│   └── release.json
└── v1.04_beta001/                        # Pin beta isolé (exclu de latest, jamais promu)
    └── release.json
```

| Élément | Règle normative | Implémentation |
| :--- | :--- | :--- |
| Pointeur `data/pins/latest` | Tri semver strict sur 3-uplet `(major, minor, patch)` ; pointe **uniquement** sur un `RELEASE` officiel (`0` beta, `0` sentinel). | `tools/manage_pins.py`, `tools/mixins/manage_pins/mixin_pin_origin_index.py` |
| Symlinks relatifs confinés | Chaque lien DAG et `sentinels/<name>` est résolu et vérifié sous `data/` (rejet Fail-Fast de toute évasion). | `core/utils/dag/pin_resolver.py` |
| Index `data/pins/INDEX.md` | Reconstruit atomiquement à chaque `pin`/`unpin`/purge beta en `4` sections (`Latest`, `Official Releases`, `Beta Pins`, `Sentinels`) avec colonne `Origin` juste après `Mode`. | `tools/mixins/manage_pins/mixin_pin_origin_index.py` |

### 1.2 Regex canoniques & résolution `pin:` dans les DAGs
La résolution des références `pin:` est centralisée dans `core/utils/dag/pin_resolver.py`, `core/utils/dag/dag_run_paths.py` et `tools/mixins/toggle_aliases/mixin_parent_pin_resolver.py` :

| Constante / Syntaxe | Motif / Comportement | Exemple d'usage |
| :--- | :--- | :--- |
| `RELEASE_ID_RE` | `^v\d+\.\d{2}(?:\.\d{2})?$` (releases `vX.XX` et patchs `vX.XX.YY`) | `v1.03`, `v1.03.01` |
| `PATCH_RELEASE_ID_RE` | `^v\d+\.\d{2}\.\d{2}$` (identifie strictement une patch release) | `v1.03.01` |
| `BETA_ID_RE` | `^v\d+\.\d{2}(?:\.\d{2})?_beta\d{3}$` (branches beta isolées) | `v1.04_beta001`, `v1.03.01_beta001` |
| `pin:{release\|latest}/{dag}` | Résout le chemin physique du DAG cible (`overture_raw`, `overture`, `infra`, `iso`, `exports`) | `pin:latest/iso`, `pin:v1.03.01/exports` |
| `pin:sentinels/{name}` | Résout une sentinelle ISO épinglée sous `data/pins/sentinels/` | `pin:sentinels/brussels_ring2` |
| `pin:latest` (avec `dag_name`) | Résout le DAG courant sur `data/pins/latest` ; défaut `pin:latest/iso` dans `makefiles/04_dag_exports.mk` (`make exp-activate`) | `make exp-activate parent_iso=pin:latest/iso` |

### 1.3 Patch Releases `vX.XX.YY`, Provenance `5` DAGs & Garde Anti-Promotion
La gouvernance de création et de provenance repose sur `tools/manage_pins.py`, `tools/mixins/manage_pins/mixin_pin_provenance.py`, `tools/mixins/manage_pins/mixin_pin_backfill.py` et `tools/mixins/manage_pins/mixin_pin_origin_index.py` :

- **Bijection stricte Patch Release** : tout identifiant `vX.XX.YY` exige un couple cohérent `promotion_mode` <-> `origin_dag` ainsi qu'un `change_reason` non vide et un `parent` de mode `RELEASE` officiel (le chaînage patch-sur-patch `v1.03 -> v1.03.01 -> v1.03.02` est autorisé) :

| `origin` (`origin_dag`) | `promotion_mode` obligatoire | DAGs hérités du parent (`INH`) | DAGs régénérés obligatoires (`OWN`) |
| :--- | :--- | :--- | :--- |
| `exports` | `PATCH_EXPORTS` | `overture_raw`, `overture`, `infra`, `iso` | `exports` |
| `iso` | `PATCH_ISO` | `overture_raw`, `overture`, `infra` | `iso`, `exports` |
| `infra` | `PATCH_INFRA` | `overture_raw`, `overture` | `infra`, `iso`, `exports` |
| `overture` | `PATCH_OVERTURE` | `overture_raw` | `overture`, `infra`, `iso`, `exports` |

- **Cascade aval sans DAG amont inattendu** : toute fourniture d'un DAG situé en amont de `origin_dag` est rejetée en Fail-Fast ; les DAGs amont sont hérités (`INH`) depuis le parent officiel et les DAGs à partir de `origin_dag` jusqu'à `exports` sont obligatoirement fournis en propre (`OWN`).
- **Garde anti-promotion `beta -> release`** : aucune commande de promotion d'un pin beta vers un `RELEASE` officiel n'existe ; toute tentative d'utiliser un pin beta comme parent d'un `RELEASE` officiel ou de promouvoir une beta est refusée.
- **Validation Fail-Fast pré-écriture atomique** : avant toute écriture `.tmp.<pid>` + `os.replace`, `tools/manage_pins.py` vérifie la chaîne de provenance sur les `5` DAGs, contrôle le rapport de verdict via `validate_go_verdict_report()` (`0` token négatif à droite de `Verdict : GO`) et impose la certification commerciale `EXPORTS` (`CERTIFIED_COMMERCIAL` + Stage 40 `PASS`).

### 1.4 Surface CLI (`makefiles/00_helpers.mk`)
```bash
# Lister les pins (ASCII borné <= 4096 B par défaut ; full=1 pour Target & Lineage Chain)
make pins
make pins release=v1.03 full=1
make pins dag=iso beta=0 json=1

# Épingler une release officielle complète (5 DAGs + verdict GO)
make pin release=v1.03 parent=v1.02 \
  overture=OVERTURE_... infra=REV_... iso=ISO_... exports=EXP_... \
  verdict=data/batches/<BATCH_ID>/<STEP_DIR>/final_report.md

# Épingler une patch release vX.XX.YY (héritage amont INH + cascade aval OWN)
make pin release=v1.03.01 parent=v1.03 promotion_mode=PATCH_EXPORTS \
  origin=exports reason="svg basemap patch" exports=EXP_... \
  verdict=data/batches/<BATCH_ID>/<STEP_DIR>/final_report.md

# Épingler une branche beta ou une sentinelle ISO
make pin release=v1.04_beta001 parent=v1.03 mode=beta iso=ISO_...
make pin sentinel=sentinel_brussels_ring2 target=ISO_... force=1

# Options complémentaires supportées sur make pin :
# overture_raw=..., lot_id=..., batch_id=..., build_id=..., git_commit=..., data_dir=..., json=1

# Supprimer un pin (release, patch, beta ou sentinel) et reconstruire INDEX.md / latest
make unpin release=v1.04_beta001
make unpin sentinel=sentinel_brussels_ring2 data_dir=data json=1
```

---

## 2. Bundle Option A `make common-export`, Triangle Immuable SSOT & Politique Phase 4a/4b (`[TOOL-DEVEX-14]`, `[TOOL-DEVEX-17]`)

### 2.1 Architecture Option A & inventaire normatif (`14` fichiers + `common_manifest.json`)
L'outil `tools/export_common_release.py` (assemblant `tools/mixins/export_common_release/__init__.py`, `tools/mixins/export_common_release/mixin_common_release_guards.py` et `tools/mixins/export_common_release/mixin_common_release_writer.py`) produit un bundle atomique immuable sous `data/common/{release_id}_{b_rel}/` (schéma `common_release_v1`) pour les releases officielles `vX.XX` et les patch releases `vX.XX.YY`.

Le bundle contient exactement **`14` fichiers métiers + `common_manifest.json`** et **interdit strictement** tout fichier `.py`, `.pyc`, `.pyo` ou `.parquet` :

| Catégorie | Nb | Fichiers exacts copiés dans `data/common/{release_id}_{b_rel}/` |
| :--- | :---: | :--- |
| **CSV catalogue** | `4` | `commercial_territories_cfg.csv`, `commercial_portal_routing_cfg.csv`, `commercial_columns_cfg.csv`, `gtfs_sources_cfg.csv` |
| **Métadonnées exports** | `7` | `release_manifest.json`, `s3_upload_manifest.json`, `territory_boundaries.geojson`, `DATA_DICTIONARY.csv`, `PORTAL_OFFERS_AND_PRICING_MATRIX.md`, `PUBLISH_PLAYBOOK_DATARADE.md`, `MASTER_CATALOG_AND_PRICING_MATRIX.md` |
| **Fichiers légaux** | `3` | `ATTRIBUTION_AND_LICENSES.txt`, `DIRECT_B2B_EULA_TEMPLATE.md`, `PRIVACY_GDPR_STATEMENT.md` |
| **Manifeste scellé** | `1` | `common_manifest.json` (propage au top-level `origin_dag`, `change_reason`, `pins_ref.{own,inherited}` et `gtfs_operators_count` calculé dynamiquement) |

### 2.2 Publication SSOT garantie & Triangle Immuable
À chaque exécution réelle, `tools/export_common_release.py` garantit automatiquement la publication du snapshot SSOT correspondant via `PublishSsotTool.publish(build_id=b_rel, scope='full')` (`tools/publish_ssot.py`, CLI `make ssot-publish`), qui écrit `data/ssot/{b_rel}/` (`ssot_manifest.json`, mise à jour atomique de `data/ssot/INDEX.md`, **`0` symlink `active`**).

Il procède ensuite au **scellement additif** de `5` clés dans `data/pins/{release_id}/release.json` **sans jamais altérer `exports.build_id`** :
- `ssot_build_id`, `ssot_snapshot_rel`, `ssot_bundle_sha256` ;
- `common_export_rel`, `common_bundle_sha256`.

Ce scellement ferme le **triangle immuable** :
`data/pins/{release_id}/release.json` <-> `data/ssot/{b_rel}/` <-> `data/common/{release_id}_{b_rel}/`.

**Gardes Fail-Fast & idempotence** :
- Arbre Git strictement propre obligatoire hors `dry_run=1` ;
- Rejet immédiat des pins `BETA` et des exports `TEST_ONLY` ;
- Contrôle de bijection `PATCH_*`, conformité CRS `OGC:CRS84` stricte sur `territory_boundaries.geojson`, et détection de tout fichier intrus ou divergence SHA-256 ;
- Idempotence stricte : un rappel sur une cible déjà exportée et scellée retourne `already_exported` / `already_sealed` sans réécriture destructive.

```bash
# Prévisualiser l'export commun Option A (aucune écriture, arbre Git libre)
make common-export release=v1.03 dry_run=1

# Exécuter l'export atomique + publication SSOT + scellement release.json
make common-export release=v1.03 build_id=b739-lot319.2 json=1

# Opérations SSOT directes (publication, inventaire, vérification SHA-256)
make ssot-publish scope=full dry_run=1
make ssot-publish list=1
make ssot-publish verify=b739-lot319.2
```

### 2.3 Politique `release_closure_pin_clean_policy` (Phase 4a / Phase 4b)
Définie dans `config/agent_harness_contract.yaml` et appliquée par `docs/missions/025_plan_high_quasi_e2e_cold_release_cycle.md` :
- **Interdiction par défaut** : `make pin`, `make common-export` et `make datalake-clean apply=1` sont **interdits** dans les lots ordinaires et en `READ_ONLY_PLAN`.
- **Autorisation exclusive sur verdict `GO` de `025`** en **2 sous-lots `WRITE_COMMIT` ordonnés** :
  1. **Phase 4a** : `make pin` -> bump mineur coordonné des `5` fichiers de version -> validation QA `4/4 OK` -> commit final `{b_rel}` (`0` relance ETL).
  2. **Phase 4b** (`DEVEX_ONLY`, `COMMIT_SHA=NO_CHANGES`) : `make common-export` sur arbre Git propre -> `make datalake-clean` (dry-run obligatoire puis `apply=1 prune_metrics=1`, **sans** `keep_runs` ni `keep_infra_revs`) -> `make pins && make cockpit`.

---

## 3. Cockpit HTML Offline (`make cockpit`, `[TOOL-DEVEX-12]`)

### 3.1 Architecture fractale & contrat 100 % offline
`tools/datalake_cockpit.py` assemble **`13` micro-mixins orthogonaux** dans `tools/mixins/datalake_cockpit/` :

| Groupe | Micro-mixins (`tools/mixins/datalake_cockpit/`) | Responsabilité |
| :--- | :--- | :--- |
| **Scan & Indexation (7)** | `mixin_cockpit_store_scanner.py` (`CockpitStoreScannerMixin`), `mixin_cockpit_runs_indexer.py` (`CockpitRunsIndexerMixin`), `mixin_cockpit_coherence.py` (`CockpitCoherenceMixin`), `mixin_cockpit_release_pins.py` (`CockpitReleasePinsMixin`), `mixin_cockpit_e2e_indexer.py` (`CockpitE2eIndexerMixin`), `mixin_cockpit_e2e_ingestion.py` (`CockpitE2eIngestionMixin`), `mixin_cockpit_e2e_baseline.py` (`CockpitE2eBaselineMixin`) | Scan JSON `O(1)` (`0` `pq.read_metadata()`), matrice de cohérence `9` clés, indexation pins officiels & betas, ingestion `stage_metrics.parquet` (`16` col.) et prévisions `[metrics_forecast]` |
| **Rendu HTML/SVG (6)** | `mixin_cockpit_e2e_timeline.py` (`CockpitE2eTimelineMixin`), `mixin_cockpit_e2e_vertical_svg.py` (`CockpitE2eVerticalSvgMixin`), `mixin_cockpit_layout_assets.py` (`CockpitLayoutAssetsMixin`), `mixin_cockpit_link_helpers.py` (`CockpitLinkHelpersMixin`), `mixin_cockpit_overview_pages.py` (`CockpitOverviewPagesMixin`), `mixin_cockpit_detail_pages.py` (`CockpitDetailPagesMixin`) | Agrégés par `CockpitHtmlRenderer` : HTML5/CSS/JS Vanilla anglais 100 % offline (`0` `http(s)://`, `0` `file://`, `0` `xmlns=`), écriture atomique `.tmp.<pid>` |

### 3.2 Les `5` vues, la matrice `9` clés & la timeline E2E `25/25`
`make cockpit` génère **`5` vues principales** (`index.html`, `overture.html`, `infra.html`, `iso.html`, `e2e.html`) ainsi que les pages détail par run/dataset/révision (incluant la pilule `reproduce_e2e.sh`) :

- **Matrice de cohérence `9` clés (`CANONICAL_9_HASH_KEYS`)** : compare `overture_origins_hash`, `overture_targets_hash`, `routing_cfg_hash`, `osm_pbf_hash`, `osm_graph_hash`, `gtfs_bundle_hash`, `tiles_hash`, `valhalla_graph_hash` et `cache_res6_hash` -> verdicts **`ALIGNED`**, **`DRIFTED`** ou **`TRIANGLE_DRIFT`**.
- **Section `Official Pinned Releases` (`e2e.html`, `CockpitReleasePinsMixin`)** : tri semver 3-uplet décroissant, badges `OWN` / `INH` / `LATEST`, chip `origin:<dag>`, frise SVG verticale par release, branche repliable `<details class="beta-branch">` fermée par défaut, et exclusion explicite de `sentinels/`.
- **Timeline E2E `25/25`** : suit le profil de référence `benelux_border_corridor` (`2 682` tuiles) avec support `EXPORTS`, ingère `stage_metrics.parquet` (`16` col. dont `duckdb_spill_mb` et `app_chunks_mb`), complète les étapes manquantes en mode `FORECAST` via `[metrics_forecast]`, et classe chaque cycle en `TRUE_E2E_BASELINE` vs `INCREMENTAL_MILESTONE`.

### 3.3 Hook post-run `main.py` & commandes CLI
Un hook léger non-bloquant (`< 2 s`) dans `main.py` (`finally:` après `write_execution_summary_txt()`, sous garde hermétique pytest `not base_dir.is_absolute() and active_toi != 'test_toi'`) écrit `<run_dir>/reports/cockpit/index.html` et rafraîchit `data/cockpit/index.html` à la fin de chaque run réel.

```bash
# Reconstruire le cockpit complet dans data/cockpit/
make cockpit

# Cibler un répertoire de sortie, un run spécifique ou désactiver l'archivage
make cockpit out=data/cockpit run=ISO_... no_archive=1 json=1
```

---

## 4. Reproductibilité E2E (`make reproduce-script`, `[TOOL-DEVEX-13]`)

### 4.1 Moteur, `3` mixins & contrat d'exécution Bash
`tools/reproduce_script.py` orchestre `3` mixins dédiés :
- `tools/mixins/reproduce_script/mixin_reproduce_lineage.py` : reconstruction du lignage multi-DAG ;
- `tools/mixins/reproduce_script/mixin_reproduce_renderer.py` : génération atomique (`0o755`) du script Bash `set -euo pipefail` supportant `--dry-run` (défaut sécurisé), `--execute` et `--help` ;
- `tools/mixins/reproduce_script/mixin_reproduce_exports.py` (`ReproduceExportsMixin`) : chaînage **PHASE 4 EXPORTS**.

### 4.2 Les `2` modes (Forward Greenfield & Reverse Lineage) & chaînage `EXPORTS`

| Mode | Entrées clés | Mécanisme & résilience |
| :--- | :--- | :--- |
| **Forward Greenfield** | `toi=`, `dataset=`, `profile=`, `release=auto`, `drop=auto`, `fetch_overture=1`, `fetch_osm=1`, `fetch_gtfs=1` | Valide `resolve_toi_context(require_enabled=True)` et l'inclusion BBOX `dataset+halo >= toi+halo` ; résolveurs runtime `--resolve-release` et `--resolve-drop`. |
| **Reverse Lineage** | `run=`, `dag=` | Résilient aux runs parents purgés : inspecte `lineage_manifest.json`, `*_override.ini`/`settings.ini`, avec repli sur `overture_manifest.json`, `dataset_manifest.json`, `infra_manifest.json` et `REV_*.json`. |
| **Chaînage `EXPORTS` (Phase 4)** | `dag=exports` + `run=EXP_...` | Résout `parent_iso_run_id`, reconstruit `OVERTURE -> INFRA -> ISO` (`stages="0-100"`), puis émet **PHASE 4 EXPORTS** (`RUN_EXPORTS`, `EXPORTS_STAGES="10-40"`, `PARENT_ISO_RUN`, `make exp-activate && make exports`) avant **PHASE 5 Cockpit**. |

### 4.3 Slicing résumable, `[OPS-VALHALLA-MEM]` & hooks automatiques
Les scripts générés exposent des variables d'environnement de reprise granulaire et respectent strictement `[OPS-VALHALLA-MEM]` :
- **Slicing env** : `RUN_OVERTURE`, `RUN_INFRA_0_30`, `RUN_INFRA_40_55`, `RUN_INFRA_PROMOTE`, `RUN_ISO`, `RUN_EXPORTS`, `RUN_COCKPIT`, `INFRA_STAGES_40_55`.
- **Orchestration RAM Valhalla & promotions** : `make valhalla-stop` avant `OVERTURE` et `ISO`, `make valhalla-restart` avant `40-55` et avant `make infra-promote`, `make infra-check offline=1` avant promotion INFRA, et `make overture-diff` avant `make overture-promote sync_ini=0`.
- **Hooks automatiques** : `refresh_after_promote()` (après `make overture-promote` / `make infra-promote`), hook `main.py` (pour `overture`, `infra`, `iso`, `exports`), et exposition directe via la pilule `reproduce_e2e.sh` du Cockpit HTML.

```bash
# Mode Forward Greenfield (résolution dynamique release/drop)
make reproduce-script toi=brussels dataset=benelux_border_corridor release=auto drop=auto out=tmp/reproduce_brussels.sh

# Mode Reverse Lineage depuis un run ISO ou EXPORTS
make reproduce-script run=ISO_... dag=iso json=1
make reproduce-script run=EXP_... dag=exports

# Exécuter le script généré (dry-run par défaut, puis exécution ciblée)
./tmp/reproduce_brussels.sh --dry-run
RUN_OVERTURE=0 RUN_INFRA_0_30=0 RUN_INFRA_40_55=0 RUN_INFRA_PROMOTE=0 ./tmp/reproduce_brussels.sh --execute
```

---

## 5. Nettoyage Sécurisé du Datalake (`make datalake-clean`, `[TOOL-DEVEX-03]`, `[TOOL-DEVEX-14]`)

### 5.1 Architecture, verrouillage POSIX & confinement Fail-Fast
`tools/clean_datalake.py` combine `tools/mixins/clean_datalake/mixin_clean_whitelist.py` et `tools/mixins/clean_datalake/mixin_clean_scanner.py` :
- **Dry-run par défaut** (`--dry-run`) : aucune suppression tant que `apply=1` (`--apply`) n'est pas passé explicitement.
- **Verrous exclusifs & confinement** : en mode `--apply`, l'outil acquiert les verrous POSIX `overture_swap_lock` et `infra_swap_lock` et vérifie en Fail-Fast que chaque chemin supprimé est strictement confiné sous `data_dir`.

### 5.2 Whitelist V3-first, cascade `5` DAGs & garde `[BROKEN_PIN]`
La protection est calculée en priorité absolue par `collect_pinned_cascade_whitelist()` (maintenue **même lorsque `strict_active=1`**) :
- **Cascade complète `5` DAGs** : à partir de chaque pin officiel (`vX.XX` / `vX.XX.YY`) et de chaque sentinelle (`data/pins/sentinels/`), protège récursivement `exports -> iso -> overture / overture_raw / infra / cache / tiles / gtfs / drops / REV_*.json / producer_run_id`.
- **Répertoires statiques protégés (`static_protected`)** : `data/pins/`, `data/ssot/`, `data/common/`, `data/isfyou-builder/`.
- **Détection `WARN [BROKEN_PIN]`** : tout pin dont une cible est cassée lève un avertissement explicite et les compteurs `pinned_protected`, `broken_pins` et `beta_purgeable` sont exposés en sortie ASCII et JSON.

### 5.3 Catégories purgeables & surface CLI (`makefiles/00_helpers.mk`)

| Catégorie / Option | Effet exact | Précaution opératoire |
| :--- | :--- | :--- |
| `beta_pins` (`keep_betas=`) | Purge les répertoires `*_betaNNN` non listés dans `keep_betas=` et rafraîchit atomiquement `data/pins/INDEX.md` sur `apply=1`. | Vérifier `beta_purgeable` en dry-run avant d'appliquer. |
| `infra_valhalla_profile_cache` | Purge les sous-dossiers orphelins `valhalla_cache/*/profiles/*` non référencés par la whitelist active/épinglée. | Libère plusieurs Go sans invalider les tuiles actives. |
| Runs, révisions, archives & drops | `include_archives=1`, `purge_old_drops=1`, `strict_active=1`, `keep_runs=`, `keep_infra_revs=`. | En clôture Phase 4b (`025`), ne passer ni `keep_runs` ni `keep_infra_revs`. |
| `prune_metrics=1` | Appelle `prune_metrics_registry_to_disk_runs()` **hors verrous** après purge disque pour aligner le registre métriques. | Recommandé après chaque nettoyage `apply=1`. |

```bash
# 1. Prévisualisation systématique (dry-run par défaut)
make datalake-clean
make datalake-clean include_archives=1 purge_old_drops=1 prune_metrics=1 json=1

# 2. Nettoyage standard post-release (Phase 4b : sans keep_runs ni keep_infra_revs)
make datalake-clean apply=1 prune_metrics=1

# 3. Nettoyage ciblé avec préservation explicite d'une beta ou d'un run de travail
make datalake-clean apply=1 strict_active=1 prune_metrics=1 \
  keep_betas="v1.04_beta001" keep_runs="ISO_..." keep_infra_revs="REV_..."
```

---

## 6. Checklist Rapide de Fin de Cycle Release & Vérification QA

1. **Vérifier l'état des pins** : `make pins full=1` (`latest` sur la dernière release officielle, `0` `BROKEN_PIN`).
2. **Contrôler le bundle Option A & le snapshot SSOT** : `make common-export release=<vX.XX> dry_run=1` puis `make common-export release=<vX.XX>` sur arbre Git propre.
3. **Purger le datalake en sécurité** : `make datalake-clean` (inspection dry-run) -> `make datalake-clean apply=1 prune_metrics=1`.
4. **Rafraîchir l'observabilité & la reproductibilité** : `make pins && make cockpit` puis `make reproduce-script run=<EXP_ou_ISO>` (et contrôle via `./reproduce_e2e.sh --dry-run`).
5. **Valider la gouvernance dépôt** : `make check-q && make audit-workspace` (`4/4 OK`, `0 OVER`).
