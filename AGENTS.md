# AGENTS.md

Ce document complète `meta_prompt.yaml` (règles absolues d'ingénierie, budgets fractals, routage CLI et garde-fous QA) avec les règles métier et produit transversales opposables à tout agent opérant dans `/app`.

## [DAG: exports — Règles Métier & Portails]

1. **Baseline commerciale obligatoire (`benelux_fr_de`) vs `TEST_ONLY`** :
   - Toute release commerciale (`release_v1.0`) destinée aux `4` portails (`Snowflake`, `Datarade`, `Databricks`, `CARTO`) doit impérativement provenir d'un run `ISO` complet certifié sur la baseline **`benelux_fr_de`** (`2,682` tuiles `h3_res6`, `14,968,592` cellules `h3_res12`).
   - Les runs sur emprise réduite (`uccle_churchill`, `brussels`, capsules dev) sont strictement classés **`TEST_ONLY`** (smoke-tests, validation schéma, `geo-sandbox`) et formellement interdits de promotion vers un kit portail commercial.

2. **Hébergement cloud unique au démarrage** :
   - Un seul bucket **AWS S3** (`eu-west-1` ou `eu-central-1`) sert Datarade, les liens signés directs B2B, Snowflake et Databricks.
   - Cloudflare R2 est explicitement écarté au démarrage tant que l'egress mensuel reste `< 1 TB`.

3. **Routage sélectif non-cartésien par portail (`0` règle portail codée en dur en Python)** :
   - Le routage commercial est piloté exclusivement de façon déclarative par `config/csv/commercial_portal_routing_cfg.csv` (jamais d'export générique uniforme `Territoire × Offre × 4 Portails`).
   - **Snowflake Marketplace** : `allow_mcd_eu=false` strict en UE (programme MCD fermé en UE), tables managées / Apache Iceberg + Secure Views (`0` External Table en Listing natif), format `parquet_res12`, `CUSTOM_EULA_SNOWFLAKE.md`.
   - **Datarade** : exactement `3` fiches vitrines chapeaux `PUBLIC_LISTING` (`benelux_fr_de_corridor`, `be_national`, `lu_crossborder_basin`), les `6` verticales `V1..V6` en `PRIVATE_OFFER`, double format `parquet_res12|geoparquet_res9|gpkg_res9|csv_res9`, attributs `lat|lon|country_iso2|street_name`, prix transparent `Starts at EUR ...`, `DIRECT_B2B_EULA_TEMPLATE.md`.
   - **Databricks Marketplace** : exclusion absolue des blocs bruts seuls (`B1_SPINE`, `B2_LOCAL`) ; exclusivement produits dérivés lourds (`B5_GTFS_PEAK_TT`, `B4_N1_N2_N3`, `V3_MOBILITY_GTFS`, `V6_CROSSBORDER_BENELUX`, `PRO_FULL`) au format Delta Lake (`delta_res12`, `_delta_log/`), mots-clés pays (`Belgium`, `Luxembourg`, `Benelux`) en tête de titre, `CUSTOM_EULA_DATABRICKS.md`.
   - **CARTO Data Observatory & BYOC** : `GeoParquet 1.1` (`OGC:CRS84`) à `H3 res9`/`res8` + tabulaire `parquet_res12`, catégories cibles `Housing`, `Derived`, `Human Mobility`, motif de titre strict `[Theme] - [Zone] (H3 Resolution X)`, `EULA_CARTO_SPATIAL.md`.

4. **Typage strict `INT32` / `INT64` & `OGC:CRS84` strict** :
   - Types publics autorisés exclusivement dans `{BIGINT, INTEGER, FLOAT, DOUBLE, BOOLEAN, VARCHAR}` (`0` entier non signé `UINT*`/`UTINYINT`/`USMALLINT`, `0` `INT8`/`INT16`/`TINYINT`/`SMALLINT` pour compatibilité stricte Apache Iceberg v2/v3, Delta Lake et PySpark).
   - Référentiel géographique **`OGC:CRS84` strict** (`0` occurrence littérale de CRS legacy banni dans le code, les YAML, les INI et les CSV ; `0` géométrie WKB sur `H3 res12`).
   - `0` colonne interne bannie exposée (`ov_*`, `lineage_*`, `*_3812`, `*_3035`, `magnet_id`, `segment_id`, `div_hash_id`, `anchor_res*`, `street_norm_*`, `house_numbers`, `geometry`, `l1_id..l5_id`, `sncb_rail`, `x_3812`, `y_3812`, `batch_id`, `build_id`, `git_commit`, `opt_a_priority`, `h3_res6_v3`, `overture_v3`).

5. **Partitionnement `territory={slug}` & honnêteté frontalière** :
   - Exactement `9` territoires canoniques définis dans `config/csv/commercial_territories_cfg.csv` (`country_iso2` dans `{"*", "BE", "LU"}`, `0` pack national `NL` ou `DE` sur ce millésime).
   - Caveats frontaliers obligatoires et transparents sur les limites du corridor (`49.30N` / `6.95E` / `51.80N` excluant Metz, Nancy, Saarbrücken, Bonn, Rotterdam/Randstad et coupant Cologne).

6. **Livrables éditoriaux copier-coller** :
   - Génération obligatoire des `4` guides opérateur `PUBLISH_PLAYBOOK_SNOWFLAKE.md`, `PUBLISH_PLAYBOOK_DATARADE.md`, `PUBLISH_PLAYBOOK_DATABRICKS.md` et `PUBLISH_PLAYBOOK_CARTO.md` (checklist exacte des facettes UI, blocs texte prêts à coller, séquence d'upload `Image #1..#6`).

7. **4 kits portails étanches, dual notebooks, DDL Enterprise & pipeline 30 SVGs / 29 PNGs (`0 %` violet)** :
   - Assemblage étanche sous `release_v1.0/{snowflake,datarade,databricks,carto}/` partageant `release_v1.0/data/` (`0` duplication Parquet, `0` fuite inter-portails, `0` `datarade/sql/`, `0` `{datarade,carto}/notebooks/`).
   - Gouvernance dual notebooks : QA opérateur sous `reports/qa_notebooks/executive_demo.ipynb` vs notebooks clients sous `{snowflake,databricks}/notebooks/quickstart_*.ipynb` ; DDL Snowflake Enterprise complet (`PACK_MAGNETS_RES12_ENT`, `PACK_GTFS_TT_RES12_FULL`, `POLES_HIERARCHY_REF`, `SECURE VIEW`).
   - `30` SVGs natifs `1600x900` XML `<![CDATA[...]]>` validés `ET.fromstring()`, `0 %` violet (`0` `#CC79A7`/`#332288`/`#882255`), `fill` statiques + tooltip CTM, et `29` PNGs `1600x900` (`< 500 KB`) rastérisés/synchronisés en Stage 40 avec ré-indexation SHA-256 des `5` `release_manifest.json`.

8. **Symétrie `EXP_*`, héritage parent ISO, reproductibilité E2E, protection `data/exports/active` & Guide Sandbox** :
   - Nommage symétrique `[dags.exports] run_id_fields` incluant `global.overture_source_dataset`, héritage automatique des métadonnées parent ISO (`ParentPinResolverMixin` + `capsule_lineage.py`, `0` fuite `uccle_churchill` en `COMMERCIAL`).
   - Chaînage E2E complet `reproduce_e2e.sh` (`OVERTURE -> INFRA -> ISO 0-100 -> EXPORTS 10-40 -> Cockpit`), protection en cascade de `data/exports/active` (+ parent ISO) et `data/pins/` dans `tools/clean_datalake.py`, et validation hors-ligne par portail documentée dans `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`.

## Références Normatives SSOT

- Charte complète (préséance normative) : `docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`
- Guide opérateur & QA `geo-sandbox` : `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`
- Contrat IA & garde-fous fractals : `meta_prompt.yaml`
- Spécifications SSOT : `docs/ssot/yaml/specs/reg/REG_EXP_01.yaml`, `docs/ssot/yaml/specs/reg/REG_EXP_03.yaml`, `docs/ssot/yaml/specs/reg/REG_EXP_04.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_13.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_14.yaml`, `docs/ssot/yaml/specs/tool/TOOL_DEVEX_15.yaml`
- Chargeur Fail-Fast & validateur SSOT : `core/utils/config/exports_catalog_loader.py`
- Catalogues CSV SSOT commerciaux :
  - `config/csv/commercial_territories_cfg.csv`
  - `config/csv/commercial_portal_routing_cfg.csv`
  - `config/csv/commercial_columns_cfg.csv`
