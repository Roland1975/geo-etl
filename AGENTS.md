# AGENTS.md

Ce document complète `meta_prompt.yaml` (règles absolues d'ingénierie, budgets fractals, routage CLI et garde-fous QA) avec les règles métier et produit transversales opposables à tout agent opérant dans `/app`.

## [DAG: exports — Règles Métier & Portails]

1. **Baseline commerciale obligatoire (`benelux_fr_de`) vs `TEST_ONLY`** :
   - Toute release commerciale (`release_v1.0`) destinée au portail actif **`Datarade`** (`Snowflake`, `Databricks`, `CARTO` conservés en réserve déclarative `enabled=false`) doit impérativement provenir d'un run `ISO` complet certifié sur la baseline **`benelux_fr_de`** (`2,682` tuiles `h3_res6`, `14,968,592` cellules `h3_res12`).
   - Les runs sur emprise réduite (`uccle_churchill`, `brussels`, capsules dev) sont strictement classés **`TEST_ONLY`** (smoke-tests, validation schéma, `geo-sandbox`) et formellement interdits de promotion vers un kit portail commercial.

2. **Hébergement cloud unique au démarrage** :
   - Un seul bucket **AWS S3** (`eu-west-1` ou `eu-central-1`) sert Datarade et les liens signés directs B2B (ainsi que Snowflake/Databricks lors de leur réactivation future).
   - Cloudflare R2 est explicitement écarté au démarrage tant que l'egress mensuel reste `< 1 TB`.

3. **Routage sélectif mono-portail Datarade actif (`0` règle portail codée en dur en Python)** :
   - Le routage commercial est piloté exclusivement de façon déclarative par `config/csv/commercial_portal_routing_cfg.csv` (`29` routes = `13` actives **`datarade`** sur `8` territoires + `16` routes `snowflake`/`databricks`/`carto` en réserve `enabled=false`).
   - **Datarade *(portail actif)*** : exactement `3` fiches vitrines chapeaux `PUBLIC_LISTING` (`PRO_FULL` : `benelux_fr_de_corridor`, `be_national`, `lu_crossborder_basin` à `19500/13900/9900 EUR / yr`), `8` offres `PRIVATE_OFFER` couvrant les `6` verticales `V1..V6` (`13900`/`11900`/`9800`/`8900`/`8400`/`7800`/`6900`/`6900 EUR / yr`, dont les `2` bassins FR-BE `dr_eurometropole_v6_crossborder` et `dr_hainaut_ardennes_v6_crossborder`) et `2` offres `FREE_SAMPLE` (`dr_sample_brussels_free`, `dr_sample_arlon_lux_border` à `EUR 0 / yr`) ; double format `parquet_res12|geoparquet_res9|gpkg_res9|csv_res9`, attributs `lat|lon|country_iso2|street_name`, tarification annuelle transparente `Starts at EUR ... / yr` (`0` `/ purchase`, hiérarchie stricte `Verticale/Bloc < PRO_FULL < ENTERPRISE`), `DIRECT_B2B_EULA_TEMPLATE.md`.
   - **Portails en réserve déclarative (`enabled=false`, `16` routes conservées en catalogue)** : **Snowflake** (`allow_mcd_eu=false` strict en UE, tables managées/Iceberg + Secure Views, `0` External Table, `CUSTOM_EULA_SNOWFLAKE.md`), **Databricks** (`0` bloc brut seul `B1_SPINE`/`B2_LOCAL`, `delta_res12`, préfixes pays en titre, `CUSTOM_EULA_DATABRICKS.md`) et **CARTO** (`GeoParquet 1.1` `OGC:CRS84` `H3 res9`/`res8`, motif `[Theme] - [Zone] (H3 Resolution X)`, `EULA_CARTO_SPATIAL.md`).

4. **Typage strict `INT32` / `INT64` & `OGC:CRS84` strict** :
   - Types publics autorisés exclusivement dans `{BIGINT, INTEGER, FLOAT, DOUBLE, BOOLEAN, VARCHAR}` (`0` entier non signé `UINT*`/`UTINYINT`/`USMALLINT`, `0` `INT8`/`INT16`/`TINYINT`/`SMALLINT` pour compatibilité stricte Apache Iceberg v2/v3, Delta Lake et PySpark).
   - Référentiel géographique **`OGC:CRS84` strict** (`0` occurrence littérale de CRS legacy banni dans le code, les YAML, les INI et les CSV ; `0` géométrie WKB sur `H3 res12`).
   - `0` colonne interne bannie exposée (`ov_*`, `lineage_*`, `*_3812`, `*_3035`, `magnet_id`, `segment_id`, `div_hash_id`, `anchor_res*`, `street_norm_*`, `house_numbers`, `geometry`, `l1_id..l5_id`, `sncb_rail`, `x_3812`, `y_3812`, `batch_id`, `build_id`, `git_commit`, `opt_a_priority`, `h3_res6_v3`, `overture_v3`).

5. **Partitionnement `territory={slug}` & honnêteté frontalière** :
   - Exactement `10` territoires canoniques définis dans `config/csv/commercial_territories_cfg.csv` (dont le bassin franco-belge `hainaut_namur_ardennes_crossborder` ; `country_iso2` dans `{"*", "BE", "LU"}`, `0` pack national `NL` ou `DE` sur ce millésime).
   - Caveats frontaliers obligatoires et transparents sur les limites du corridor (`49.30N` / `6.95E` / `51.80N` excluant Metz, Nancy, Saarbrücken, Bonn, Rotterdam/Randstad et coupant Cologne).

6. **Livrables éditoriaux copier-coller & Portail HTML multi-pages (`docs/portal/index.html`)** :
   - Génération obligatoire du guide opérateur `datarade/docs/PUBLISH_PLAYBOOK_DATARADE.md` (checklist exacte des facettes UI, `13` sous-titres uniques `<= 160` car., liens `docs/portal/index.html` & `docs/BUSINESS_USE_CASES_AND_SQL.md`, séquence d'upload dynamique `Image #1..#N` (`05_map_{territory_slug}.png`, `05_map_samples.png`)), du catalogue métier SQL DuckDB scindé (`1` index `datarade/docs/BUSINESS_USE_CASES_AND_SQL.md` + `13` fiches `docs/business_sql/{route_id}.md` compilés depuis `config/templates/exports/datarade_business_sql_templates.yaml` avec `business_sql_preview_rows = 10`, `8` SKUs, `45` tables × `2` + `8` × `2` multi-tables = `106` modèles -> `174` requêtes DuckDB sur `13` routes, double valeur `Business and Commercial Value` + `Technical and QA Proof`, `1..6` `sector_angles`, tableaux Markdown Top-N et `174` mini-cartes SVG Option A `800x450` `DataradeSqlSvgMapsMixin` sous `docs/business_sql/assets/{route_id}_{query_id}.svg` `< 150 KB`, `0 %` violet, `0` `paint-order`, support `_part*.parquet` & `.geoparquet`, indexé `portal_kit_doc`), de la matrice globale `MASTER_CATALOG_AND_PRICING_MATRIX.md` (racine capsule), de la matrice portail `datarade/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md` et du portail HTML multi-pages `datarade/docs/portal/index.html` (`5` niveaux à fil d'Ariane `1-N`, `100 %` liens relatifs, `style.css` sombre `#0B1120`/`#0F172A` + accents `#22D3EE`/`#F59E0B`/`#EC4899`, `0` zebra striping, `0` violet, lien Niveau 1 `../BUSINESS_USE_CASES_AND_SQL.md`, tableaux stricts `4` col. Res 12 vs `5` col. Res 9 + lien `.txt` compagnon, et cartes SQL `.sql-card`/`pre.sql-block` enrichies : bouton `Copy SQL` `copy-sql-btn` vanilla JS `file://`-safe, liens cliquables `Joined Tables` `a.tbl-link` en Niveau 4 JOIN, tableaux Top-N `sql-preview-tbl` et `figure.sql-map` sur les `2` cartes Niveau 4 + `2` cartes Niveau 5).

7. **Kit autonome plat `01..06` Datarade, compagnons `.txt`, `s3_upload_manifest.json` & pipeline `15 SVGs` / `14 PNGs` + `174` mini-cartes SVG (`0 %` violet)** :
   - Assemblage mono-portail `100 %` autonome sous `release_v1.0/datarade/` avec arborescence acheteur plate `release_v1.0/datarade/data/{public|private|free_sample}/{territory_slug}/{SKU_ID}/{prefix}_{01..06}_{theme}_{res}[_partNN].{ext}` matérialisée par hardlinks zéro-copie (repli `shutil.copy2` sur `EXDEV`, `0` `../data/`, purge de `release_v1.0/data/` et de tout dossier portail inactif `snowflake`/`databricks`/`carto` en fin de Stage 30, `0` `canonical/`, `0` `rollups/`, `0` `rollup_res8`, `0` `datarade/sql/`, `0` `datarade/notebooks/`).
   - Audits `.txt` compagnons 1:1 (cache inode `(st_dev, st_ino)`), `datarade/manifests/s3_upload_manifest.json` distinguant `artifact_role` (`deliverable` `upload_to_client_s3=true` vs `qa_companion_txt` `upload_to_client_s3=false`, et `portal_kit_doc` dans `release_manifest.json`), et notebook QA opérateur sous `reports/qa_notebooks/executive_demo.ipynb` (`../../datarade/data/free_sample/...`).
   - `15 SVGs` natifs `1600x900` (`12` assets Datarade : `5` éditoriaux `01_layers_res12..04, 06` + `1` `05_map_samples.svg` + `6` `05_map_{territory_slug}.svg`, `0` legacy `05a/05b/05c` + `1` `coverage_map_datarade.svg` + `2` `commercial_lots_map.svg`) + `174` mini-cartes SVG Option A `800x450` (`DataradeSqlSvgMapsMixin`, `docs/business_sql/assets/*.svg`, `< 150 KB`, non rastérisées en PNG) en mode clair B2B (`#F8FAFC`), 100 % YAML (`{...}`, gloses), XML `<![CDATA[...]]>` validés `ET.fromstring()`, `>= 4` `<text>` + `font-family`, double halo `<text>` `#FFFFFF`/`#0F172A` (`0` `paint-order`), saphir `#1E40AF`/`#2563EB` (`0 %` violet, `0` `#CC79A7`/`#332288`/`#882255`), frontières `<clipPath>` + `14` villes, `fill` statiques, sélection exclusive au clic + tooltip CTM, et `14 PNGs` `1600x900` (`< 500 KB`, garde pixel-diff `<text>` Porte 5 éditoriaux + `05_map_*`, garde `hygiene` à `15` fichiers requis Datarade incl. `docs/BUSINESS_USE_CASES_AND_SQL.md`, et porte `flat_portal` avec `SandboxBusinessSqlMixin` validant l'index + `13` fiches `docs/business_sql/`, `174` mini-cartes SVG, les cartes HTML Niveau 1/4/5 `copy-sql-btn`/`a.tbl-link`/`sql-preview-tbl`/`sql-map` et exécutant en DuckDB hors-ligne `100 %` des requêtes B2B dédupliquées `>= 1` ligne) rastérisés/synchronisés en Stage 40 (`sandbox_portals = datarade`) avec ré-indexation SHA-256 des `2` `release_manifest.json` préservant `artifact_role`.

8. **Symétrie `EXP_*`, héritage parent ISO, reproductibilité E2E, gouvernance exclusive `data/pins/exports/commercial_v1_0` & Guide Sandbox** :
   - Nommage symétrique `[dags.exports] run_id_fields` incluant `global.overture_source_dataset`, héritage automatique des métadonnées parent ISO (`ParentPinResolverMixin` + `capsule_lineage.py`, `0` fuite `uccle_churchill` en `COMMERCIAL`).
   - Chaînage E2E complet `reproduce_e2e.sh` (`OVERTURE -> INFRA -> ISO 0-100 -> EXPORTS 10-40 -> Cockpit`), gouvernance exclusive des releases commerciales par `data/pins/exports/commercial_v1_0` (`0` symlink actif legacy ni `.exports_swap.lock` ; protection en cascade 100 % déléguée à `data/pins/` dans `tools/clean_datalake.py`), et validation hors-ligne documentée dans `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`.

## [Harnais Batch — Gouvernance Self-Healing 2 Niveaux ([TOOL-DEVEX-16])]

1. **Récupération bornée à deux niveaux (`Tier-1` déterministe -> `Tier-2` LLM headless)** :
   - Sur exit prématuré (`run`, `qa`, `spawn`, `om_lint`), `run_batch.sh` invoque `tools/batch_scheduler.py heal` (`BatchExitClassifierMixin` + `BatchSelfHealRunnerMixin`), piloté en Fail-Fast par `config/ini/global_dags.ini` `[batch]` (`max_self_heal_attempts = 2`, `0` désactivant Tier-2 ; `self_heal_timeout_sec = 900.0`, surcharge `AGY_SELF_HEAL_TIMEOUT`).
   - **Garde-fous absolus (`0` exception)** : anti-récursion `BATCH_SELF_HEAL_ACTIVE=1`, confinement strict `READ_ONLY` / `READ_ONLY_PLAN` (`git status --porcelain` vide avant et après passe ; `0` auto-heal sur workspace Git sale), respect absolu du contrat Single-Writer (logs dédiés `heal_attempt<k>.log`, jamais d'écriture dans `run_thinking.log` ni `inv_thinking.log`).
   - **Observabilité sans dérive de schéma** : persistance atomique JSONL sous `fcntl.flock` dans `<BATCH_DIR>/self_heal_events.jsonl`, résumée dans `make batch-status` (`🔧 [SELF-HEAL] lot<N>.<M>: T1=... T2=... (...)`), tout en préservant intégralement `BATCH_QUEUE_SCHEMA` (`24` col.) et `BATCH_STATE_SCHEMA` (`13` col.).

## Références Normatives SSOT

- Charte complète (préséance normative) : `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`
- Guide opérateur & QA `geo-sandbox` : `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`
- Runbook diagnostic & self-healing batch AGY : `docs/guides/AGY_BATCH_DEBUGGING_AND_RECOVERY.md`
- Contrat IA & garde-fous fractals : `meta_prompt.yaml`
- Spécifications SSOT : `docs/ssot/yaml/specs/reg/REG_EXP_01.yaml`, `docs/ssot/yaml/specs/reg/REG_EXP_03.yaml`, `docs/ssot/yaml/specs/reg/REG_EXP_04.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_13.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_14.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_15.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_16.yaml`
- Chargeur Fail-Fast & validateur SSOT : `core/utils/config/exports_catalog_loader.py`
- Catalogues CSV & YAML SSOT commerciaux :
  - `config/csv/commercial_territories_cfg.csv`
  - `config/csv/commercial_portal_routing_cfg.csv`
  - `config/csv/commercial_columns_cfg.csv`
  - `config/templates/exports/datarade_business_sql_templates.yaml`
