# docs/guides/qa_and_exports/dag_exports_et_catalogue_datarade.md

# DAG EXPORTS (`4` Étapes `10..40`), Contrat Parquet `14` Tables, Catalogue Commercial 3-CSV & Kit Mono-Portail Datarade (`[REG-EXP-01]`..`[REG-EXP-04]`, `[TOOL-DEVEX-14]`/`[TOOL-DEVEX-15]`)

Ce guide appartient à la collection des **`30` guides techniques et métier (`docs/guides/{infra,theory,ssot_csv,pipeline_iso,qa_and_exports,devex_batch}/*.md`)** et documente l'architecture complète du 4e DAG souverain **`exports`** (`config/ini/exports_dag.ini`, `4` étapes `10..40`), le contrat GeoParquet commercial (`config/contracts/contract_exp_commercial_packs.yaml`, `14` tables), le catalogue déclaratif 3-CSV (`core/utils/config/exports_catalog_loader.py`), la matérialisation du kit mono-portail Datarade Stage 30 et le cycle de release (`vX.XX` / patch releases `vX.XX.YY` / `make common-export`). Pour la validation hors-ligne DooD Stage 40 (`geo-sandbox`, matrice des 5 portes et catalogue complet des codes d'erreur), consulter le guide dédié `docs/guides/qa_and_exports/geo_sandbox_test_guide.md`.

---

## 1. Topologie du DAG `exports` (`4` Étapes `10..40`) & Preflight (`[GLOBAL-ARC-52]`, `[GLOBAL-ARC-14]`)

Le DAG `exports` est enregistré dans `config/ini/global_dags.ini` (`[dags].registry = ["iso", "infra", "overture", "exports"]`, préfixe Time Capsule `EXP_*`, profil matériel `exports_aggressive` : `44GB` RAM globale, `16` workers CPU / `16` workers I/O, `2GB`/thread, `ROW_GROUP_SIZE = 100000`) et orchestre quatre étapes déclaratives dans `config/ini/exports_dag.ini` :

| `idx` | Identifiant (`id`) | Configuration INI | Logique & Exécuteur | Scripts SQL / Mixins & Responsabilité |
| :---: | :--- | :--- | :--- | :--- |
| **`10`** | `exp_build_canonical_packs` | `config/ini/exp_build_canonical_packs.ini` | `core/logic_exp_build_canonical_packs.py` / `executors/exec_exp_build_canonical_packs.py` | `core/sql/exp_build_canonical_packs/01_spine_qa_xborder.sql` & `core/sql/exp_build_canonical_packs/02_export_blocks.sql` : dérive l'épine dorsale QA autonome (`OK`, `ENCLAVE_BARRIER`, exclusion `QA_ROUTING_ORPHAN_*` / `QA_MISSING_ADMIN`), applique le découpage déclaratif par territoire `territory={slug}` et écrit les `10` packs canoniques scalaires (`0` WKB `res12`). |
| **`20`** | `exp_build_rollups_and_gis` | `config/ini/exp_build_rollups_and_gis.ini` | `core/logic_exp_build_rollups_and_gis.py` / `executors/exec_exp_build_rollups_and_gis.py` | `core/sql/exp_build_rollups_and_gis/01_rollup_res9_res8.sql` : agrège les packs Res 12 vers les roll-ups `H3 Res 9` et `H3 Res 8` scalaires et exporte les livrables SIG `OGC:CRS84` (GeoParquet `1.1.0`, GeoPackage `.gpkg` et `CSV.gz` UTF-8). |
| **`30`** | `exp_assemble_portal_kits_and_map` | `config/ini/exp_assemble_portal_kits_and_map.ini` | `core/logic_exp_assemble_portal_kits_and_map.py` / `executors/exec_exp_assemble_portal_kits_and_map.py` | `core/mixins/exp_assemble_portal_kits_and_map/` (`14` mixins) : matérialise le kit acheteur mono-portail Datarade plat `01..06` par hardlinks zéro-copie, compagnons `.txt` 1:1, manifestes S3/release, portail HTML `5` niveaux, `50` SQL DuckDB, `42` mini-cartes SVG `1200x560` et `15` SVGs `1600x900`. |
| **`40`** | `exp_validate_sandbox_and_publish` | `config/ini/exp_validate_sandbox_and_publish.ini` | `core/logic_exp_validate_sandbox_and_publish.py` / `executors/exec_exp_validate_sandbox_and_publish.py` | Orchestration DooD hors-ligne `geo-sandbox` (`--network none`), synchronisation atomique des `56 PNGs`, ré-indexation SHA-256 et garde-fou de certification commerciale (`docs/guides/qa_and_exports/geo_sandbox_test_guide.md`). |

### Preflight, Symétrie `EXP_*`, Baseline `COMMERCIAL` vs `TEST_ONLY` & Cloud Unique AWS S3
- **Preflight Fail-Fast (`core/utils/dag/exports_preflight_guard.py`)** : avant toute exécution Stage `10`, résout la capsule parente ISO via `parent_iso_run = pin:latest/iso` (ou `pin:vX.XX/iso` / `ISO_*` explicite), vérifie la présence des artefacts ISO/OVERTURE v3 requis et hérite automatiquement `(overture_release, overture_source_dataset, active_toi)` pour garantir la symétrie des identifiants `EXP_*` (`[dags.exports].run_id_fields = ["global.overture_release", "global.overture_source_dataset", "global.active_toi", "exp_build_canonical_packs.catalog_version"]`).
- **Baseline `COMMERCIAL` vs `TEST_ONLY`** : toute release commerciale Datarade provient obligatoirement d'un run parent ISO certifié sur le corridor **`benelux_fr_de`** (`release_mode = COMMERCIAL`). Les runs réduits (`brussels`, `uccle_churchill`, sentinelles `brussels_ring2_res6` / `westhoek_rural_ring1_res6`) sont confinés en **`TEST_ONLY`** et strictement interdits de promotion (`BLOCKED_TEST_ONLY`).
- **Cloud unique AWS S3 (`[TOOL-DEVEX-07]`)** : l'hébergement commercial unique est **`s3://isfyou-geo-etl-commercial-eu-central-1`** (`eu-central-1`, régions UE). Toute mutation AWS/S3 autonome par agent est strictement interdite ; la synchronisation client est réservée à l'opérateur humain après prévisualisation `--dryrun`, filtre obligatoire `--exclude "*.txt"` (exclusion des compagnons QA) et sans jamais passer `--delete`.

---

## 2. Contrat Parquet `config/contracts/contract_exp_commercial_packs.yaml` (`14` Tables)

Le contrat commercial SSOT verrouille **`14` tables** (`10` packs canoniques Stage 10 + `4` roll-ups Stage 20) en compression `ZSTD` (`ROW_GROUP_SIZE = 100000`) :

| Étape | Table (`contract_id`) | Nb Cols | Tri Spatial Z-Order (`[GLOBAL-ARC-50]`) | Géométrie / Format & Rôle Commercial |
| :---: | :--- | :---: | :--- | :--- |
| **`10`** | `pack_spine_res12` | **`21`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — clé H3 Res 12/9/8, centroïde `lat`/`lon`, admin, drapeaux frontaliers, scores de confiance et `qa_status_code`. |
| **`10`** | `pack_local_res12` | **`43`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — morphologie 3D/BOSA, voirie, canopée, distances nuisances et ratios barrière/calme. |
| **`10`** | `pack_magnets_res12_bool` | **`11`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — `7` drapeaux booléens d'accessibilité isochrone cœur (`education`, `grocery`, `healthcare`, `park`, `quarter_commercial`, `restaurant`, `highway_access`). |
| **`10`** | `pack_magnets_res12_pro` | **`26`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — densités POI, entropie, affluence marques et comptages isochrones `PRO`. |
| **`10`** | `pack_magnets_res12_ent` | **`31`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — superset `PRO` + `5` compteurs fins `ENTERPRISE` (`pharmacy`, `grocery_store`, `hospital`, `school`, `motorway_onramp`). |
| **`10`** | `pack_poles_hierarchy_res12` | **`38`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — scores de gravité `N1`/`N2`/`N3`, temps d'accès multimodaux aux pôles et ratios modaux. |
| **`10`** | `poles_hierarchy_ref` | **`16`** | `ORDER BY pole_id ASC` | Scalaire 1NF (`0` WKB) — référentiel compagnon des pôles NMS élus (halo `poles_halo_buffer_km = 15.0`, drapeau `is_external_halo_pole`). |
| **`10`** | `pack_gtfs_tt_res12_bool` | **`7`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — présence locale tram/bus et accessibilité piétonne `10m` aux transports en commun. |
| **`10`** | `pack_gtfs_tt_res12_mob` | **`36`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — offre GTFS (métro/tram/rail/bus, opérateurs/pays distincts), temps rail/route/EV et ratios TC/auto. |
| **`10`** | `pack_gtfs_tt_res12_full` | **`61`** | `ORDER BY h3_res12 ASC` | Scalaire 1NF (`0` WKB) — superset `mob` + `25` KPIs temps d'accès et dispersion (`park`, `supermarket`, `pharmacy`, `education`, `town_hall`, `hospital`). |
| **`20`** | `rollup_res9` | **`30`** | `ORDER BY h3_res9 ASC` | Scalaire 1NF — agrégat quartier `H3 Res 9` (~`175 m`), compteurs QA/frontière et médianes/moyennes clés. |
| **`20`** | `rollup_res8` | **`30`** | `ORDER BY h3_res8 ASC` | Scalaire 1NF — agrégat district `H3 Res 8` (~`460 m`, réservé aux portails/formats routant `res8`, exclu de Datarade). |
| **`20`** | `rollup_geo_res9` | **`31`** | `ORDER BY h3_res9 ASC` | GeoParquet `1.1.0` (`GEOMETRY('OGC:CRS84')`) + compagnons `.gpkg` (`OGC:CRS84`) & `.csv.gz` UTF-8. |
| **`20`** | `rollup_geo_res8` | **`31`** | `ORDER BY h3_res8 ASC` | GeoParquet `1.1.0` (`GEOMETRY('OGC:CRS84')`, routage conditionnel `required_formats`, exclu de Datarade). |

### Invariants de Filtrage QA, Typage, Chunking & Métadonnées (`[REG-EXP-01]`, `[REG-EXP-02]`)
- **Filtrage QA & Indicateurs Frontaliers** : les roll-ups Stage 20 ne retiennent que les cellules `qa_status_code IN ('OK', 'ENCLAVE_BARRIER')` et excluent systématiquement `QA_ROUTING_ORPHAN_*` et `QA_MISSING_ADMIN`, tout en exposant `is_border_hex`, `cell_coverage_ratio` et `is_partial_border_hex` (ainsi que `excluded_orphan_cells_cnt` et `enclave_barrier_cells_cnt`).
- **Typage Universel Strict (`INT32`/`INT64`) & `OGC:CRS84`** : seuls les types `{BIGINT, INTEGER, FLOAT, DOUBLE, BOOLEAN, VARCHAR}` (plus `GEOMETRY('OGC:CRS84')` exclusivement sur `rollup_geo_res9`/`rollup_geo_res8`) sont autorisés ; **`0`** type `UINT*`, `INT8`, `INT16` ou `SMALLINT`, **`0`** CRS banni et **`0`** WKB sur les tables `res12` ou `poles_hierarchy_ref`.
- **Chunking Z-Order & `KV_METADATA`** : au-delà de `chunk_threshold_mb = 500` MB, chaque pack Res 12 est découpé de manière déterministe en tranches ordonnées d'au plus `max_rows_per_file = 2 500 000` lignes (`part-000.parquet`...) ; chaque Parquet embarque obligatoirement les **`4` clés `KV_METADATA`** (`attribution`, `license`, `schema_version`, `catalog_version`).

---

## 3. Catalogue Déclaratif 3-CSV & Chargeur Souverain (`[REG-EXP-01]`)

Toute règle territoriale, de routage portail, de tarification et de visibilité de colonne est externalisée dans **`3` CSV SSOT** chargés et validés Fail-Fast par `core/utils/config/exports_catalog_loader.py` (`validate_commercial_exports_catalog()`, ré-exporté par `core/utils/utils_config.py`) :

| CSV SSOT (`config/csv/`) | Dimensions | Périmètre & Invariants Verrouillés (`0` Règle en Dur) |
| :--- | :---: | :--- |
| **`config/csv/commercial_territories_cfg.csv`** | **`10 × 12`** | Définit les `10` territoires (`territory={slug}`) nationaux, transfrontaliers et échantillons (`sample_brussels_uccle`, `sample_arlon_lux_border`), **`0` pack national `NL`/`DE`**, caveats frontaliers explicites (`49.30N` / `6.95E` / `51.80N`) et limite de couverture GTFS est `6.75E`. |
| **`config/csv/commercial_portal_routing_cfg.csv`** | **`29 × 18`** | Définit **`13` routes actives `datarade`** couvrant `8` territoires : **`3` `PUBLIC_LISTING`** (`19500` / `13900` / `9900 EUR / yr` : `dr_corridor_public`, `dr_be_public`, `dr_lu_cb_public`), **`8` `PRIVATE_OFFER`** couvrant les `6` verticales `V1..V6` (`EUR 6900..13900 / yr`), et **`2` `FREE_SAMPLE`** (`EUR 0 / yr` : `dr_sample_brussels_free`, `dr_sample_arlon_lux_border`). Les **`16` routes** `snowflake`, `databricks` et `carto` restent en réserve (`enabled=false`). Tarification annuelle stricte **`EUR ... / yr`** (`0` `/ purchase`), hiérarchie monotone **`Verticale < PRO_FULL < ENTERPRISE`**. |
| **`config/csv/commercial_columns_cfg.csv`** | **`200 × 16`** | Référentiel des colonnes commerciales réparties en **`5` blocs (`B1..B5`)**, avec `unit` et `description` obligatoires non vides, typage `public_dtype` strict, `tier_min`, `verticals`, `license_tag` et **`0` colonne interne bannie** (`ov_*`, `lineage_*`, `div_hash_id`, `sncb_rail`, `*_3812`). |

---

## 4. Kit Mono-Portail Datarade Stage 30 (`[REG-EXP-03]`)

L'étape 30 (`exp_assemble_portal_kits_and_map`) assemble un kit acheteur **100 % autonome** sous `release_vX.XX/datarade/` (ou `release_vX.XX.YY/datarade/`), en purgeant le staging partagé `release_vX.XX/data/` ainsi que les dossiers des portails en réserve (`snowflake`, `databricks`, `carto`) :

1. **Arborescence acheteur plate `01..06` & hardlinks zéro-copie (`DataradeFlatCatalogMixin`)** :
   - Chaque livrable est projeté sous `release_vX.XX/datarade/data/{public|private|free_sample}/{territory_slug}/{SKU_ID}/{prefix}_{01..06}_*` par **hardlinks POSIX zéro-copie** (repli copie `EXDEV`), sans aucun dossier technique `canonical/` ni `rollups/` et sans `rollup_res8`.
2. **Compagnons `.txt` 1:1 & Manifestes (`ParquetTxtAuditMixin`)** :
   - Chaque fichier de données reçoit un compagnon d'audit `.txt` 1:1 mis en cache par inode `(st_dev, st_ino)`.
   - `manifests/s3_upload_manifest.json` distingue strictement `artifact_role = "deliverable"` (`upload_to_client_s3 = true`) vs `artifact_role = "qa_companion_txt"` (`upload_to_client_s3 = false`), en cohérence avec `manifests/release_manifest.json` (`deliverable`, `qa_companion_txt`, `portal_kit_doc`).
3. **Livrables documentaires & matrices tarifaires** :
   - `docs/PUBLISH_PLAYBOOK_DATARADE.md`, `docs/DATA_DICTIONARY.csv` (`11` col. incluant `unit`/`description` + `31` col. `06_neighborhood_res9`, `0` nom interne `pack_*`), `docs/BUSINESS_USE_CASES_AND_SQL.md` (index `13` routes + `42` blocs vitrines), copie SSOT `docs/datarade_business_sql_templates.yaml`, `docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md` et `MASTER_CATALOG_AND_PRICING_MATRIX.md` à la racine de la release.
4. **Portail HTML autonome `5` niveaux, `50` SQL DuckDB & `15 + 42` SVGs -> `56 PNGs`** :
   - **`docs/portal/index.html`** (`DataradeHtmlPortalMixin` + `DataradeInteractiveMapMixin` / `docs/portal/interactive_map.js`) : navigation `5` niveaux à liens **100 % relatifs**, `0` zebra striping CSS, carte MapLibre interactive avec repli SVG statique hors-ligne.
   - **`50` requêtes SQL DuckDB** (`config/templates/exports/datarade_business_sql_templates.yaml`, `15 + 9` `quick_alternative_sql`), toutes multi-tables et exécutées hors-ligne en Stage 40.
   - **`42` mini-cartes SVG `1200x560`** (`DataradeSqlSvgMapsMixin` + `DataradeSqlBasemapMixin`, `docs/portal/assets/*.svg`) utilisant la géométrie `concave_hull` Option 2 (`CONCAVE_HULL_BUFFER_M = 300.0`, `0` trou) et un `<clipPath>` strict, complétées par **`15` SVGs `1600x900`** (`0 %` violet, `0` `paint-order`, cartes `05_map_*` en tuiles `H3 Res 6`).
   - L'étape 40 (`[REG-EXP-04]` / `[TOOL-DEVEX-15]`) valide et rastérise ces vecteurs en **`56 PNGs`** (`14 × 1600x900` + `42 × 1200x560`) ré-indexés en SHA-256 dans les manifestes.

---

## 5. Commandes CLI, Audit Parquet Meta, Patch Releases `vX.XX.YY` & `make common-export` (`[TOOL-DEVEX-14]`/`[TOOL-DEVEX-15]`)

### 5.1. Surface CLI Quotidienne (`makefiles/04_dag_exports.mk`)

```bash
# 1. Activer le DAG exports (défaut parent_run=pin:latest/iso) avec surcharge optionnelle catalog_version ou map_view
make exp-activate stages="10-40" parent_run=pin:latest/iso
make exp-activate stages="10-40" parent_run=pin:vX.XX/iso catalog_version=vX.XX.YY
make exp-activate stages="30-40" parent_run=pin:latest/iso map_view="dr_sample_brussels_free:sample_m1:4.34000,50.80500,4.38000,50.82500"

# 2. Exécuter le DAG complet ou rejouer uniquement Stage 30-40 (docs, SQL, SVGs, portail HTML + sandbox)
make exports
make exp-docs
make exp-docs parent_run=pin:vX.XX/iso catalog_version=vX.XX.YY

# 3. Construire / exécuter la validation hors-ligne geo-sandbox (détails : geo_sandbox_test_guide.md)
make sandbox-build
make sandbox-validate run=pin:latest/exports portals=datarade gates=all sample_only=1

# 4. Double garde WKB EXPORTS O(1) (nomenclature plate 01..06)
make audit-parquet-meta dag=exports fail_on_error=1
```

L'audit `make audit-parquet-meta dag=exports fail_on_error=1` (`tools/audit_parquet_meta.py`) applique la double garde WKB en $O(1)$ :
- **`QGIS_WKB_REQUIRED`** sur les roll-ups géographiques `*_06_neighborhood_res9` (GeoParquet `1.1.0` `OGC:CRS84`) ;
- **`SCALAR_WKB_FORBIDDEN`** sur tous les packs `*_res12*` et `*_04_urban_poles_ref` (`0` géométrie WKB résiduelle).

### 5.2. Cycle de Release `vX.XX`, Patch Releases `vX.XX.YY` & Export Bundle Option A (`make common-export`)

1. **Épinglage Git-like & Patch Releases `vX.XX.YY` (`tools/manage_pins.py`, `make pin` / `make pins`)** :
   - Chaque release officielle ou patch release est matérialisée de manière immuable sous `data/pins/{vX.XX|vX.XX.YY}/release.json` sur les **`5` DAGs** (`overture_raw`, `overture`, `infra`, `iso`, `exports`), avec mise à jour atomique de `data/pins/latest` selon le tri semver 3-uplet.
   - Les patch releases **`vX.XX.YY`** respectent une **bijection stricte `vX.XX.YY <-> PATCH_{EXPORTS,ISO,INFRA,OVERTURE}`** (parent `RELEASE` officiel requis, chaînage patch-sur-patch autorisé, héritage des DAGs amont inchangés, cascade aval obligatoire jusqu'à `exports` certifié `CERTIFIED_COMMERCIAL`) et tracent explicitement les métadonnées **`origin_dag`** et **`change_reason`** dans `release.json` (passées via `origin=` et `reason=` sur `make pin`).
2. **Export Bundle Option A & Scellement Additif (`tools/export_common_release.py`, `make common-export`)** :
   - Après commit propre du build de release `{b_rel}`, `make common-export` (compatible releases `vX.XX` et patch releases `vX.XX.YY`) :
     1. garantit la publication immuable du snapshot SSOT dans **`data/ssot/{b_rel}/`** (`tools/publish_ssot.py`),
     2. exporte atomiquement le bundle immuable Option A dans **`data/common/{release_id}_{b_rel}/`** (`common_manifest.json` + catalogue/métadonnées/juridique, `0` `.py`/`.parquet`, propagation `origin_dag`/`change_reason`),
     3. scelle additivement **`5` clés** dans `data/pins/{release_id}/release.json` (`ssot_build_id`, `ssot_snapshot_rel`, `ssot_bundle_sha256`, `common_export_rel`, `common_bundle_sha256`) sans altérer `exports.build_id` (idempotent et Fail-Fast sur arbre Git sale hors `dry_run=1`).
