# docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md

# Journal Décisionnel & Stratégie Multi-Portails — `DAG exports` (`geo-etl`)

> **Règle de préséance normative** : Ce document consolide l'ensemble des arbitrages produit, commerciaux et techniques arrêtés après `OM 436` (`data/batches/ISO_20261211_171801_lot211.0/01__436_commercial_exports_architecture_and_blindspots/final_report.md`). En cas de divergence entre une hypothèse initiale (ex. partitionnement `country=BE`, typage `UINT16`, export uniforme sur 4 portails, stockage double R2+S3) et les règles ci-dessous, **les décisions de ce document font foi**.

---

## 1. Thèse Centrale : Équilibre entre les 4 Portails et Pourquoi Éviter une Option Générique

Exporter un bundle générique identique vers Databricks, Snowflake, CARTO et Datarade échouerait sur chacun des canaux pour des raisons structurelles différentes :
- **Sur Databricks**, un export généraliste contenant des tables proches d'Overture Maps est noyé face aux catalogues gratuits déjà publiés par CARTO et TomTom.
- **Sur Snowflake**, un export basé sur des fichiers Parquet externes S3 (`CREATE EXTERNAL TABLE`) n'est pas partageable via un Listing natif, alors que le portail représente un océan bleu sans concurrence directe en Europe de l'Ouest.
- **Sur CARTO**, exposer des polygones `H3 res12` alourdit inutilement les flux SIG et ignore leur convention stricte de nommage ainsi que leurs catégories vides (`Housing`, `Derived`).
- **Sur Datarade**, multiplier les micro-fiches sature immédiatement le plafond de `3` vitrines gratuites (*Commission-only*) et prive les acheteurs BI/SIG non-lakehouse des formats `CSV.gz` et `GeoPackage` sur `H3 res9`/`res8`.

### Complémentarité stratégique des 4 canaux (Entonnoir Commercial)

| Portail | Rôle dans la stratégie d'acquisition | Avantage compétitif de `geo-etl` | Option technique & éditoriale retenue |
| :--- | :--- | :--- | :--- |
| **1. Snowflake Marketplace** *(Priorité #1 — Océan bleu)* | Conversion grands comptes & équipes Data Warehouse déjà équipées (paiement standard Marketplace Stripe Connect ou *Private Listing* avec facturation directe B2B — programme **MCD** exclu en UE). | `0` listing géospatial payant actif sur `BE/LU/FR/NL/DE` ; continuité transfrontalière prête à joindre sans ETL. | **Tables managées / Iceberg (`INT32` strict) + Secure Views** (`Pro Full`, `Enterprise`, `V1_PROPTECH`, `V2_RETAIL` sur `be_national`, `lu_crossborder_basin`, `benelux_fr_de_corridor`) + *On-Demand Auto-Fulfillment*. |
| **2. Datarade** *(Priorité #1 — Acquisition SEO & Leads B2B)* | Génération de leads qualifiés en Europe (PropTech, Retail, Mobilité, Assurance) et ventes directes / offres privées (`0 $` d'abonnement fixe, commission `30%`). | Seule offre européenne unifiant les 3 Régions belges et 13 opérateurs GTFS, 100 % open data sans tracking mobile SDK/bidstream (conformité RGPD native). | **3 fiches vitrines chapeaux** (`benelux_fr_de_corridor`, `be_national`, `lu_crossborder_basin`) + `8` offres `PRIVATE_OFFER` couvrant `V1..V6` (dont les `2` bassins FR-BE `eurometropole_lille_courtrai_tournai` et `hainaut_namur_ardennes_crossborder`, soit `11` routes Datarade sur `27` routes actives) ; double format **`.parquet` (`res12`) + `.csv.gz`/`.gpkg` (`res9`/`res8`)** ; badge *Free sample preview* + prix d'appel affiché. |
| **3. Databricks Marketplace** *(Canal sélectif haute valeur)* | Captation des équipes Data Science / ML travaillant sur Spark & Unity Catalog. | Différenciation stricte par le **calcul dérivé lourd** (matrices multimodales `tt*`, accessibilité GTFS unifiée, scores gravitaires `N1..N3`) impossible à reproduire depuis Overture brut. | **Exclusion** des blocs bruts seuls (`B1_SPINE`, `B2_LOCAL`) ; routage exclusif des produits dérivés (`B5_GTFS_PEAK_TT`, `B4_N1_N2_N3`, `V3_MOBILITY`, `V6_CROSSBORDER`, `Pro Full`) au format **Delta Lake (`_delta_log/`)** avec mots-clés pays en tête de titre. |
| **4. CARTO Data Observatory & BYOC** *(Canal Spatial BI / SIG)* | Pénétration des équipes SIG, géomarketing et urbanisme sous BigQuery / Snowflake / CARTO Workflows. | Comblement des rayons vides (`Housing: 0`, `Derived: 15`) et apport de l'accessibilité multimodale `H3` là où TomTom ne fournit que la vitesse voiture par segment routier. | **Double voie** : templates SQL immédiats pour **CARTO BYOC** (BigQuery/Snowflake) + soumission partenaire Data Observatory en **`GeoParquet 1.1` (`OGC:CRS84`) à `H3 res9`/`res8`** et tabulaire `res12`, titres normés `[Thème] - [Zone] (H3 Resolution X)`. |

---

## 2. Faits Empiriques Collectés sur les 4 Portails (Guides de Paramétrage)

1. **Snowflake Marketplace** :
   - Recherche `Category: Geospatial` + `Pricing: Paid` + `Belgium, France, Germany, Luxembourg, Netherlands` $\rightarrow$ **`0` résultat** (*No Listings*).
   - **Restriction géographique MCD (*Marketplace Capacity Drawdown*)** : le programme MCD est fermé aux fournisseurs et acheteurs de l'UE (`0` listing sur `Belgium +4`) ; ne pas cocher ni promouvoir MCD sur les fiches UE, privilégier le **Free Sample public** + **Private Listing** (facturation directe Peppol/Billit) ou paiement standard Stripe Connect.
   - Filtre géographique multi-pays en logique *OR* : cocher `Belgium` et `Luxembourg` sur leurs fiches respectives suffit à capter les recherches ciblées sans attirer de faux leads sur `FR`/`DE` entiers.
2. **Databricks Marketplace** :
   - Présence de tables gratuites **CARTO (`Overture Maps - Places, Buildings, Divisions, Addresses, Transportation`)** et **TomTom (`Orbis Maps`, `Traffic Stats`, `Traffic Volumes`)** : interdit tout positionnement basé sur la simple redistribution d'Overture.
   - **Absence de filtre pays** dans la barre principale de recherche (`Category: Geospatial`, `Free/Paid` uniquement) : impose d'insérer `Belgium`, `Luxembourg`, `Benelux` dès les premiers mots du titre et de la description courte.
3. **CARTO Data Observatory** :
   - Nomenclature uniforme imposée sur toutes les fiches : **`[Thème] - [Pays/Zone] ([Support spatial])`** (ex. `Sociodemographics - Belgium (H3 Resolution 9)`), accompagnée de la mention `Premium data` et de la cadence (`Quarter`, `Year`, `Snapshot`).
   - Répartition catalogue observée (`472` produits sur `BE/DE/FR/LU/NL`, dont `99` sur `BE` et `68` sur `LU`) : `Demographics (250)` saturé, mais **`Housing (0)`**, **`Derived (15)`** et **`Human Mobility (34)`** largement ouverts.
   - Le standard **`H3 Resolution 9`** est déjà utilisé sur la Belgique et le Luxembourg (`Sociodemographics - Belgium (H3 Resolution 9)`).
4. **Datarade** :
   - Résultats observés (`392` datasets sur `Belgium`, `385` sur `Luxembourg`) dominés par des agrégateurs mondiaux de POI (`SafeGraph`, `Xverum`, `DRAKO`) et de traces mobiles SDK/bidstream (`Unacast`, `Quadrant`, `GapMaps`) facturés `$1,800/mois` à `$20,000/achat`.
   - **Sous-catégories exactes à cibler** sous `Geospatial Data` : `Transit Data`, `Mobility Data`, `Building Footprint Data`, `POI Data`, `GIS Data`, `Location Data`.
   - **Niches `Use Case` à faible concurrence (`2` à `3` produits seulement)** à cocher systématiquement : `Real Estate Analytics` (`2`), `Urban Planning` (`2`), `Transportation Planning` (`2`), `Urban Mobility Analysis` (`3`), `ESG Risk Assessment` (`3`), `ESG Investing` (`2`), `Origin-Destination (O-D) Analysis`, `Data Science` (`3`), `Business Intelligence (BI)` (`3`).
   - **Filtre `Attributes`** : les acheteurs filtrent explicitement par `Latitude` (`lat`), `Longitude` (`lon`), `Country Code Alpha-2` (`country_iso2`), `Address` (`street_name`) — colonnes présentes dans `B1_SPINE`.
   - **Conversion** : les fiches affichant le badge **`Free sample preview`** et une tarification annuelle transparente (**`Starts at EUR X / yr`**, hiérarchie stricte `Verticale/Bloc < PRO_FULL < ENTERPRISE` : vitrines `4900`/`6900`/`9900 EUR / yr`, `0` `/ purchase`) surclassent les fiches masquées derrière `Pricing available upon request`.

---

## 3. Règles d'Implémentation du Routage Portail (`commercial_portal_routing_cfg.csv`) & 4 Kits Portails Étanches

Le `DAG exports` (`Stage 30 : exp_assemble_portal_kits_and_map`) ne génère **pas** une matrice cartésienne aveugle `Territoire × Offre × 4 Portails` ni une arborescence plate mélangée. Il lit `config/csv/commercial_portal_routing_cfg.csv` où chaque ligne définit :
- `territory_slug`, `sku_id`
- `target_portal` (`snowflake`, `datarade`, `databricks`, `carto`)
- `exposure_mode` (`PUBLIC_LISTING`, `PRIVATE_OFFER`, `FREE_SAMPLE`, `BYOC_TEMPLATE`)
- `portal_category`, `portal_use_cases`, `portal_title_template`
- `required_formats` (ex. `parquet_res12` pour Databricks/Snowflake ; `parquet_res12+geoparquet_res9+gpkg_res9+csv_res9` pour Datarade ; `geoparquet_res9+parquet_res12` pour CARTO)
- `eula_template`, `sample_territory_slug`

### Étanchéité & autonomie des 4 kits portails (`release_v1.0/{portal}/`), matrices tarifaires, dual notebooks & DDL Snowflake Enterprise
- **Zéro duplication Parquet (`{portal}/data/` autonome via hardlinks zéro-copie, `0` `../data/`)** : Stage 30 assemble `4` kits `100 %` autonomes et étanches sous `release_v1.0/{snowflake,datarade,databricks,carto}/` matérialisant chacun son propre `{portal}/data/` par hardlinks zéro-copie (repli `shutil.copy2` sur `EXDEV`, purge de `release_v1.0/data/` en fin de Stage 30, `0` référence `../data/`). Chaque kit contient uniquement ses `docs/` (`PUBLISH_PLAYBOOK_*.md`, listing, `PORTAL_OFFERS_AND_PRICING_MATRIX.md` étanche, `CHANGELOG.md` scopé, `DATA_DICTIONARY.csv` filtré sans colonne interne bannie), ses `3` fichiers `legal/`, ses `manifests/` (`territory_boundaries.geojson` `OGC:CRS84` sans micro-trou `< 1e-4 deg²`, `release_manifest.json` indexant le kit + `data/...` strictement aligné sur `required_formats` sans `rollup_res8` non routé, et `databricks/manifests/delta_sharing_config.json` exclusivement), ses scripts `sql/` (`0` `datarade/sql/`), ses assets courts `assets/{01_layers_res12,02_crossborder_5_countries,03_gtfs_13_operators,04_scales_10m_175m,05_map_{territory_slug},05_map_samples,06_build_vs_buy}.svg` (`39` SVGs assets sur les 4 portails, `0` legacy `05a/05b/05c`) et sa carte dédiée `reports/coverage_map_{portal}.svg`. Stage 30 génère également la matrice globale `MASTER_CATALOG_AND_PRICING_MATRIX.md` à la racine de la capsule (`EUR / yr`).
- **Gouvernance dual notebooks (`nbformat 4.5`)** : recette opérateur confinée sous `release_v1.0/reports/qa_notebooks/executive_demo.ipynb` (chemins `../../datarade/data/...`, `0` présence dans les kits clients) vs notebooks clients natifs et autonomes sous `snowflake/notebooks/quickstart_snowflake.ipynb` et `databricks/notebooks/quickstart_databricks.ipynb` (chemins locaux `../data/...`, `0` `notebooks/` sous `carto/` et `datarade/`).
- **DDL Snowflake Enterprise complet** : `snowflake/sql/snowflake_ddl_and_views.sql` déclare 100 % des tables alignées sur `contract_exp_commercial_packs.yaml`, y compris `PACK_MAGNETS_RES12_ENT`, `PACK_GTFS_TT_RES12_FULL`, `POLES_HIERARCHY_REF` et les `SECURE VIEW` (`0` `CREATE EXTERNAL TABLE`).

### Pipeline SVG / PNG natif `1600x900` (`45` SVGs / `44` PNGs, mode clair `#F8FAFC`, `0 %` violet)
En complément des cases à cocher par territoire (`10` lots, sélection exclusive au clic par défaut et cumul via `Shift/Ctrl+clic`, palette saphir `#1E40AF`/`#2563EB`), la carte interactive globale `release_v1.0/reports/commercial_lots_map.svg` (et son miroir `reports/commercial_lots_map.svg`) intègre **`4` boutons de présélection rapide par portail** :
1. *Vue Datarade (3 Fiches Vitrines)*
2. *Vue Snowflake (Enterprise/Pro & Private Listing)*
3. *Vue Databricks (Delta Multimodal)*
4. *Vue CARTO (H3 Res-9 Housing & Mobility)*

L'ensemble des **`45` SVGs** (`39` assets courts : `20` éditoriaux `01_layers_res12`, `02_crossborder_5_countries`, `03_gtfs_13_operators`, `04_scales_10m_175m`, `06_build_vs_buy` × 4 + `4` `05_map_samples.svg` + `15` cartes dissociées `05_map_{territory_slug}.svg`, `0` legacy `05a/05b/05c` + `4` cartes interactives `{portal}/reports/coverage_map_{portal}.svg` + `release_v1.0/reports/commercial_lots_map.svg` et son miroir) respecte un canevas natif `1600x900` (`0` recadrage destructif), un thème clair B2B (`#F8FAFC`), 100 % piloté par YAML (`{...}`, gloses concrètes), une encapsulation XML `<![CDATA[...]]>` validée en Fail-Fast par `ET.fromstring()`, `>= 4` éléments `<text>` + `font-family`, une palette `0 %` violet (`VIOLET_FREE_PALETTE` `10` couleurs menée par `#1E40AF`/`#2563EB`, interdiction de `#CC79A7`, `#332288`, `#882255`), des frontières `<clipPath>` + `14` villes à double empilement `<text>` halo `#FFFFFF`/`#0F172A` (`0` `paint-order`), des `fill`/`fill-opacity` statiques sur 100 % des hexagones (rendu statique/PNG sans masse noire) et un tooltip CTM (`getScreenCTM().inverse()`) avec clamping. En Stage 40, `geo-sandbox` (Porte 5 + `hygiene`) contrôle le rendu texte par pixel-diff sur les infographies éditoriales et les cartes `05_map_*`, rastérise et synchronise atomiquement les **`44` PNGs `1600x900` (`< 500 KB`)** et ré-indexe leurs empreintes SHA-256 dans les **`5` `release_manifest.json`** (racine + 4 portails).

---

## 4. Rappel des Invariants Techniques & FinOps Verrouillés

- **Périmètre produit Phase 1** : `5` blocs orthogonaux `ISO_*` (`B1_SPINE`, `B2_LOCAL`, `B3_MAGNETS`, `B4_N1_N2_N3`, `B5_GTFS_PEAK_TT`) + `V1..V6` + Tiers + Roll-ups `res9`/`res8` (`archetypes` et `n-var` en pause, greffe future `1:1` sur `h3_res12`). Dérivation autonome de `is_xborder_local`, `is_xborder_rail_hub` et `qa_status_code` dans `B1_SPINE` depuis `ISO_*` et `OVERTURE`.
- **Territoires & Honnêteté Frontalière (`territory={slug}`)** : `10` territoires canoniques (`benelux_fr_de_corridor`, `be_national`, `lu_national`, `lu_crossborder_basin`, `eurometropole_lille_courtrai_tournai`, `euregio_meuse_rhin`, `scheldt_brabant_crossborder`, `hainaut_namur_ardennes_crossborder`, `sample_brussels_uccle` ~25k cell., `sample_arlon_lux_border` ~48k cell.). Aucun pack national `NL` ou `DE` sur ce millésime (`BBOX [1.80, 49.30, 6.95, 51.80]` exclut Metz, Nancy, Saarbrücken, Rotterdam et coupe Cologne). Chaque kit inclut le tableau *Geographic Coverage Breakdown* et `manifests/territory_boundaries.geojson` (`OGC:CRS84`).
- **Typage & Formats** : **`INT32` et `INT64` uniquement** (`0` entier non signé `UINT16`/`UTINYINT` et `0` `INT8`/`INT16` pour compatibilité stricte Apache Iceberg v2/v3, PySpark et Delta Lake) ; `OGC:CRS84` strict (`0` occurrence littérale de CRS legacy banni dans code/YAML/INI/CSV) ; `0` géométrie WKB sur `res12` ; chunking Z-Order par tranches de `2,500,000` lignes au-delà de `500 MB`.
- **Orchestration, Reproductibilité & FinOps** :
  - `geo-sandbox` par portail (`Dockerfile.sandbox`, `0 MB` RAM au repos) exécuté en DooD éphémère (`docker run --rm --network none --user 1000:1000 --memory 8g --cpus 8 --portals all`) en Stage 40 avec suite `_internal_qa`, `command_inventory` (5 commandes) et guide opérateur dédié `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`.
  - Nommage symétrique `EXP_*` incluant `global.overture_source_dataset`, héritage automatique des métadonnées du parent ISO (`ParentPinResolverMixin` + `capsule_lineage.py`, `0` fuite `uccle_churchill` en `COMMERCIAL`), chaînage E2E complet `reproduce_e2e.sh` (`OVERTURE -> INFRA -> ISO 0-100 -> EXPORTS 10-40 -> Cockpit`).
  - Socle `data/pins/` (`4` pins canoniques en symlinks relatifs) et gouvernance exclusive des releases commerciales via `data/pins/exports/commercial_v1_0` (`0` symlink actif legacy, protection en cascade 100 % déléguée à `data/pins/` dans `tools/clean_datalake.py` via `CleanWhitelistMixin._collect_whitelist()`).
  - **Hébergement cloud unique au démarrage** : un seul bucket **AWS S3 (`eu-west-1` ou `eu-central-1`)** pour servir Datarade, les liens signés directs, Snowflake et Databricks (Cloudflare R2 écarté au lancement tant que l'egress mensuel reste `< 1 TB`).

---

## 5. Livrables Éditoriaux « Mode d'Emploi Copier-Coller » (`PUBLISH_PLAYBOOK_*.md`)

Pour chaque fiche active définie dans `commercial_portal_routing_cfg.csv`, Stage 30 (`exp_assemble_portal_kits_and_map`) génère un guide opérateur confiné dans chaque kit portail (`{portal}/docs/PUBLISH_PLAYBOOK_{PORTAL}.md` : `PUBLISH_PLAYBOOK_SNOWFLAKE.md`, `PUBLISH_PLAYBOOK_DATARADE.md`, `PUBLISH_PLAYBOOK_DATABRICKS.md`, `PUBLISH_PLAYBOOK_CARTO.md`), la matrice tarifaire scopée `{portal}/docs/PORTAL_OFFERS_AND_PRICING_MATRIX.md` et la matrice globale `MASTER_CATALOG_AND_PRICING_MATRIX.md` à la racine de la capsule, contenant systématiquement :
1. **Checklist exacte des facettes UI** : catégorie, sous-catégories, pays/régions à cocher (et exclusions explicites), `Use Cases` à faible concurrence, `Attributes` (`lat`, `lon`, `country_iso2`, `street_name`), cadence (`Quarterly`), formats, badge `Free sample preview`, tarif annuel transparent (`Starts at EUR X / yr`) et mention explicite du mode de souscription (`Standard Paid` / `Private Listing`, sans `MCD-eligible` en UE).
2. **Blocs texte prêts à coller** : titre accrocheur calibré par portail, sous-titres uniques calibrés (`<= 160` car.), texte d'introduction orienté ROI (*Build vs Buy*), tableau *Geographic Coverage Breakdown* et résumé RGPD.
3. **Séquence d'upload des visuels & échantillons** : ordre dynamique `Image #1..#N` (`{portal}/assets/{01_layers_res12,02_crossborder_5_countries,03_gtfs_13_operators,04_scales_10m_175m,05_map_{territory_slug},05_map_samples,06_build_vs_buy}.png` synchronisés et indexés SHA-256 par Stage 40 + `{portal}/reports/coverage_map_{portal}.png`) et référence du fichier Sample à attacher.

---

## 6. Pérennisation Transversale (Règles Métier, Meta-Prompt `agy` & Garde-Fous)

Afin que ces règles survivent à toutes les sessions `agy` futures sans dépendre de `tmp/`, le dépôt ancre 5 artefacts permanents :
1. **Charte versionnée (`docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`)** : promotion pérenne du présent journal décisionnel dans `docs/architecture/`.
2. **Guide Opérateur Sandbox (`docs/guides/GEO_SANDBOX_TEST_GUIDE.md`)** : référence complète des 5 commandes, de la matrice des portes par portail, du schéma `sandbox_validation_report.json`, des codes d'erreur `[REG-EXP-04]` et de la QA SVG/PNG.
3. **Meta-Prompt & Directives `agy` (`AGENTS.md` + `meta_prompt.yaml`)** : bloc normatif transversal **`[DAG: exports — Règles Métier & Portails]`** imposant à tout agent futur : (a) le routage sélectif par portail (`commercial_portal_routing_cfg.csv`, 4 kits `100 %` autonomes `{portal}/data/` par hardlinks zéro-copie, `0` `../data/`, `0` `rollup_res8` non routé, tarification annuelle `EUR / yr` + matrices `MASTER_CATALOG_AND_PRICING_MATRIX.md` / `PORTAL_OFFERS_AND_PRICING_MATRIX.md`), (b) le typage strict `INT32`/`INT64` (`0` entier non signé / `INT8` / `INT16`), (c) `OGC:CRS84` strict (`0` CRS legacy banni, `0` micro-trou `< 1e-4 deg²` GeoJSON), (d) le partitionnement `territory={slug}` et l'honnêteté frontalière (`0` pack national `NL`/`DE` sur ce millésime), (e) la génération des `PUBLISH_PLAYBOOK_{portal}.md` (`Image #1..#N`, sous-titres uniques `<= 160` car.), dual notebooks, DDL Enterprise et pipeline `45` SVGs / `44` PNGs mode clair `#F8FAFC` sans violet (100 % YAML, `05_map_*`, frontières `<clipPath>`, `14` villes à double halo `<text>` `0` `paint-order`, pixel-diff Gate 5 sur éditoriaux + `05_map_*`), et (f) la symétrie `EXP_*`, l'héritage parent ISO (`0` `uccle_churchill` en `COMMERCIAL`), `reproduce_e2e.sh` et la gouvernance exclusive `data/pins/exports/commercial_v1_0`.
4. **Configuration déclarative Fail-Fast** : `config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv`, `config/csv/commercial_columns_cfg.csv`, `config/ini/exports_dag.ini` et `config/ini/exp_*.ini` comme unique source de vérité (zéro règle portail codée en dur dans les stages Python).
5. **Tests d'invariants (`tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py`)** : validation statique en `make check-q` de l'intégrité référentielle des CSV de routage, de la tarification annuelle `EUR / yr`, de l'absence de CRS legacy banni / `UINT16` / violet Stage 30, de la présence de `docs/guides/GEO_SANDBOX_TEST_GUIDE.md`, de la symétrie `[dags.exports] run_id_fields`, de la gouvernance exclusive `data/pins/exports/commercial_v1_0` (`0` symlink actif legacy) et de la conformité des gabarits de titres par portail (ex. syntaxe CARTO `[Thème] - [Zone] (H3 Resolution X)`).

---

## 7. Alignement Commercial sur la Baseline (`benelux_fr_de`) vs Runs de Test

* **Baseline commerciale obligatoire (`benelux_fr_de`)** : tout assemblage commercial (`release_v1.0`) destiné aux 4 portails (`Snowflake`, `Datarade`, `Databricks`, `CARTO`) doit impérativement provenir d'un run `ISO` complet sur la baseline **`benelux_fr_de`** (les lots territoriaux `be_national`, `lu_crossborder_basin`, `benelux_fr_de_corridor` et les aperçus gratuits étant découpés depuis cette même baseline certifiée).
* **Runs sur surface réduite = tests uniquement (`TEST_ONLY`)** : les exécutions sur emprise réduite (`uccle_churchill`, `brussels`, capsules de dev) sont strictement réservées à la validation technique (smoke-tests, vérifications de schéma, `geo-sandbox`). Le preflight (`exports_preflight_guard.py`) et `AGENTS.md` interdisent leur promotion vers un kit portail commercial.
