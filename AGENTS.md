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
   - **Datarade** : exactement `3` fiches vitrines chapeaux `PUBLIC_LISTING` (`benelux_fr_de_corridor`, `be_national`, `lu_crossborder_basin`), `8` offres `PRIVATE_OFFER` couvrant les `6` verticales `V1..V6` (dont les `2` bassins FR-BE `dr_eurometropole_v6_crossborder` et `dr_hainaut_ardennes_v6_crossborder`, soit `11` routes Datarade et `27` routes actives), double format `parquet_res12|geoparquet_res9|gpkg_res9|csv_res9`, attributs `lat|lon|country_iso2|street_name`, tarification annuelle transparente `Starts at EUR ... / yr` (`0` `/ purchase`, hiérarchie stricte `Verticale/Bloc < PRO_FULL < ENTERPRISE` : vitrines `4900`/`6900`/`9900 EUR / yr`), `DIRECT_B2B_EULA_TEMPLATE.md`.
   - **Databricks Marketplace** : exclusion absolue des blocs bruts seuls (`B1_SPINE`, `B2_LOCAL`) ; exclusivement produits dérivés lourds (`B5_GTFS_PEAK_TT`, `B4_N1_N2_N3`, `V3_MOBILITY_GTFS`, `V6_CROSSBORDER_BENELUX`, `PRO_FULL`) au format Delta Lake (`delta_res12`, `_delta_log/`), mots-clés pays (`Belgium`, `Luxembourg`, `Benelux`) en tête de titre, `CUSTOM_EULA_DATABRICKS.md`.
   - **CARTO Data Observatory & BYOC** : `GeoParquet 1.1` (`OGC:CRS84`) à `H3 res9`/`res8` + tabulaire `parquet_res12`, catégories cibles `Housing`, `Derived`, `Human Mobility`, motif de titre strict `[Theme] - [Zone] (H3 Resolution X)`, `EULA_CARTO_SPATIAL.md`.

4. **Typage strict `INT32` / `INT64` & `OGC:CRS84` strict** :
   - Types publics autorisés exclusivement dans `{BIGINT, INTEGER, FLOAT, DOUBLE, BOOLEAN, VARCHAR}` (`0` entier non signé `UINT*`/`UTINYINT`/`USMALLINT`, `0` `INT8`/`INT16`/`TINYINT`/`SMALLINT` pour compatibilité stricte Apache Iceberg v2/v3, Delta Lake et PySpark).
   - Référentiel géographique **`OGC:CRS84` strict** (`0` occurrence littérale de CRS legacy banni dans le code, les YAML, les INI et les CSV ; `0` géométrie WKB sur `H3 res12`).
   - `0` colonne interne bannie exposée (`ov_*`, `lineage_*`, `*_3812`, `*_3035`, `magnet_id`, `segment_id`, `div_hash_id`, `anchor_res*`, `street_norm_*`, `house_numbers`, `geometry`, `l1_id..l5_id`, `sncb_rail`, `x_3812`, `y_3812`, `batch_id`, `build_id`, `git_commit`, `opt_a_priority`, `h3_res6_v3`, `overture_v3`).

5. **Partitionnement `territory={slug}` & honnêteté frontalière** :
   - Exactement `10` territoires canoniques définis dans `config/csv/commercial_territories_cfg.csv` (dont le bassin franco-belge `hainaut_namur_ardennes_crossborder` ; `country_iso2` dans `{"*", "BE", "LU"}`, `0` pack national `NL` ou `DE` sur ce millésime).
   - Caveats frontaliers obligatoires et transparents sur les limites du corridor (`49.30N` / `6.95E` / `51.80N` excluant Metz, Nancy, Saarbrücken, Bonn, Rotterdam/Randstad et coupant Cologne).

6. **Livrables éditoriaux copier-coller** :
   - Génération obligatoire des `4` guides opérateur `PUBLISH_PLAYBOOK_SNOWFLAKE.md`, `PUBLISH_PLAYBOOK_DATARADE.md`, `PUBLISH_PLAYBOOK_DATABRICKS.md` et `PUBLISH_PLAYBOOK_CARTO.md` (checklist exacte des facettes UI, blocs texte prêts à coller avec sous-titres uniques `<= 160` car. et comptage dynamique de territoires, séquence d'upload dynamique `Image #1..#N` (`05_map_{territory_slug}.png`, `05_map_samples.png`)), de la matrice globale `MASTER_CATALOG_AND_PRICING_MATRIX.md` (racine capsule) et des `4` matrices portails `{portal}/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md`.

7. **4 kits portails étanches & autonomes, dual notebooks, DDL Enterprise & pipeline 45 SVGs / 44 PNGs (`0 %` violet)** :
   - Assemblage étanche et `100 %` autonome sous `release_v1.0/{snowflake,datarade,databricks,carto}/` avec `{portal}/data/` matérialisé par hardlinks zéro-copie (repli `shutil.copy2` sur `EXDEV`, `0` `../data/`, purge de `release_v1.0/data/` en fin de Stage 30, `0` duplication Parquet, `0` fuite inter-portails, `0` `rollup_res8` non routé hors `required_formats`, `0` `datarade/sql/`, `0` `{datarade,carto}/notebooks/`).
   - Gouvernance dual notebooks : QA opérateur sous `reports/qa_notebooks/executive_demo.ipynb` vs notebooks clients sous `{snowflake,databricks}/notebooks/quickstart_*.ipynb` ; DDL Snowflake Enterprise complet (`PACK_MAGNETS_RES12_ENT`, `PACK_GTFS_TT_RES12_FULL`, `POLES_HIERARCHY_REF`, `SECURE VIEW`).
   - `45 SVGs` natifs `1600x900` (`39` assets courts : `20` éditoriaux `01_layers_res12..04, 06` + `4` `05_map_samples.svg` + `15` `05_map_{territory_slug}.svg`, `0` legacy `05a/05b/05c` + `4` `coverage_map_{portal}.svg` + `2` `commercial_lots_map.svg`) en mode clair B2B (`#F8FAFC`), 100 % YAML (`{...}`, gloses), XML `<![CDATA[...]]>` validés `ET.fromstring()`, `>= 4` `<text>` + `font-family`, double halo `<text>` `#FFFFFF`/`#0F172A` (`0` `paint-order`), saphir `#1E40AF`/`#2563EB` (`0 %` violet, `0` `#CC79A7`/`#332288`/`#882255`), frontières `<clipPath>` + `14` villes, `fill` statiques, sélection exclusive au clic + tooltip CTM, et `44 PNGs` `1600x900` (`< 500 KB`, garde pixel-diff `<text>` Porte 5 éditoriaux + `05_map_*` + `hygiene`) rastérisés/synchronisés en Stage 40 avec ré-indexation SHA-256 des `5` `release_manifest.json`.

8. **Symétrie `EXP_*`, héritage parent ISO, reproductibilité E2E, gouvernance exclusive `data/pins/exports/commercial_v1_0` & Guide Sandbox** :
   - Nommage symétrique `[dags.exports] run_id_fields` incluant `global.overture_source_dataset`, héritage automatique des métadonnées parent ISO (`ParentPinResolverMixin` + `capsule_lineage.py`, `0` fuite `uccle_churchill` en `COMMERCIAL`).
   - Chaînage E2E complet `reproduce_e2e.sh` (`OVERTURE -> INFRA -> ISO 0-100 -> EXPORTS 10-40 -> Cockpit`), gouvernance exclusive des releases commerciales par `data/pins/exports/commercial_v1_0` (`0` symlink actif legacy ni `.exports_swap.lock` ; protection en cascade 100 % déléguée à `data/pins/` dans `tools/clean_datalake.py`), et validation hors-ligne par portail documentée dans `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`.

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
- Catalogues CSV SSOT commerciaux :
  - `config/csv/commercial_territories_cfg.csv`
  - `config/csv/commercial_portal_routing_cfg.csv`
  - `config/csv/commercial_columns_cfg.csv`
