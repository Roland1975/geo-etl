# docs/guides/infra/dag_overture_et_promotion_atomique.md

# DAG `OVERTURE` (`9` Étapes), Socle `overture_v3`, Garde Pré-Vol & Promotion Atomique (`[REG-DL-03]`)

Ce guide constitue le runbook opérationnel complet du **DAG `OVERTURE` (`9` étapes sur les `4` DAGs / `29` étapes : `9 OVERTURE + 9 INFRA + 7 ISO + 4 EXPORTS`, `config/ini/overture_dag.ini`, `[GLOBAL-ARC-52]`, `[REG-DL-03]`)** qui gouverne l'acquisition Bronze immuable (`overture_raw` sous `data/in/overture/<release>/`), la validation contractuelle, l'audit différentiel, la pré-compilation des couches dérivées en capsule isolée (`data/runs/overture/OVERTURE_*/derived/{divisions,profiles,morphology,routing}/`) et la promotion atomique révocable des releases **Overture Maps** consommées par `INFRA` et `ISO`. Tout rejeu de validation pipeline (`OVERTURE`/`INFRA`/`ISO`) s'appuie sur la **double sentinelle canonique** `brussels_ring2_res6` (`82` tuiles `H3 Res 6`) + `westhoek_rural_ring1_res6` (`60` tuiles `H3 Res 6`, `dataset=benelux_border_corridor`, `[TOOL-DEVEX-17]`).

---

## 1. Architecture `overture_v3` Hors Git & Résolution Dynamique `overture_release = active`

Contrairement aux versions antérieures où la release Overture était épinglée en dur dans `config/ini/global_routing_cube.ini`, le pipeline active par défaut **`overture_release = active`** (`[GLOBAL-CFG-1]`, `[REG-DL-03]`). À l'exécution, `resolve_active_overture_release(config)` (`core/utils/execution/exec_overture_locks.py`) résout dynamiquement ce mot-clé depuis `data/in/overture/manifests/overture_manifest.json` (`schema_version = "overture_v3"`) et vérifie la cohérence avec le symlink relatif `data/in/overture/active -> <release>`. Le `run_id` des capsules `ISO_*` reçoit toujours la release concrète résolue (ex. `ISO_<TS>_2026-11-18.0_benelux_border_corridor_benelux_fr_de`, jamais le littéral `"active"`).

### 1.1. Arborescence Disque Dissociée : `data/in/overture/` (`overture_raw`) vs Capsules `OVERTURE_*/derived/` (`overture_v3`)

La gouvernance `overture_v3` dissocie strictement le **stockage brut immuable (`overture_raw`)** sous `data/in/overture/<release>/` (`0` écriture `derived/` par les étapes `30..60`) des **couches dérivées isolées par capsule (`overture`)** sous `data/runs/overture/OVERTURE_<TS>_<release>_<dataset>/derived/` :

```text
data/in/overture/                                   # overture_raw : 100 % brut immuable (étapes 00..20 seules)
├── active -> <active_release>                      # Symlink relatif atomique (swappé sous LOCK_EX)
├── .overture_swap.lock                             # Verrou POSIX fcntl.flock (chaîné après infra_swap_lock)
├── .staging/                                       # Zone tampon isolée des téléchargements en cours
├── manifests/
│   ├── overture_manifest.json                      # Pointeur actif (schema_version="overture_v3", active_release, revision_id, datasets[ds].{derived_run_id,derived_dir})
│   ├── releases/
│   │   └── <release>.json                          # Inventaire consolidé de tous les datasets de la release
│   └── revisions/
│       └── OVERTURE_REV_<TS>_<release>.json        # Snapshot immuable de révision (bootstrap ou promotion) pour rollback O(1)
└── <release>/
    ├── release_manifest.json                       # Manifeste racine de traçabilité (release, build_id, git_commit, lot_id, batch_id, producer_action, datasets)
    └── <dataset>/
        ├── dataset_manifest.json                   # Manifeste Bronze immuable (build_id/git_commit, hash de schémas & contract_compatible ; 0 mutation sur promote)
        ├── overture_diff_report.json               # Rapport d'audit différentiel (mode, baseline, severity, promotion_eligible)
        └── raw_<theme>_<type>.parquet              # 15 Parquets Bronze natifs (8 actifs + 7 passifs)

data/runs/overture/OVERTURE_<TS>_<release>_<dataset>/
├── lineage_manifest.json                           # Traçabilité capsule OVERTURE (overture_run_id propagé aux capsules aval)
└── derived/                                        # Couches pré-compilées overture_v3 (signées SHA-256, hardlinks zéro-copie en rejeu partiel)
    ├── divisions/                                  # OVERTURE 30 (L1..L5, country_envelopes, division_h3_res9_bridge)
    ├── profiles/                                   # OVERTURE 40 (6 Parquets + 4 CSV dérivés + profiles_manifest.json)
    ├── morphology/                                 # OVERTURE 48 & 50 (road_network, 3D BOSA, snapping, nuisances, canopy)
    └── routing/                                    # OVERTURE 58 & 60 (ov_origins_res11, map, cibles 0D/1D/2D, N3 masses)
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

## 2. Les `9` Étapes du DAG `OVERTURE` (`config/ini/overture_dag.ini`, Socle `overture_v3`)

Le DAG `OVERTURE` (capsules Time Capsule partitionnées sous `data/runs/overture/OVERTURE_<datetime>_<release>_<dataset>/`, exécuté avec Dual-Valhalla arrêté `[OPS-VALHALLA-MEM]`) découple strictement la **`candidate_release`** (`config/ini/overture_fetch_raw.ini`) de l'**`active_release`** en production et isole l'ensemble des sorties dérivées des étapes `30..60` dans `<run_dir>/derived/` (`0` écriture dans `data/in/overture/`) : tant que `make overture-promote` n'a pas été exécuté, aucune exécution `ISO` n'est impactée.

| `idx` | Identifiant (`id`) | Logique & Exécuteur | Responsabilité Souveraine |
| :---: | :--- | :--- | :--- |
| `00` | `overture_fetch_raw` | `core/logic_overture_fetch_raw.py` / `executors/exec_overture_fetch_raw.py` | Télécharge dans `.staging/` les `15` schémas Overture (ou `8` actifs si `lean_mode = True`) sur `compute_halo_bbox(...)`, audite en $O(1)$ via PyArrow (`SNAPPY`/`NONE`/`ZSTD`), bascule sous `overture_swap_lock(exclusive=True)`, écrit `dataset_manifest.json` (`overture_v1..v3`, `build_id`/`git_commit`) et fusionne atomiquement `<release>/release_manifest.json` avec traçabilité Fail-Fast (`build_id`/`git_commit`, `0` vide/`"unknown"`). |
| `10` | `overture_validate_contracts` | `core/logic_overture_validate_contracts.py` / `executors/exec_overture_validate_contracts.py` | Vérifie en $O(1)$ les `8` actifs / `7` passifs, contrôle la BBOX effective (`bbox_tolerance_deg = 0.02°`), et exécute un **dry-probe SQL strict `LIMIT 0`** contre les contrats `config/contracts/ingest_overture_transit/`. |
| `20` | `overture_diff_and_audit` | `core/logic_overture_diff_and_audit.py` / `executors/exec_overture_diff_and_audit.py` | Compare le candidat à la baseline (`active_release` ou `baseline_release_override`) : diff de schéma Arrow $O(1)$, deltas volume/BBOX/nulls, sévérité globale (`INFO`/`WARN`/`BREAKING`) et persistance de `overture_diff_report.json`. |
| `30` | `overture_build_division_store` | `core/logic_overture_build_division_store.py` / `executors/exec_overture_build_division_store.py` | Compile les contours administratifs multi-pays `L1..L5`, `country_envelopes.parquet` et le pont plat `1NF` `division_h3_res9_bridge.parquet` sous `<run_dir>/derived/divisions/` (`divisions_manifest.json`). |
| `40` | `overture_profile_territory_rules` | `core/logic_overture_profile_territory_rules.py` / `executors/exec_overture_profile_territory_rules.py` | Profile en streaming (`<= 4 GB` RAM) adresses/unités, résidus Top-K, 3D + `building_part` (Arbitrage `4A`), `poi_brand_catalog_full` (`13` cols, `0 HAVING`), `poi_brand_chains` (`9` cols), qualité Places et `4` CSV dérivés sous `<run_dir>/derived/profiles/` (`profiles_manifest.json` SHA-256). |
| `48` | `overture_build_road_network` | `core/logic_overture_build_road_network.py` / `executors/exec_overture_build_road_network.py` | Construit `ov_road_topology_res12`, `ov_road_magnets_res12`, `ov_division_lookup` et `ov_highway_access_targets` sous `<run_dir>/derived/morphology/`. |
| `50` | `overture_build_morphology_store` | `core/logic_overture_build_morphology_store.py` / `executors/exec_overture_build_morphology_store.py` | Exécute en `3` phases `2a/2b/2c` (`96 GB`, `overture_aggressive`, `morphology_memory_limit_gb = 96`, Valhalla OFF, `DROP` + flush) le snapping façades/3D BOSA (`ov_building_3d_bosa_res12`, `ov_super_magnet_features`, `ov_magnet_bosa_stats_res12`), les nuisances Overture (`ov_magnet_nuisances_res12`) et la canopée (`ov_road_canopy_res9`) sous `<run_dir>/derived/morphology/`. |
| `58` | `overture_build_habitable_origins` | `core/logic_overture_build_habitable_origins.py` / `executors/exec_overture_build_habitable_origins.py` | Compresse les aimants `Res 12` en ancres routières habitables `ov_origins_res11` (`16` cols) et carte d'offsets euclidiens `ov_origin_res12_to_res11_map` (`11` cols) sous `<run_dir>/derived/routing/`. |
| `60` | `overture_build_routing_targets` | `core/logic_overture_build_routing_targets.py` / `executors/exec_overture_build_routing_targets.py` | Génère les cibles `0D` Overture (`targets_0d_overture_res11`), `1D` (`ov_targets_1d_line_res11`), `2D` (`ov_targets_2d_single_street`, `ov_targets_2d_multi_street`), pôles NMS Overture et masses `overture_n3_cell_masses_res9` sous `<run_dir>/derived/routing/`. |

### Fallback Persistant (`00..20` seuls) & Matérialisation Hardlinks Zéro-Copie (`30..60`)
Seules les étapes Bronze **`00..20`** (`config/ini/overture_fetch_raw.ini`, `overture_validate_contracts.ini`, `overture_diff_and_audit.ini`) déclarent :
```ini
persistent_fallback_dir = "{global.overture_base_dir}/{overture_fetch_raw.candidate_release}/{overture_fetch_raw.candidate_dataset}"
```
Ce mécanisme permet d'activer uniquement `stages="10,20"` (`make overture-activate stages="10,20" release=2026-11-18.0 dataset=brussels skip_schema_check=1 && make overture`) pour revalider et auditer un dataset brut déjà présent sur disque **sans aucun appel réseau** (`0` re-téléchargement).
À l'inverse, `persistent_fallback_dir` est **retiré des étapes dérivées `30..60`** : chaque exécution `30..60` isole ses sorties dans `<run_dir>/derived/{divisions,profiles,morphology,routing}/` (`0` écriture dans `data/in/overture/`) et, en rejeu partiel (ex. `stages="50-60"`), `StageFallbackResolverMixin` (`tools/mixins/toggle_aliases/mixin_stage_resolver.py`) + `materialize_derived_hardlinks()` (`core/utils/dag/dag_overture_derived.py`) complètent la nouvelle capsule par hardlinks zéro-copie (`os.link`, repli `shutil.copy2` sur `EXDEV`) depuis la capsule amont résolue.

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
2. **Garde Pré-Vol Fail-Fast & Résolution Capsule `derived/` (`core/utils/dag/dag_overture_derived.py`, `overture_preflight_guard.py` & `overture_v3_guard.py`)** :
   - `resolve_overture_derived_root()` (`core/utils/dag/dag_overture_derived.py`, complété par `find_latest_overture_derived_run()` et `materialize_derived_hardlinks()`) résout en priorité `data/runs/overture/<derived_run_id>/derived/` à partir de `overture_manifest.json` (`datasets[ds].derived_run_id`), lève une erreur Fail-Fast si `derived_run_id` est déclaré mais absent sur disque, et n'autorise un repli lecture seule vers l'ancien chemin `data/in/overture/<release>/<dataset>/derived/` qu'avec un `WARNING` transitoire lorsque `derived_run_id` n'est pas encore renseigné. L'identifiant `overture_run_id` est propagé dans `lineage_manifest.json` des capsules aval (`INFRA`, `ISO`, `EXPORTS`).
   - `verify_overture_preflight(config, active_stages)` valide : la présence et le contrat `schema_version` (`"overture_v2"` / `"overture_v3"`) de `overture_manifest.json`, la cohérence du symlink `data/in/overture/active`, la présence des Parquets bruts et, via `verify_overture_v3_preflight_artifacts()` (`core/utils/dag/overture_v3_guard.py`), l'intégrité SHA-256, WKB et empreintes 16-hex de l'ensemble des couches dérivées `derived/{divisions,profiles,morphology,routing}/` (incluant `poi_brand_catalog_full.parquet`).
   - En cas d'anomalie, le pipeline s'interrompt immédiatement avant toute ouverture DuckDB avec une exception taguée `[GLOBAL-ARC-14] [REG-DL-03]`. En `ISO 15` (`executors/exec_enrich_gtfs_layer_res12.py`), tout artefact amont manquant lève également un `FileNotFoundError` Fail-Fast (zéro contournement silencieux).
3. **Traçabilité racine `release_manifest.json` & Pins `overture` (`[REG-DL-03]`, `[TOOL-DEVEX-14]`, `[GLOBAL-ARC-27]`)** :
   - **Émission atomique par les `4` producteurs** : `<release>/release_manifest.json` est émis/fusionné atomiquement sous `overture_swap_lock(exclusive=True)` par `core/logic_overture_fetch_raw.py` (`core/mixins/overture_fetch_raw/mixin_overture_downloader.py`), `tools/mixins/overture_admin/mixin_overture_bootstrap.py` (`bootstrap`), et `tools/mixins/overture_admin/mixin_overture_lifecycle.py` (`promote` et `rollback`).
   - **Ordre de lecture de `tools/manage_pins.py`** (`tools/mixins/manage_pins/mixin_pin_provenance.py`, `tools/mixins/manage_pins/mixin_pin_origin_index.py`, `tools/mixins/manage_pins/mixin_pin_backfill.py`) : résolution stricte sur les `5` DAGs (`overture_raw` : `release_manifest.json` -> `manifests/releases/<release>.json` -> `*/dataset_manifest.json` unanime ; `overture` : `lineage_manifest.json` capsule `OVERTURE_*` prioritaire).
   - **Validation Fail-Fast & release atomique `release_pin_v1`** : rejet de toute valeur vide, `"unknown"` ou substitut nul (`external_raw`, `n/a`, `none`, `null`, `-`) sur les `5` DAGs exécuté **avant** toute création de dossier ou symlink (`0` `_meta/`), avec journalisation dans `data/pins/{release}/release.json` et `data/pins/INDEX.md` via `make pin` / `make unpin` / `make pins`.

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

# 4. Promotion atomique (swap symlink 'active' + overture_manifest.json [datasets[ds].derived_run_id/derived_dir sans muter dataset_manifest.json] + snapshot OVERTURE_REV_*)
# Bonne pratique multi-datasets : omettre dataset= afin de préserver l'ensemble des datasets existants dans overture_manifest.json ; passer run=OVERTURE_* pour pointer explicitement la capsule dérivée !
make overture-promote release=2026-11-18.0 [dataset=...] [run=OVERTURE_*] [force_warn=1] [sync_ini=0]

# 5. Rollback O(1) vers la révision précédente ou une révision explicite
make overture-rollback [rev=OVERTURE_REV_20261125T185722_2026-10-21.0] [sync_ini=1]

# 6. Épinglage Git-like des releases & inventaire des pins ([TOOL-DEVEX-14])
make pins
make pins full=1
make unpin release=vX.XX_beta001
```

> **Double enveloppe halo & garde-fou symétrique `[TOOL-DEVEX-05]`** : un dataset transfrontalier téléchargé via `overture_fetch_raw` (`core/logic_overture_fetch_raw.py`) inclut nativement son `halo_buffer_km` (`compute_halo_bbox`). En cohérence, `make iso-activate` (`tools/mixins/toggle_aliases/mixin_cli_actions.py`) valide `compute_halo_bbox(toi_bbox, toi_halo_km) <= compute_halo_bbox(dataset_bbox, ds_halo_km)`, autorisant directement `dataset=arlon_luxembourg` pour `toi=arlon_luxembourg` tout en rejetant les datasets trop étroits. Voir [Activation Multi-Pays Transfrontalière](docs/guides/infra/activation_multi_pays_transfrontaliere.md).

### Dépréciation de `make fetch-overture` & Rôle de `make audit-overture` (`[TOOL-DEVEX-03]`)
- **`make fetch-overture`** (`tools/fetch_overture.py`) est conservé comme **wrapper de compatibilité déprécié** qui délègue directement le téléchargement en staging atomique à `OvertureFetchRawLogic` (`core/logic_overture_fetch_raw.py`). Pour tout nouveau téléchargement gouverné, privilégier `make overture-activate stages="0-20" ... && make overture`.
- **`make audit-overture`** (`tools/audit_overture.py`) reste l'auditeur vertical ASCII détaillé (`audit_schema_overture_<dataset>.txt` + `audit_samples_overture_<dataset>.txt`, `[TOOL-AUDIT-00]`) pour l'inspection fine des colonnes et échantillons hydratés d'un dataset brut ; il résout désormais automatiquement `overture_release = active` via `resolve_active_overture_release(config)` lorsqu'aucun `release=` n'est forcé.
