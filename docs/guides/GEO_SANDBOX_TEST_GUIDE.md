# docs/guides/GEO_SANDBOX_TEST_GUIDE.md

# Guide Opérationnel & Référence QA — Validation Hors-Ligne `geo-sandbox` (`[REG-EXP-04]` / `[TOOL-DEVEX-15]`)

Ce guide documente de manière exhaustive l'architecture, les commandes reproductibles, la matrice des portes (`datarade` actif par défaut + `_internal_qa`, et support `snowflake`, `databricks`, `carto` sur override `--portals`), le schéma de `sandbox_validation_report.json`, le catalogue des codes d'erreur `[REG-EXP-04]` (incluant la validation `DATA_DICTIONARY.csv` enrichi `11` col. `unit`/`description` + `31` col. `06_neighborhood_res9` + `0` `pack_*` et la porte **`flat_portal`** `41` SQL multi-tables incl. `quick_alternative_sql` / `33` mini-cartes SVG `1200x560` épurées), le débogage isolé, les codes de sortie CI et la vérification visuelle/programmatique des **`15` SVGs / `14` PNGs** produits par le DAG `exports`.

Références normatives : `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`, `AGENTS.md`, `docs/ssot/yaml/specs/reg/REG_EXP_04.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_15.yaml`.

---

## 1. Architecture & Isolation Hors-Ligne (`geo-sandbox`)

Le conteneur compagnon `geo-sandbox` valide les releases commerciales (`release_v1.0`) dans un environnement éphémère **100 % hors-ligne** et **0 MB RAM au repos** (isolé du conteneur de production `geo-etl`).

| Composant | Fichier SSOT | Rôle & Spécifications Verrouillées |
| :--- | :--- | :--- |
| **Image Docker** | `Dockerfile.sandbox` | Base `python:3.11-slim-bookworm`, OpenJDK 17 (`openjdk-17-jre-headless`), stack rasterisation `libcairo2` + Pango + `librsvg2-bin` + polices DejaVu/Liberation, utilisateur non-root `1000:1000` (`sandbox`), JARs Delta/Spark pré-chargés dans `/opt/spark-jars/` et cache Ivy `/opt/spark-ivy/` avec `/opt/spark-conf/spark-defaults.conf` pour exécution `--network none`. |
| **Dépendances Python** | `requirements-sandbox.txt` | Épinglage strict `100 % ==` : `pyspark==3.5.3`, `delta-spark==3.2.1`, `pyiceberg[pyarrow]==0.8.1`, `sqlglot==25.29.0`, `duckdb==1.5.6`, `pyarrow==18.1.0`, `geopandas==1.2.0`, `pyogrio==0.13.0`, `pyproj==3.7.0`, `nbconvert==7.16.4`, `cairosvg==2.7.1`, `Pillow==11.0.0`. |
| **Service Compose** | `docker-compose.yml` | Service `geo-sandbox` (`image: geo-etl-sandbox:latest`) sous `profiles: [sandbox]` (`0 MB` au repos sans `--profile sandbox`), `user: "1000:1000"`, `mem_limit: 8g`, `cpus: 8`, `network_mode: "none"`. |
| **Orchestrateur DooD Stage 40** | `core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_docker.py` | Résout les chemins hôte via `HOST_PWD` (`resolve_dood_host_path()`), inspecte le digest local `geo-etl-sandbox:latest` (Fail-Fast si absent), lance `docker run --rm --network none --hostname localhost --user 1000:1000 --memory 8g --cpus 8` avec montages `:ro` stricts sur `/app`, `/app/data/runs`, `/app/data/pins` et montage `:rw` confiné exclusivement à `/sandbox_out`. |
| **Validateur CLI Fractal** | `tools/sandbox_validator.py` | Point d'entrée `ENTRYPOINT ["python3", "-m", "tools.sandbox_validator"]` assemblant `SandboxBusinessSqlMixin`, `SandboxFlatPortalMixin`, `SandboxPortalOrchestratorMixin`, `SandboxGisAssetsMixin` et `SandboxLakehouseSqlMixin` (`tools/mixins/sandbox_validator/mixin_sandbox_business_sql.py`, `mixin_sandbox_flat_portal.py`, `mixin_sandbox_portal_orchestrator.py`, `mixin_sandbox_lakehouse_sql.py`, `mixin_sandbox_gis_assets.py`). |
| **Surface CLI & Sync Stage 40** | `core/mixins/exp_validate_sandbox_and_publish/mixin_exp_sandbox_commands.py` | Construit `command_inventory` (5 commandes), porte le CLI propre de `make sandbox-validate` (défaut `portals=datarade`, complémentaire de `make exp-docs` qui rejoue `stages="30-40"` de façon incrémentale, zéro one-liner dans `makefiles/04_dag_exports.mk`) et ré-indexe atomiquement les empreintes SHA-256 des `14` PNGs et `data_files_count` (`0` `shared_data_files_count`, préservant `artifact_role`) dans les `2` `release_manifest.json` (racine + `datarade`). |

---

## 2. Inventaire des 5 Commandes Reproductibles (`command_inventory`)

Chaque exécution de Stage 40 (`exp_validate_sandbox_and_publish`), de `make sandbox-validate` et de `tools/sandbox_validator.py` émet et persiste dans `sandbox_validation_report.json` (clé `command_inventory`) les **5 commandes exactes** permettant de rejouer le contrôle à l'identique :

| Clé `command_inventory` | Niveau d'Exécution | Forme Canonique |
| :--- | :--- | :--- |
| `make_sandbox_build` | Construction image Docker | `make sandbox-build` |
| `make_sandbox_validate` | Wrapper Makefile DooD (`makefiles/04_dag_exports.mk`) | `make sandbox-validate run=<EXP_*\|pin:alias> portals=datarade gates=all sample_only=1 timeout=180` |
| `docker_compose_cmd` | Exécution directe Docker Compose (`--profile sandbox`) | `docker compose --profile sandbox run --rm --network none --user 1000:1000 geo-sandbox --release-dir <dir> --out-dir /sandbox_out --report-path /sandbox_out/sandbox_validation_report.json --portals datarade --gates all --sample-only --notebook-timeout-sec 180` |
| `docker_run_cmd` | Commande DooD exacte exécutée par Stage 40 | `docker run --rm --network none --hostname localhost --user 1000:1000 --memory 8g --cpus 8 -e HOME=/tmp -e PYTHONPATH=/app -e SPARK_LOCAL_IP=127.0.0.1 -e SPARK_DRIVER_MEMORY=4g -v <HOST_PWD>:/app:ro -v <HOST_RUNS>:/app/data/runs:ro -v <HOST_PINS>:/app/data/pins:ro -v <HOST_OUT>:/sandbox_out:rw geo-etl-sandbox:latest ...` |
| `validator_cli_cmd` | Invocation directe du module Python (dans le conteneur ou hôte) | `python3 -m tools.sandbox_validator --release-dir <dir> --out-dir <out_dir> --portals datarade --gates all --sample-only --notebook-timeout-sec 180` |

### Arguments CLI de `tools/sandbox_validator.py`

| Argument CLI | Défaut | Description |
| :--- | :--- | :--- |
| `--release-dir` | *(requis)* | Répertoire `release_vX.Y` à valider (monté `:ro` dans le conteneur). |
| `--out-dir` | *(requis)* | Répertoire de sortie writable (`/sandbox_out`) accueillant `{portal}/`, `_internal_qa/` et `sandbox_validation_report.json`. |
| `--report-path` | `<out-dir>/sandbox_validation_report.json` | Chemin explicite du rapport JSON atomique. |
| `--portals` | `datarade` | Liste CSV de portails : `datarade` (défaut actif), `all` (override multi-portails) ou sous-ensemble de `snowflake,datarade,databricks,carto`. |
| `--gates` | `all` | Liste CSV de portes : `all`, `1` (expansé en `1a,1b`), `1a`, `1b`, `2`, `3`, `4`, `5`. |
| `--sample-only` | `False` | Restreint le round-trip PySpark/Delta (Porte `1b`) aux territoires `territory=sample_*` pour tenir dans `8g` RAM, tout en conservant `100 %` des contrôles Arrow/Iceberg/SQL/GIS/SVG. |
| `--skip-spark` | `False` | Ignore la Porte `1b` (`SKIPPED`, raison `--skip-spark`) pour smoke-tests rapides hors JVM/Spark. |
| `--notebook-timeout-sec` | `180` | Timeout par notebook pour `jupyter nbconvert --execute` (Porte `3`). |
| `--json` | `False` | Émet le rapport JSON complet sur `stdout` au lieu du résumé synthétique. |

### Variables Makefile de `make sandbox-validate` (`makefiles/04_dag_exports.mk`)

| Variable `make` | Correspondance CLI / INI (`config/ini/exp_validate_sandbox_and_publish.ini`) | Exemple |
| :--- | :--- | :--- |
| `run=` | Capsule `EXP_*` ou `pin:<alias>` résolue via `resolve_run_dir()` | `run=pin:commercial_v1_0` |
| `release_dir=` | Chemin direct alternatif à `run=` (recommandé : `run=pin:commercial_v1_0`) | `release_dir=data/runs/exports/<EXP_RUN_ID>/release_v1.0` |
| `portals=` | Surcharge `exp_validate_sandbox_and_publish.sandbox_portals` (`datarade`) | `portals=datarade` *(ou `portals=all`)* |
| `gates=` | Surcharge `exp_validate_sandbox_and_publish.sandbox_gates` (`all`) | `gates=1a,2,5` |
| `sample_only=` | Surcharge `exp_validate_sandbox_and_publish.sandbox_sample_only` (`1`/`0`) | `sample_only=1` |
| `out_dir=` | Surcharge `<run_dir>/40_exp_validate_sandbox_and_publish/validation_out` | `out_dir=tmp/sandbox_dbg` |
| `timeout=` | Surcharge `exp_validate_sandbox_and_publish.sandbox_notebook_timeout_sec` (`180`) | `timeout=300` |

---

## 3. Matrice des Portes par Portail (`snowflake`, `datarade`, `databricks`, `carto`) & `_internal_qa`

La validation est exécutée séquentiellement sur chaque portail demandé dans `PORTAL_ORDER`, puis sur la suite interne `_internal_qa` (artefacts opérateur racine).

| Porte | `snowflake` | `datarade` | `databricks` | `carto` | `_internal_qa` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`hygiene`** | **ACTIF** — 14 fichiers requis (incl. `docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md`), 3 gardes autonomes (`external_data_ref`, `missing_autonomous_data_dir`, `forbidden_shared_data_dir`), étanchéité inter-portails, 0 `executive_demo.ipynb`, 0 `rollup_res8` non routé, 0 colonne interne bannie (`DATA_DICTIONARY.csv`), 0 `uccle_churchill` en `COMMERCIAL`, 0 CRS legacy banni, 0 `05a_`/`05b_`/`05c_` (`legacy_05_asset`), présence `05_map_samples.svg` + `05_map_{territory_slug}.svg` (`missing_territory_map`), `ET.fromstring()` + `>= 4` `<text>` + 0 `paint-order` (`svg_banned_paint_order`) sur 100 % des SVGs. | **ACTIF *(défaut)*** — `15` fichiers requis (`PORTAL_REQUIRED_KIT_FILES["datarade"]` incl. `docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md`, `docs/BUSINESS_USE_CASES_AND_SQL.md`, `manifests/s3_upload_manifest.json`, `docs/portal/index.html`, `docs/portal/style.css`), validation schéma `DATA_DICTIONARY.csv` (`11` col. incl. `unit`/`description`, `31` col. `06_neighborhood_res9`, `0` nom `pack_*`, documentation `poles_hierarchy_ref` `16` col. : `missing_dict_columns`, `empty_dict_unit_or_desc`, `internal_pack_sku_in_dict`, `incomplete_res9_dictionary`), 0 `datarade/sql/`, 0 `datarade/notebooks/`, 0 `rollup_res8` non routé, mêmes gardes autonomes/étanchéité/dictionnaire/CRS/XML/`<text>`/`05_map_*`/0 `paint-order`. | **ACTIF** — 14 fichiers requis (incl. `docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md` & `manifests/delta_sharing_config.json`), 0 `rollup_res8` non routé, mêmes gardes autonomes/étanchéité/dictionnaire/CRS/XML/`<text>`/`05_map_*`/0 `paint-order`. | **ACTIF** — 12 fichiers requis (incl. `docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md`), 0 `carto/notebooks/`, `rollup_res8` autorisé ssi `required_formats` (`geoparquet_res8`), mêmes gardes autonomes/étanchéité/dictionnaire/CRS/XML/`<text>`/`05_map_*`/0 `paint-order`. | **ACTIF** — Contrôle `manifests/release_manifest.json` et `reports/commercial_lots_map.svg` (0 CRS legacy banni, 0 `uccle_churchill` en `COMMERCIAL`, XML `ET.fromstring()` + `>= 4` `<text>`). |
| **`flat_portal`** *(Arborescence plate `01..06`, `.txt`, S3, Portail HTML, Split MD/SVGs & DuckDB B2B)* | *N/A* | **ACTIF *(défaut)*** — `SandboxFlatPortalMixin` + `SandboxBusinessSqlMixin` : `0` portail inactif (`snowflake`/`databricks`/`carto`), `0` `canonical/`/`rollups/`, conformité stricte `{public\|private\|free_sample}/{territory_slug}/{SKU_ID}/{prefix}_{01..06}_*`, parité `.txt` compagnon 1:1, `manifests/s3_upload_manifest.json` (`artifact_role`: `deliverable` `upload_to_client_s3=true` vs `qa_companion_txt` `upload_to_client_s3=false`), cohérence `artifact_role` dans `release_manifest.json`, `0` zebra CSS, contrôle hygiène hors-ligne `docs/portal/interactive_map.js` (`0` CRS banni, `0` violet, `raw_backtick_js`), `100 %` liens relatifs valides dans `docs/portal/`, intégrité de l'index vitrine `docs/BUSINESS_USE_CASES_AND_SQL.md` (`33` blocs vitrines SQL/Top-10 contrôlés par `invalid_showcase_digest_blocks`) et des `13` fiches scindées `docs/business_sql/{route_id}.md` (`config/templates/exports/datarade_business_sql_templates.yaml`, `business_sql_preview_rows = 10`, `15 + 6` `quick_alternative_sql` modèles `100 %` multi-tables -> `41` requêtes DuckDB ML-ready `7..11` lignes incl. `sample_weight` : `12/12` sur `FREE_SAMPLE` [`6` primaires + `6` `Quick Alternative`], `3/3` sur `PUBLIC_LISTING`, `1/0` + renvoi samples `missing_private_sample_link` sur `PRIVATE_OFFER`, `country_iso2 != 'UNKNOWN'`, filtre rail non nul, `0` `SELECT * FROM (`, `mono_country_xborder_leak` sur `be_national`/`lu_national`/`sample_brussels_uccle`, `brussels_lux_leak` bannissant `Luxembourg`/`cross-border`/`sample_arlon_lux_border` sur `dr_sample_brussels_free` et profondeurs HTML `2..5` sous `sample_brussels_uccle/`, double valeur `Business and Commercial Value` [préfixe `This demonstrates` autorisé, `0` jargon QA : `bv_qa_jargon_leak`] + `Technical and QA Proof`, tableaux Markdown Top-N et `33` mini-cartes SVG Option A `1200x560` épurées `DataradeSqlSvgMapsMixin` + `DataradeSqlBasemapMixin` [`MINIMAP_MIN_HALF_SPAN_M = 1500.0`, basemap local urbain `__local__`, BBOX union + `vp_b` `+20 %`, `19` villes répulsion `<= 22 px` + filigranes pays `placed_boxes` + point noir `r + 6 px`, panneau droit `Top Preview Locations` `10` items sans ellipse `…`] sous `docs/business_sql/assets/*.svg` `ET.fromstring()` / `viewBox="0 0 1200 560"` `svg_invalid_viewbox` / `0` libellé technique supprimé `svg_forbidden_legacy_label` / `>= 4` `<text>` / `0` violet / `0` `paint-order` / `<clipPath>` strict `x=16..796` `svg_missing_clip_path` / labels humains `0` H3 brut `svg_raw_h3_preview_label`), lien Niveau 1 `../BUSINESS_USE_CASES_AND_SQL.md`, parité HTML 1:1 par route (`6` cartes L4 + `6` `.sql-alt` `missing_html_sql_alt` sur `free_sample`, `3` sur `public` avec `figure.sql-map > img` (repli SVG statique hors-ligne + `.imap-shell` `DataradeInteractiveMapMixin` & `div.tbl-wrap`), `1` sur `private` avec `0` SVG `unexpected_private_sql_map` et `0` `.imap-shell` `unexpected_private_imap_shell` + renvois samples `missing_private_sample_link`, ancres `id="sql-{qid}"` `missing_level4_sql_card_id`, `0` `.sql-card` L5 + liens ancres locales `index.html#sql-{qid}` et inter-routes `*_04_urban_poles_ref.html` -> `#sql-sample_m6` `missing_level5_sql_anchor_link`/`broken_level5_sql_anchor_link`, `<pre class="sql-block">`, `class="copy-sql-btn"`, `ul.angle-list` `missing_html_angle_list`, `0` backtick brut `raw_backtick_in_html_card`, `>= 2 * exp_cards` `a.tbl-link` sur L4 JOIN, `table.sql-preview-tbl`), et exécution DuckDB réelle hors-ligne (`core.engine.get_duckdb_connection(..., load_spatial=False)` + `memory_limit='4GB'`, `threads=4`, `file_search_path`, `>= 1` ligne strict sur primaires + tolérance `0` ligne sur `quick_alternative_sql` rurale avec garde globale `>= 1` ligne sur `100 %` des `41` requêtes B2B dédupliquées et gardes résultats `unknown_country_iso2`, `null_rail_tc_s`). | *N/A* | *N/A* | *N/A* |
| **`1a`** *(Arrow, Z-Order, KV, Parité)* | **ACTIF** — Schéma Arrow récursif (`0 uint*/int8/int16`), 4 clés `kv_metadata` (`attribution`, `license`, `schema_version`, `catalog_version`), Z-Order ascendant inter/intra row-groups (`h3_res12`, `pole_id`, `h3_res9`, `h3_res8`), parité `num_rows` vs manifeste portail. | **ACTIF** — Idem sur tous les `.parquet` et `.geoparquet` référencés par `datarade/manifests/release_manifest.json`. | **ACTIF** — Idem sur tous les `.parquet` référencés par `databricks/manifests/release_manifest.json`. | **ACTIF** — Idem sur tous les `.parquet` et `.geoparquet` référencés par `carto/manifests/release_manifest.json`. | *N/A* |
| **`1b`** *(Lakehouse)* | **ACTIF (PyIceberg)** — Conversion schéma PyArrow -> Iceberg avec `PARQUET:field_id` sur 100 % des Parquet + round-trip `SqlCatalog` SQLite (`50` lignes `pack_spine_res12`). | **`SKIPPED`** *(pas de format Delta/Iceberg requis)*. | **ACTIF (PySpark / Delta Lake)** — Rejet `ByteType`/`ShortType`, écriture Delta ZSTD (`minReaderVersion=1`, `minWriterVersion=2`), vérification `_delta_log/` et parité exacte des lignes (filtré `sample_*` si `--sample-only`). | **`SKIPPED`** *(pas de format Delta/Iceberg requis)*. | *N/A* |
| **`2`** *(SQL AST `sqlglot`)* | **ACTIF (`snowflake`)** — `snowflake_ddl_and_views.sql` & `snowflake_usage_examples.sql` : `0 CREATE EXTERNAL TABLE`, `SECURE VIEW`, tables Enterprise `PACK_MAGNETS_RES12_ENT` / `PACK_GTFS_TT_RES12_FULL` / `POLES_HIERARCHY_REF`, jointures `H3_LATLNG_TO_CELL(...,12)=h3_res12` & `H3_LATLNG_TO_CELL_STRING(...,12)=h3_res12_hex`, filtre `qa_status_code IN ('OK', 'ENCLAVE_BARRIER')`. | **`SKIPPED`** *(et rejet Fail-Fast si un `.sql` traîne sous `datarade/sql/`).* | **ACTIF (`databricks`)** — `databricks_views_v1_v6.sql` : `>= 6` statements parsés sans erreur + `qa_status_code IN ('OK', 'ENCLAVE_BARRIER')`. | **ACTIF (`bigquery`)** — `carto_workflows_join.sql` : ordre strict `CARTODB.H3_FROMGEOGPOINT(ST_GEOGPOINT(lon, lat), 12)` (rejet `ST_GEOGPOINT(lat, lon)`) + `qa_status_code`. | *N/A* |
| **`3`** *(Notebooks `nbconvert`)* | **ACTIF** — Exécution headless `snowflake/notebooks/quickstart_snowflake.ipynb` (100 % cellules code exécutées, 0 sortie `error`/`traceback`). | **`SKIPPED`** *(rejet Fail-Fast si `.ipynb` sous `datarade/notebooks/`).* | **ACTIF** — Exécution headless `databricks/notebooks/quickstart_databricks.ipynb`. | **`SKIPPED`** *(rejet Fail-Fast si `.ipynb` sous `carto/notebooks/`).* | **ACTIF** — Exécution headless opérateur `reports/qa_notebooks/executive_demo.ipynb`. |
| **`4`** *(GIS `4a` GeoParquet 1.1 + `4b` GPKG / CSV.gz)* | **`SKIPPED`** *(format `parquet_res12` seul).* | **ACTIF (`4a` + `4b`)** — `4a` GeoParquet `1.1.0` (`OGC:CRS84`, `bbox`, `covering`, géométries valides, couverture `DATA_DICTIONARY.csv` hors `geometry`/`bbox`) sur `{prefix}_06_neighborhood_res9.geoparquet` ; `4b` GPKG (`pyogrio`, `OGC:CRS84` axes `east`/`north`) + `CSV.gz` UTF-8 sur `{prefix}_06_neighborhood_res9.{gpkg,csv.gz}` (parité directe colonnes/lignes contre le `.geoparquet` voisin hors `geometry`/`bbox`). | **`SKIPPED`** *(format `delta_res12` seul).* | **ACTIF (`4a` ; `4b` `SKIPPED`)** — GeoParquet `1.1.0` `OGC:CRS84` sur `rollup_geo_res9` / `rollup_geo_res8` selon `required_formats` (parité scalaire `{portal}/data/rollups/parquet`). | *N/A* |
| **`5`** *(SVG XML, `<text>` & PNG `1600x900`)* | **ACTIF (`10` PNGs)** *(sur override)* — `6` communs + `3` `05_map_{territory_slug}.png` + `reports/coverage_map_snowflake.png`. | **ACTIF (`13` PNGs)** *(défaut)* — `6` communs (`01_layers_res12`, `02_crossborder_5_countries`, `03_gtfs_13_operators`, `04_scales_10m_175m`, `05_map_samples`, `06_build_vs_buy`) + `6` `05_map_{territory_slug}.png` (incl. bassins FR-BE) + `reports/coverage_map_datarade.png`. | **ACTIF (`10` PNGs)** *(sur override)* — `6` communs + `3` `05_map_{territory_slug}.png` + `reports/coverage_map_databricks.png`. | **ACTIF (`10` PNGs)** *(sur override)* — `6` communs + `3` `05_map_{territory_slug}.png` + `reports/coverage_map_carto.png`. | **ACTIF (`1` PNG)** — `reports/commercial_lots_map.png` (total actif Datarade = **`14` PNGs `1600x900`** pour **`15` SVGs**). |

*Note sur la Porte `5` :* chaque SVG est validé via `ET.fromstring()` et doit contenir `>= 4` éléments `<text>` non vides, rastérisé en `1600x900` (`cairosvg`, repli `rsvg-convert`), puis contrôlé via Pillow : dimensions exactes `(1600, 900)`, mode dans `{RGB, RGBA, P}`, écart-type maximal inter-canaux `stddev > 5.0` (détection de rendu blanc/noir uni), garde **pixel-diff `<text>`** (`ImageChops.difference` > 0 face au SVG purgé de ses balises `<text>`) sur les `5` infographies éditoriales (`01..04, 06`) **et** toutes les cartes `05_map_*`, et poids `< 512,000 B` (`500 KB`), avec quantification automatique `256` couleurs optimisée si le PNG brut atteint le seuil.

---

## 4. Schéma Complet de `sandbox_validation_report.json`

Écrit atomiquement (`.tmp` + `os.replace`) dans `<out_dir>/sandbox_validation_report.json` — **en succès comme en échec** — puis synchronisé par Stage 40 vers `release_v1.0/manifests/sandbox_validation_report.json` et `40_exp_validate_sandbox_and_publish/sandbox_validation_report.json`.

### Clés Racine

| Clé JSON | Type | Description |
| :--- | :--- | :--- |
| `spec_id` | `string` | Toujours `"REG-EXP-04"`. |
| `release_dir` / `out_dir` | `string` | Chemins absolus résolus dans le contexte d'exécution du validateur. |
| `catalog_version` / `crs` / `manifest_files_count` | `string` / `string` / `int` | Métadonnées lues dans `release_v1.0/manifests/release_manifest.json` (`"OGC:CRS84"` strict). |
| `portals_requested` / `gates_requested` | `list[string]` | Listes normalisées des portails et portes demandés (`["datarade"]` par défaut, `["1a", "1b", "2", "3", "4", "5"]`). |
| `sample_only` / `skip_spark` | `bool` | Options actives lors de la validation. |
| `status` / `global_status` | `string` | `"PASS"` ou `"FAIL"`. |
| `exit_code` | `int` | `0` si `"PASS"`, `1` si `"FAIL"`. |
| `elapsed_s` | `float` | Durée totale de la session sandbox (secondes). |
| `portals` | `object` | Dictionnaire indexé par portail : `portals.{portal}.{status, out_dir, gates.{hygiene,flat_portal,1a,1b,2,3,4,5}}`. |
| `internal_qa` | `object` | Suite interne racine : `internal_qa.{status, out_dir, gates.{hygiene,3,5}}`. |
| `gates` | `object` | Agrégation transversale par porte (`hygiene`, `flat_portal`, `1a..5`) : `{status, elapsed_s, by_portal: {portal: "PASS"\|"SKIPPED"}}`. |
| `command_inventory` | `object` | Les 5 commandes exactes (`make_sandbox_build`, `make_sandbox_validate`, `docker_compose_cmd`, `docker_run_cmd`, `validator_cli_cmd`). |
| `test_guide_ref` | `string` | Toujours `"docs/guides/GEO_SANDBOX_TEST_GUIDE.md"`. |
| `failed_portal` / `failed_gate` / `error` | `string` *(si `FAIL`)* | Portail fautif (`snowflake..carto`, `root` ou `_internal_qa`), porte fautive (`manifest`, `hygiene`, `1a..5`, `internal_qa`) et message d'erreur tagué complet. |

### Commandes de Lecture Rapide

```bash
# Verdict global, matrice par portail et test_guide_ref
python3 -c "import json, sys; d=json.load(open(sys.argv[1])); print(d['global_status'], 'rc=', d['exit_code'], 'elapsed=', d['elapsed_s'], 'guide=', d['test_guide_ref']); print({p: {g: v['status'] for g, v in pd['gates'].items()} for p, pd in d['portals'].items()}); print('internal_qa:', {g: v['status'] for g, v in d['internal_qa'].get('gates', {}).items()})" data/pins/exports/commercial_v1_0/release_v1.0/manifests/sandbox_validation_report.json

# Extraction d'un échec (si exit_code != 0)
python3 -c "import json, sys; d=json.load(open(sys.argv[1])); print('FAILED:', d.get('failed_portal'), d.get('failed_gate'), d.get('error'))" data/runs/exports/<EXP_RUN_ID>/40_exp_validate_sandbox_and_publish/validation_out/sandbox_validation_report.json
```

---

## 5. Catalogue des Codes d'Erreur `[REG-EXP-04]` & Triage

| Porte / Couche | Motif / Code Exact | Cause Racine | Action de Remédiation |
| :--- | :--- | :--- | :--- |
| `hygiene` | `missing_required:<rel>` | Fichier obligatoire de `PORTAL_REQUIRED_KIT_FILES` absent du kit portail. | Vérifier `PortalKitScopingMixin` / `PortalPlaybooksAndDocsMixin` en Stage 30 et rejouer `stages="30-40"`. |
| `hygiene` | `cross_portal_leak:<rel>` | Fichier exclusif d'un autre portail (ou `executive_demo.ipynb`) présent dans `{portal}/`. | Inspecter le routage dans `core/mixins/exp_assemble_portal_kits_and_map/mixin_portal_kit_scoping.py`. |
| `hygiene` | `forbidden_sql_dir:<rel>` | Présence d'un script SQL sous `datarade/sql/`. | Supprimer le fichier ou corriger `PORTAL_SQL_TARGETS` / Stage 30. |
| `hygiene` | `forbidden_notebooks_dir:<rel>` | Présence d'un notebook sous `datarade/notebooks/` ou `carto/notebooks/`. | Seuls `snowflake` et `databricks` embarquent un quickstart client (`executive_demo.ipynb` reste sous `reports/qa_notebooks/`). |
| `hygiene` / `2` / `4a` | `banned_crs:<rel>` | Occurrence littérale d'un CRS legacy banni (hors `OGC:CRS84` / `EPSG:3035`). | Remplacer par `OGC:CRS84` dans le gabarit YAML, le SQL ou l'export GeoParquet/GeoJSON. |
| `hygiene` | `uccle_churchill_leak:<rel>` | Token `uccle_churchill` présent dans un livrable `release_mode == "COMMERCIAL"`. | Vérifier l'héritage parent ISO dans `tools/mixins/toggle_aliases/mixin_parent_pin_resolver.py` et `core/utils/time_capsule/capsule_lineage.py`. |
| `hygiene` / `5` | `invalid_svg_xml:<rel>` | Erreur de parsing XML `ET.fromstring()` (ex. `&` non échappé ou `<script>` hors `<![CDATA[...]]>`). | Encapsuler le payload JSON/JS dans `<![CDATA[...]]>` avec échappement `]]>` et relancer Stage 30. |
| `hygiene` / `5` | `svg_insufficient_text:<rel>:<n>` | Moins de `4` éléments `<text>` non vides détectés dans un SVG portail ou racine. | Vérifier le rendu des labels/titres/légendes dans Stage 30 (`PortalSqlAndNotebooksMixin` / `PortalThematicSvgMapsMixin` / `PortalSvgMapsMixin`). |
| `hygiene` | `legacy_05_asset:<rel>` | Fichier hérité `05a_`/`05b_`/`05c_` détecté sous `{portal}/assets/`. | Supprimer les assets legacy et régénérer les cartes dissociées `05_map_{territory_slug}.svg` + `05_map_samples.svg` en Stage 30. |
| `hygiene` | `missing_territory_map:<rel>` | Carte `assets/05_map_samples.svg` ou `assets/05_map_{territory_slug}.svg` manquante pour un territoire routé non-sample. | Vérifier `PortalThematicSvgMapsMixin.render_portal_thematic_map_svgs()` et rejouer `stages="30-40"`. |
| `hygiene` | `svg_banned_paint_order:<rel>` | Attribut `paint-order` détecté dans un SVG (bug CairoSVG blanc-sur-blanc). | Remplacer par un double empilement `<text>` (halo `#FFFFFF` + premier plan `#0F172A`, `0` `paint-order`). |
| `hygiene` | `unrouted_rollup_res8:<path>` | Entrée `rollup_res8` ou `rollup_geo_res8` présente dans `release_manifest.json` hors `required_formats` du portail (ex. fuite `res8` dans Datarade). | Vérifier le filtrage par résolution dans `PortalKitScopingMixin.materialize_portal_data_tree()` et rejouer `stages="30-40"`. |
| `hygiene` | `external_data_ref:<path>` | Référence relative externe `../data/` détectée dans `{portal}/manifests/release_manifest.json`. | Vérifier la matérialisation autonome `{portal}/data/` dans `PortalKitScopingMixin.materialize_portal_data_tree()` et rejouer `stages="30-40"`. |
| `hygiene` | `missing_autonomous_data_dir` | Répertoire `{portal}/data/` absent ou vide dans un kit portail autonome. | Vérifier `PortalKitScopingMixin.materialize_portal_data_tree()` en Stage 30. |
| `hygiene` | `forbidden_shared_data_dir` | Répertoire partagé résiduel `release_v1.0/data/` encore présent après Stage 30. | Vérifier la purge atomique de `release_v1.0/data/` en fin de Stage 30. |
| `hygiene` / `4a` / `4b` | `empty_data_dictionary` | `DATA_DICTIONARY.csv` vide ou sans colonne `col_name`. | Vérifier `config/csv/commercial_columns_cfg.csv` et `filter_columns_for_portal()`. |
| `hygiene` | `banned_internal_col:<col>` / `missing_dict_columns` / `empty_dict_unit_or_desc` / `internal_pack_sku_in_dict` / `incomplete_res9_dictionary` | Colonne interne bannie (`ov_*`, `lineage_*`, `div_hash_id`, `sncb_rail`, `*_3812`, `geometry` hors `ROLLUP_BI`) ou schéma `DATA_DICTIONARY.csv` Datarade incomplet (`11` col. obligatoires incl. `unit`/`description`, `0` `pack_*`, `31` col. `06_neighborhood_res9`). | Corriger `config/csv/commercial_columns_cfg.csv`, `PortalKitScopingMixin.filter_columns_for_portal()` et `PortalPlaybooksAndDocsMixin.build_data_dictionary_and_changelog()`, puis rejouer `stages="30-40"`. |
| `flat_portal` | `inactive_portal_dir:<portal>` | Dossier d'un portail inactif (`snowflake`, `databricks`, `carto`) présent sous `release_v1.0/`. | Vérifier le filtrage actif et la purge des portails inactifs en Stage 30 (`ExpAssemblePortalKitsAndMapProcessor`). |
| `flat_portal` | `forbidden_legacy_dir:<dir>` | Dossier technique legacy `canonical/` ou `rollups/` encore présent sous `datarade/data/`. | Vérifier `DataradeFlatCatalogMixin.materialize_datarade_flat_catalog()` et rejouer `stages="30-40"`. |
| `flat_portal` | `invalid_flat_path:<rel>` / `forbidden_flat_artifact:<rel>` | Chemin non conforme à `{public\|private\|free_sample}/{territory}/{SKU}/{prefix}_{01..06}_*` ou artefact interdit (`rollup_res8`, `*.sql`, `*.ipynb`). | Corriger `resolve_datarade_route_flat_specs()` dans `mixin_datarade_flat_catalog.py`. |
| `flat_portal` | `missing_companion_txt:<rel>` / `orphan_companion_txt:<rel>` | Audit `.txt` compagnon 1:1 manquant pour un livrable ou `.txt` orphelin sans fichier source associé. | Vérifier `ParquetTxtAuditMixin.generate_parquet_txt_companions()` en Stage 30. |
| `flat_portal` | `invalid_deliverable_s3_flags` / `invalid_qa_companion_flags` / `portal_manifest_role_mismatch` | Incohérence `artifact_role` / `upload_to_client_s3` dans `manifests/s3_upload_manifest.json` ou divergence de `artifact_role` (`deliverable`, `qa_companion_txt`, `portal_kit_doc`) avec `release_manifest.json`. | Vérifier `write_datarade_s3_upload_manifest()` et `refresh_release_manifests_png_entries()`. |
| `flat_portal` | `forbidden_zebra_css` / `raw_backtick_js` / `non_relative_portal_link` / `escaped_portal_link` / `broken_portal_link` | Règle zebra striping dans `docs/portal/style.css`, hygiène `docs/portal/interactive_map.js` (`banned_crs`, `banned_violet_hex`, `raw_backtick_js`) ou lien absolu / échappé (`../` hors kit) / cassé dans le portail HTML `docs/portal/`. | Corriger `DataradeHtmlPortalMixin.render_datarade_html_portal()` ou `DataradeInteractiveMapMixin` et rejouer `stages="30-40"`. |
| `flat_portal` *(B2B SQL Split MD / SVGs / HTML / DuckDB)* | `empty_business_sql_markdown` / `missing_split_route_links` / `missing_split_sheet` / `empty_split_sheet` / `banned_violet_hex` / `unresolved_placeholder` / `no_sql_blocks` / `missing_exposure_mode` / `invalid_public_sql_count` / `invalid_private_sql_count` / `unexpected_private_svg_ref` / `missing_private_sample_link` / `brussels_lux_leak` / `mono_country_xborder_leak` / `invalid_catalog_sql_svg_totals` / `invalid_showcase_digest_blocks` / `missing_double_value` / `missing_md_preview_table` / `bv_qa_jargon_leak` / `missing_md_svg_ref` / `missing_sql_minimap_svg` / `svg_banned_violet` / `svg_banned_paint_order` / `svg_invalid_viewbox` / `svg_forbidden_legacy_label` / `invalid_svg_xml` / `svg_insufficient_text` / `svg_missing_clip_path` / `svg_raw_h3_preview_label` / `missing_read_parquet` / `unconfined_read_parquet_path` / `missing_l1_business_sql_link` / `invalid_level4_sql_block_count` / `missing_level4_sql_card_id` / `missing_html_sql_alt` / `invalid_level5_sql_block_count` / `missing_level5_sql_anchor_link` / `broken_level5_sql_anchor_link` / `unexpected_level5_sql_map` / `invalid_route_html_sql_count` / `level4_sql_missing_join` / `missing_copy_sql_btn` / `missing_html_angle_list` / `raw_backtick_in_html_card` / `missing_level4_tbl_links` / `broken_level4_tbl_link` / `missing_sql_preview_tbl` / `missing_sql_map_img` / `unexpected_private_sql_map` / `unexpected_private_imap_shell` / `broken_sql_map_img` / `DuckDB execution failed` / `returned 0 rows` / `All quick_alternative_sql queries returned 0 rows globally` / `unknown_country_iso2` / `null_rail_tc_s` | Index vitrine `docs/BUSINESS_USE_CASES_AND_SQL.md` (`33` blocs vitrines SQL/Top-10) ou fiches scindées `docs/business_sql/{route_id}.md` invalides (régime `12/12` `FREE_SAMPLE` [`6` primaires + `6` `Quick Alternative`] vs `3/3` `PUBLIC_LISTING` vs `1/0` + renvoi samples `PRIVATE_OFFER`, fuite `Cross-Border` sur territoire mono-pays `be_national`/`lu_national`/`sample_brussels_uccle`, fuite Luxembourg/Cross-Border/`sample_arlon_lux_border` sur `dr_sample_brussels_free` ou profondeurs HTML `2..5` sous `sample_brussels_uccle/`, totaux `41` SQL / `33` SVGs, double valeur, jargon QA dans `Business and Commercial Value` [hors `This demonstrates` autorisé], tableaux Top-N, `33` mini-cartes SVG `1200x560` absentes/malformées/mauvais `viewBox`/libellé legacy supprimé/violet/`paint-order`/sans `<clipPath>`/H3 brut dans `<text>`), lien Niveau 1 ou cartes HTML enrichies Niveau 4 (`6` + `6` `.sql-alt` / `3` / `1` cartes multi-tables avec `id="sql-{qid}"`, `copy-sql-btn`, `ul.angle-list`, `0` backtick brut `` ` ``, `>= 2 * exp_cards` `a.tbl-link`, `sql-preview-tbl`, `figure.sql-map > img` repli SVG statique hors-ligne, `0` SVG/`.imap-shell` privé, `JOIN`, confinement `data/`) / Niveau 5 (`0` `.sql-card`, `0` `.imap-shell`, `>= 1` ancre locale `index.html#sql-{qid}` ou inter-routes `#sql-sample_m6` résolue contre `l4_card_ids`) cassées, ou échec/résultat vide primaire (ou 100 % `quick_alternative_sql` vides)/hygiène invalide (`UNKNOWN` sur `country_iso2`/`country_iso2_dominant`, ou `avg_rail_tc_s IS NULL`) d'une requête DuckDB réelle (`SandboxBusinessSqlMixin`). | Corriger `config/templates/exports/datarade_business_sql_templates.yaml`, `DataradeBusinessSqlMixin`, `DataradeSqlSvgMapsMixin`, `DataradeSqlBasemapMixin`, `DataradeInteractiveMapMixin` ou `DataradeHtmlPortalMixin`, valider `make check-q` et rejouer `make exp-docs` (`stages="30-40"`). |
| `1a` | `missing_manifest_file:<rel>` | Fichier listé dans `release_manifest.json` introuvable sur disque. | Rejouer Stages `10-30` ; ne jamais éditer manuellement `data/` après génération du manifeste. |
| `1a` | `banned_type:<rel>:<col>:<dt>` | Type Arrow interdit (`uint*`, `int8`, `int16`) détecté récursivement. | Caster en `INTEGER` (`INT32`) ou `BIGINT` (`INT64`) dans Stage 10/20 (`config/csv/commercial_columns_cfg.csv`). |
| `1a` | `missing_kv:<rel>:<keys>` | Clé manquante parmi `attribution`, `license`, `schema_version`, `catalog_version`. | Vérifier l'injection `KV_METADATA` dans `ExpPacksWriterMixin` / `ExpGisExportersMixin`. |
| `1a` | `row_parity:<rel>` | Écart entre `md.num_rows` Parquet et `num_rows` du manifeste. | Régénérer le manifeste en Stage 30 après toute réécriture Parquet. |
| `1a` | `missing_zorder_key` / `missing_rg_stats` / `zorder_rg_break` / `zorder_intra_rg_break` | Absence de clé Z-Order (`h3_res12`, `pole_id`, `h3_res9`, `h3_res8`), statistiques row-group manquantes ou rupture d'ordre croissant. | Vérifier `ORDER BY <key> ASC` et `preserve_insertion_order` dans Stage 10/20. |
| `1b` | `ByteType/ShortType` | Type Spark 8/16 bits détecté lors de la lecture PySpark (`databricks`). | Aligner le schéma Parquet sur `INT32`/`INT64` strict. |
| `1b` | `Delta row mismatch` | Écart de comptage après round-trip Delta Lake ZSTD. | Inspecter les partitions `territory=` et la mémoire Spark (`--memory 8g`, `--sample-only`). |
| `1b` | `PyIceberg sample row mismatch` | Écart sur l'append/scan SQLite `SqlCatalog` (`snowflake`). | Vérifier `pack_spine_res12` et les identifiants `PARQUET:field_id`. |
| `2` | `sqlglot parse error` *(ou garde DDL/H3/QA)* | Erreur de syntaxe dialecte (`snowflake`/`bigquery`/`databricks`), `CREATE EXTERNAL TABLE`, absence de `SECURE VIEW`, table Enterprise manquante ou mauvaise signature H3 / `qa_status_code`. | Corriger `config/templates/exports/sql_and_notebook_templates.yaml` et rejouer `gates=2`. |
| `3` | `nbconvert failed` *(ou cellule non exécutée / erreur output)* | Échec d'exécution headless ou traceback dans une cellule code. | Ouvrir le notebook exécuté sous `validation_out/{portal|_internal_qa}/executed_notebooks/*.ipynb` pour lire le traceback exact. |
| `4a` | `missing 'geo'` *(ou version/CRS/bbox/covering/scalar parity)* | Footer GeoParquet `1.1.0` absent ou invalide (`OGC:CRS84`, `bbox`, `covering`), géométrie invalide ou colonne hors `DATA_DICTIONARY.csv`. | Vérifier `ExpGisExportersMixin._write_geoparquet_11_and_gpkg()` en Stage 20. |
| `4b` | `invalid GPKG CRS/axis order` | CRS GeoPackage différent de `OGC:CRS84` ou ordre d'axes différent de `["east", "north"]`. | Vérifier la sérialisation `pyproj.CRS.from_user_input("OGC:CRS84")` en Stage 20. |
| `4b` | `CSV header/row mismatch` | En-tête, nombre de lignes ou colonnes du `.csv.gz` divergents du Parquet scalaire ou de `DATA_DICTIONARY.csv`. | Rejouer Stage 20 et contrôler l'encodage UTF-8. |
| `5` | `invalid PNG render` | Dimensions != `(1600, 900)`, mode hors `{RGB, RGBA, P}` ou `stddev <= 5.0` (image unie/noire). | Vérifier `viewBox="0 0 1600 900"` et les attributs `fill` statiques sur les hexagones SVG. |
| `5` | `blank-text PNG render` | Différence pixel nulle (`ImageChops.difference == 0`) entre le PNG complet et la version purgée des `<text>` sur une infographie éditoriale (`01..04, 06`) ou une carte `05_map_*`. | Vérifier la présence des polices `DejaVu Sans` / `font-family` explicite et du halo double `<text>` dans le SVG et le conteneur `geo-sandbox`. |
| `5` | `PNG exceeds 512000 bytes` | PNG `>= 500 KB` même après quantification `256` couleurs. | Réduire la densité vectorielle ou augmenter `svg_simplify_tolerance_m` dans Stage 30. |
| `Stage 40 DooD` | `Sandbox Docker image not found` | Image locale `geo-etl-sandbox:latest` absente du démon Docker hôte. | Construire l'image via `make sandbox-build`. |
| `Stage 40 Certif` | `Commercial certification is forbidden ...` | Tentative de certification commerciale via `verify_commercial_certification_guard()` hors `COMMERCIAL` + `benelux_fr_de` (ou dataset `TEST_ONLY`). | Rejouer depuis `parent_run=pin:baseline_benelux_fr_de` avec `release_mode = COMMERCIAL` puis épingler via `make pin dag=exports alias=commercial_v1_0 target=<EXP_RUN_ID> force=1`. |

---

## 6. Inspection des Artefacts `out_dir/{portal}/` & `out_dir/_internal_qa/` + Sync Stage 40

Lors de la validation par défaut (`portals=datarade gates=all`), le répertoire writable `validation_out/` (monté en `/sandbox_out:rw`) est strictement partitionné par portail actif et suite interne :

```text
40_exp_validate_sandbox_and_publish/validation_out/
├── sandbox_validation_report.json
├── datarade/
│   ├── assets/{01..04,05_map_{territory_slug},05_map_samples,06}_*.png  # 12 PNGs 1600x900
│   └── reports/coverage_map_datarade.png                                # 1 PNG (13 PNGs)
└── _internal_qa/
    ├── reports/commercial_lots_map.png                                  # 1 PNG (total = 14 PNGs)
    └── executed_notebooks/executive_demo.ipynb
```

### Synchronisation Atomique Post-Validation (Stage 40)

Une fois `sandbox_validation_report.json` validé (`status == "PASS"` et `exit_code == 0`), `ExpValidateSandboxAndPublishProcessor._sync_validated_artifacts()` exécute quatre opérations atomiques (`.tmp.<pid>` + `os.replace`) :
1. **Sync des `14` PNGs `1600x900`** vers `release_v1.0/datarade/assets/{01_layers_res12,02_crossborder_5_countries,03_gtfs_13_operators,04_scales_10m_175m,05_map_{territory_slug},05_map_samples,06_build_vs_buy}.png` (`12`), `release_v1.0/datarade/reports/coverage_map_datarade.png` (`1`), `release_v1.0/reports/commercial_lots_map.png` (`1`) + miroir opérateur `<run_dir>/reports/commercial_lots_map.png`.
2. **Sync du rapport JSON** vers `release_v1.0/manifests/sandbox_validation_report.json` et `40_exp_validate_sandbox_and_publish/sandbox_validation_report.json`.
3. **Ré-indexation SHA-256 idempotente des `2` `release_manifest.json`** (`datarade/manifests/release_manifest.json` + manifeste racine `manifests/release_manifest.json`, en préservant `artifact_role` : `deliverable`, `qa_companion_txt`, `portal_kit_doc` et en ajoutant les `14` PNGs) via `ExpSandboxCommandsMixin.refresh_release_manifests_png_entries()`.
4. **Traçabilité image Docker** : inscription atomique du `sandbox_image_digest` exact dans `<run_dir>/lineage_manifest.json`.

---

## 7. Débogage Isolé (`--portals`, `--gates`, `--sample-only`, `--skip-spark`, `--notebook-timeout-sec`)

```bash
# 1. Valider le kit mono-portail Datarade complet (hygiene + flat_portal + 1a + 4 + 5)
make sandbox-validate run=pin:commercial_v1_0 portals=datarade gates=all sample_only=1

# 2. Valider uniquement les formats GIS plats (*_06_neighborhood_res9.{geoparquet,gpkg,csv.gz}) sur Datarade
make sandbox-validate run=pin:commercial_v1_0 portals=datarade gates=4 sample_only=1

# 3. Re-rastériser et contrôler les 14 PNGs uniquement (Gate 5, < 5s)
make sandbox-validate run=pin:commercial_v1_0 portals=datarade gates=5 out_dir=tmp/dbg_png

# 4. Augmenter le timeout d'exécution notebook opérateur (_internal_qa)
make sandbox-validate run=pin:commercial_v1_0 portals=datarade gates=3 timeout=300 out_dir=tmp/dbg_nb
# En cas d'échec, lire la sortie d'erreur exacte dans :
# tmp/dbg_nb/_internal_qa/executed_notebooks/executive_demo.ipynb

# 5. Smoke-test rapide hors Spark/JVM directement via CLI Python
python3 -m tools.sandbox_validator \
  --release-dir data/pins/exports/commercial_v1_0/release_v1.0 \
  --out-dir tmp/dbg_nospark \
  --portals datarade \
  --gates 1a,4,5 \
  --skip-spark \
  --notebook-timeout-sec 180 \
  --json
```

---

## 8. Codes de Sortie CI / Local & Garde-Fou de Certification Commerciale (`pin:commercial_v1_0`)

| Verdict | Code de Sortie | Comportement `sandbox_validation_report.json` | Effet sur la Certification Commerciale (`pin:commercial_v1_0`) |
| :--- | :---: | :--- | :--- |
| **Succès (`PASS`)** | **`0`** | `status == "PASS"`, `global_status == "PASS"`, `exit_code == 0`, toutes portes actives `PASS` ou `SKIPPED`. | En Stage 40 : `verify_commercial_certification_guard()` émet `CERTIFIED_COMMERCIAL` (+ commande `make pin dag=exports alias=commercial_v1_0 target=<EXP_RUN_ID> force=1`) **strictement** si `release_mode == "COMMERCIAL"` ET `parent_active_toi == "benelux_fr_de"` ET `parent_overture_dataset` hors `{uccle_churchill, brussels, test_toi}`. |
| **Échec (`FAIL`)** | **non-zéro (`1`)** | Écrit atomiquement avant l'exception : `status == "FAIL"`, `global_status == "FAIL"`, `exit_code == 1`, `failed_portal`, `failed_gate`, `error`. | Certification immédiatement interrompue (`RuntimeError [REG-EXP-04] [GLOBAL-ARC-27]`) ; le pin actif `pin:commercial_v1_0` reste intact. |
| **Run `TEST_ONLY` ou emprise réduite** | **`0`** *(validation PASS, certification bloquée)* | Validation sandbox `PASS`, mais `promotion_status == "BLOCKED_TEST_ONLY"` dans `01_report_exp_validate_sandbox_and_publish.txt`. | Tout appel direct à `verify_commercial_certification_guard()` hors `COMMERCIAL` + `benelux_fr_de` lève `ValueError [REG-EXP-04] [TOOL-DEVEX-15]`. |

La gouvernance des releases commerciales repose exclusivement sur les pins relatifs confinés sous `data/pins/exports/` (`make pin dag=exports alias=commercial_v1_0 target=<EXP_RUN_ID> force=1`), sans aucun symlink legacy ni fichier `.exports_swap.lock`. La protection en cascade (`exports -> iso -> overture/infra/cache/tiles/gtfs/drops`) dans `tools/mixins/clean_datalake/mixin_clean_whitelist.py` est `100 %` déléguée à `data/pins/`.

---

## 9. Vérification Visuelle & Programmatique SVG / PNG

Checklist de certification complète à exécuter sur toute release candidate (`15` SVGs `1600x900` -> `14` PNGs Porte 5 + **`33` mini-cartes SVG Option A `1200x560` épurées** `DataradeSqlSvgMapsMixin` + `DataradeSqlBasemapMixin` sur les `5` routes publiques/samples [`24` `FREE_SAMPLE` dont `12` `*_alt.svg` + `9` `PUBLIC_LISTING`, `0` SVG privé] sous `docs/business_sql/assets/` validées par `hygiene` + `flat_portal`, non rastérisées en PNG) :

1. **Intégrité XML (`ET.fromstring()`) & Densité `<text>`** : `100 %` des **`15` SVGs `1600x900`** (`12` assets Datarade : `5` éditoriaux courts `01_layers_res12`, `02_crossborder_5_countries`, `03_gtfs_13_operators`, `04_scales_10m_175m`, `06_build_vs_buy` + `1` `05_map_samples.svg` + `6` `05_map_{territory_slug}.svg` + `1` `datarade/reports/coverage_map_datarade.svg` + `1` `release_v1.0/reports/commercial_lots_map.svg` + `1` miroir `<run_dir>/reports/commercial_lots_map.svg`) **ainsi que** les **`33` mini-cartes SVG Option A `1200x560` épurées** (`docs/business_sql/assets/{route_id}_{query_id}.svg`, `< 150 KB`, générées en Stage 30 par `DataradeSqlSvgMapsMixin` + `DataradeSqlBasemapMixin` et vérifiées en Stage 40 par `hygiene` + `flat_portal` sans rastérisation PNG) doivent passer `xml.etree.ElementTree.fromstring()` sans erreur (payload JSON/JS encapsulé en `<![CDATA[...]]>`) et contenir `>= 4` éléments `<text>` non vides, un `<clipPath>` strict `x=16..796` (`780x462`, `clip-path="url(#...)"`, couches `topo-parks`/`topo-communes`/`topo-roads`/`country-borders`, basemap local urbain `__local__` + plancher zoom `MINIMAP_MIN_HALF_SPAN_M = 1500.0` `>= 2 500 m`, BBOX basemap union + `vp_b` padding `>= 20 %`, en-tête épuré sans panneau technique/légende/pied, panneau droit `Top Preview Locations` `10` items wrappés sans ellipse `…` préservant `(BE)`/`(LU)`/`(FR)`/`(NL)`/`(DE)` + métrique, abréviation bilingue communes `Uccle`/`Ixelles`, `metric_col` non tronquée, `19` villes repères, répulsion villes `<= 22 px` + boîtes filigranes pays `placed_boxes` + masquage si bloqué / pastilles `>= 22 px` `13 -> 7 px`, masquage point noir `< r + 6 px` et leader `<= r + 6 px`) et `0` identifiant H3 brut dans `<text>`.
2. **Mode Clair B2B (`#F8FAFC`), Halo Double `<text>` (`0` `paint-order`) & Palette `0 %` Violet** : `0` occurrence (insensible à la casse) des codes hexadécimaux bannis `#CC79A7`, `#332288`, `#882255` et `0` `paint-order` dans l'ensemble des `15` SVGs `1600x900` et des `33` mini-cartes SVG `1200x560` (palette saphir `#1E40AF`/`#2563EB` colorblind-safe `VIOLET_FREE_PALETTE`, frontières `<clipPath>` et `19` villes à double empilement `<text>` halo `#FFFFFF` + premier plan `#0F172A`).
3. **Canevas natifs `1600x900` vs `1200x560` & Remplissage Statique** : `viewBox="0 0 1600 900"` sur les `15` SVGs marketing/cartes et `viewBox="0 0 1200 560"` sur les `33` mini-cartes SQL sans recadrage destructif ; `100 %` des hexagones/emprises portent des attributs `fill` et `fill-opacity` explicites (rendu coloré identique sans JS ni masse noire).
4. **Interactivité `file://`, Carte MapLibre & Repli Hors-Ligne (Carte Commerciale, Portail HTML `docs/portal/index.html` & Catalogue SQL scindé)** : ouvrir `release_v1.0/reports/commercial_lots_map.svg`, `release_v1.0/datarade/docs/portal/index.html`, `release_v1.0/datarade/docs/BUSINESS_USE_CASES_AND_SQL.md` et `release_v1.0/datarade/docs/business_sql/{route_id}.md` et vérifier la sélection exclusive au clic par défaut (`Shift/Ctrl+clic` pour cumul multi-lots), le positionnement précis du tooltip via matrice CTM (`getScreenCTM().inverse()`) avec clamping bord droit/bas, la navigation `5` niveaux `100 %` liens relatifs (incl. `docs/portal/interactive_map.js` chargé en relatif par `DataradeInteractiveMapMixin` avec repli automatique hors-ligne sur le SVG statique `1200x560` `<figure class="sql-map"><img ...>`, export SVG/PNG 1-clic, surcharge déclarative `make exp-docs map_view="..."` -> `sql_minimap_bbox_overrides`, `div.tbl-wrap` + `@media print` sans troncature PDF `9` col., lien Niveau 1 `../BUSINESS_USE_CASES_AND_SQL.md`, `Schema &amp; Feature Lineage`, `H3 Res 9 / 10 / 11` sur `04_urban_poles_ref`), le digest `33` blocs vitrines (`invalid_showcase_digest_blocks`), le préfixe `This demonstrates` sans jargon QA dans `Business and Commercial Value`, le masquage `Cross-Border` sur territoires mono-pays (`mono_country_xborder_leak`), la purge Luxembourg/Cross-Border/`sample_arlon_lux_border` sur `dr_sample_brussels_free` et profondeurs HTML `2..5` sous `sample_brussels_uccle/`, l'hygiène résultats (`0` `UNKNOWN`, `0` `NULL` sur `avg_rail_tc_s`, formatage 2 déc./5 déc. anti-bruit `float32` + ratios `1.00`, matrice ML `sample_weight`) et la parité 1:1 des cartes SQL Niveau 4 (`6` cartes + `6` `.sql-alt` `free_sample`, `3` `public` + `figure.sql-map`/`.imap-shell`, `1` `private` + `0` SVG/`.imap-shell` + renvoi samples, ancres `id="sql-{qid}"`, `Copy SQL` `copy-sql-btn`, `ul.angle-list` `.angle-pill`/`.angle-desc` `0` backtick brut `` ` ``, liens `a.tbl-link`, tableaux `sql-preview-tbl`) et liens Niveau 5 `index.html#sql-{qid}` + lien inter-routes `*_04_urban_poles_ref.html` -> `sample_m6`.
5. **Qualité Raster des `14` PNGs, Pixel-Diff `<text>` & Indexation SHA-256** : chaque PNG respecte `1600x900`, `mode in {RGB, RGBA, P}`, `stddev > 5.0`, pixel-diff `<text>` strictement positif sur les `5` infographies éditoriales (`01..04, 06`) et toutes les cartes `05_map_*`, taille `< 500 KB` (`512,000 B`), et chaque chemin `.png` + empreinte `sha256` figure dans `datarade/manifests/release_manifest.json` ainsi que dans `release_v1.0/manifests/release_manifest.json` (avec préservation de `artifact_role`).
6. **Contrôle Parquet Meta (nomenclature plate `01..06`) & Pins** : exécuter `make audit-parquet-meta dag=exports fail_on_error=1` (`*_06_neighborhood_res9` -> `QGIS_WKB_REQUIRED` GeoParquet `1.1.0` `OGC:CRS84`, `*_res12*`/`*_04_urban_poles_ref` -> `SCALAR_WKB_FORBIDDEN`, `0` violation) et vérifier l'alignement des pins via `make pins` (puis `make pin dag=exports alias=commercial_v1_0 target=<EXP_RUN_ID> force=1`).
