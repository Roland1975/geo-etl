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
| **2. Datarade** *(Priorité #1 — Acquisition SEO & Leads B2B)* | Génération de leads qualifiés en Europe (PropTech, Retail, Mobilité, Assurance) et ventes directes / offres privées (`0 $` d'abonnement fixe, commission `30%`). | Seule offre européenne unifiant les 3 Régions belges et 13 opérateurs GTFS, 100 % open data sans tracking mobile SDK/bidstream (conformité RGPD native). | **3 fiches vitrines chapeaux** (`benelux_fr_de_corridor`, `be_national`, `lu_crossborder_basin`) avec `V1..V6` en options privées ; double format **`.parquet` (`res12`) + `.csv.gz`/`.gpkg` (`res9`/`res8`)** ; badge *Free sample preview* + prix d'appel affiché. |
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
   - **Conversion** : les fiches affichant le badge **`Free sample preview`** et un tarif transparent (**`Starts at €X / purchase`**) surclassent les fiches masquées derrière `Pricing available upon request`.

---

## 3. Règles d'Implémentation du Routage Portail (`commercial_portal_routing_cfg.csv`)

Le `DAG exports` (`Stage 30 : exp_assemble_portal_kits_and_map`) ne génère **pas** une matrice cartésienne aveugle `Territoire × Offre × 4 Portails`. Il lit `config/csv/commercial_portal_routing_cfg.csv` où chaque ligne définit :
- `territory_slug`, `sku_id`
- `target_portal` (`snowflake`, `datarade`, `databricks`, `carto`)
- `exposure_mode` (`PUBLIC_LISTING`, `PRIVATE_OFFER`, `FREE_SAMPLE`, `BYOC_TEMPLATE`)
- `portal_category`, `portal_use_cases`, `portal_title_template`
- `required_formats` (ex. `parquet_res12` pour Databricks/Snowflake ; `parquet_res12+geoparquet_res9+gpkg_res9+csv_res9` pour Datarade ; `geoparquet_res9+parquet_res12` pour CARTO)
- `eula_template`, `sample_territory_slug`

### Ajustements obligatoires dans la carte interactive (`commercial_lots_map.svg`)
En complément des cases à cocher par territoire (`9` lots), le panneau latéral JS intègre **`4` boutons de présélection rapide par portail** permettant d'inspecter instantanément l'emprise et le poids disque de chaque vitrine :
1. *Vue Datarade (3 Fiches Vitrines)*
2. *Vue Snowflake (Enterprise/Pro & Private Listing)*
3. *Vue Databricks (Delta Multimodal)*
4. *Vue CARTO (H3 Res-9 Housing & Mobility)*

---

## 4. Rappel des Invariants Techniques & FinOps Verrouillés

- **Périmètre produit Phase 1** : `5` blocs orthogonaux `ISO_*` (`B1_SPINE`, `B2_LOCAL`, `B3_MAGNETS`, `B4_N1_N2_N3`, `B5_GTFS_PEAK_TT`) + `V1..V6` + Tiers + Roll-ups `res9`/`res8` (`archetypes` et `n-var` en pause, greffe future `1:1` sur `h3_res12`). Dérivation autonome de `is_xborder_local`, `is_xborder_rail_hub` et `qa_status_code` dans `B1_SPINE` depuis `ISO_*` et `OVERTURE`.
- **Territoires & Honnêteté Frontalière (`territory={slug}`)** : `9` territoires canoniques (`benelux_fr_de_corridor`, `be_national`, `lu_national`, `lu_crossborder_basin`, `eurometropole_lille_courtrai_tournai`, `euregio_meuse_rhin`, `scheldt_brabant_crossborder`, `sample_brussels_uccle` ~25k cell., `sample_arlon_lux_border` ~48k cell.). Aucun pack national `NL` ou `DE` sur ce millésime (`BBOX [1.80, 49.30, 6.95, 51.80]` exclut Metz, Nancy, Saarbrücken, Rotterdam et coupe Cologne). Chaque kit inclut le tableau *Geographic Coverage Breakdown* et `manifests/territory_boundaries.geojson` (`OGC:CRS84`).
- **Typage & Formats** : **`INT32` et `INT64` uniquement** (`0` entier non signé `UINT16`/`UTINYINT` et `0` `INT8`/`INT16` pour compatibilité stricte Apache Iceberg v2/v3, PySpark et Delta Lake) ; `OGC:CRS84` strict (`0` occurrence littérale `EPSG:4326` dans code/YAML/INI/CSV) ; `0` géométrie WKB sur `res12` ; chunking Z-Order par tranches de `2,500,000` lignes au-delà de `500 MB`.
- **Orchestration & FinOps** :
  - `geo-sandbox` (`Dockerfile.sandbox`, `0 MB` RAM au repos) exécuté en DooD éphémère (`docker run --rm --network none --memory 8g`) en Stage 40 du `DAG exports`.
  - Chantier transverse indépendant `data/pins/` (symlinks relatifs + protection en cascade dans `tools/clean_datalake.py`).
  - **Hébergement cloud unique au démarrage** : un seul bucket **AWS S3 (`eu-west-1` ou `eu-central-1`)** pour servir Datarade, les liens signés directs, Snowflake et Databricks (Cloudflare R2 écarté au lancement tant que l'egress mensuel reste `< 1 TB`).

---

## 5. Livrables Éditoriaux « Mode d'Emploi Copier-Coller » (`PUBLISH_PLAYBOOK_*.md`)

Pour chaque fiche active définie dans `commercial_portal_routing_cfg.csv`, Stage 30 (`exp_assemble_portal_kits_and_map`) génère un guide opérateur prêt à copier-coller dans les formulaires web des 4 portails (`docs/PUBLISH_PLAYBOOK_SNOWFLAKE.md`, `docs/PUBLISH_PLAYBOOK_DATARADE.md`, `docs/PUBLISH_PLAYBOOK_DATABRICKS.md`, `docs/PUBLISH_PLAYBOOK_CARTO.md`) contenant systématiquement :
1. **Checklist exacte des facettes UI** : catégorie, sous-catégories, pays/régions à cocher (et exclusions explicites), `Use Cases` à faible concurrence, `Attributes` (`lat`, `lon`, `country_iso2`, `street_name`), cadence (`Quarterly`), formats, badge `Free sample preview`, prix d'affichage (`Starts at €X`) et mention explicite du mode de souscription (`Standard Paid` / `Private Listing`, sans `MCD-eligible` en UE).
2. **Blocs texte prêts à coller** : titre accrocheur calibré par portail, sous-titre court (`<= 160` car.), texte d'introduction orienté ROI (*Build vs Buy*), tableau *Geographic Coverage Breakdown* et résumé RGPD.
3. **Séquence d'upload des visuels & échantillons** : ordre exact `Image #1..#6` (`assets/01..06_*.png` avec `05_territory_coverage_map.png` en tête) et référence du fichier Sample à attacher.

---

## 6. Pérennisation Transversale (Règles Métier, Meta-Prompt `agy` & Garde-Fous)

Afin que ces règles survivent à toutes les sessions `agy` futures sans dépendre de `tmp/`, le **Lot E1** doit ancrer 4 artefacts permanents dans le dépôt :
1. **Charte versionnée (`docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md`)** : promotion pérenne du présent journal décisionnel dans `docs/architecture/` (référencé dans l'index documentaire du dépôt).
2. **Meta-Prompt & Directives `agy` (`AGENTS.md` + templates `inv`/`run` le cas échéant)** : ajout d'un bloc normatif transversal **`[DAG: exports — Règles Métier & Portails]`** imposant à tout agent futur : (a) le routage sélectif par portail (`commercial_portal_routing_cfg.csv`, jamais d'export générique uniforme), (b) le typage strict `INT32`/`INT64` (`0` entier non signé / `INT8` / `INT16`), (c) `OGC:CRS84` strict (`0` `EPSG:4326`), (d) le partitionnement `territory={slug}` et l'honnêteté frontalière (`0` pack national `NL`/`DE` sur ce millésime), et (e) la génération des `PUBLISH_PLAYBOOK_{portal}.md` copier-coller.
3. **Configuration déclarative Fail-Fast** : `config/csv/commercial_territories_cfg.csv`, `config/csv/commercial_portal_routing_cfg.csv` et `config/ini/exports.ini` comme unique source de vérité (zéro règle portail codée en dur dans les stages Python).
4. **Tests d'invariants (`tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py`)** : validation statique en `make check-q` de l'intégrité référentielle des CSV de routage, de l'absence de `EPSG:4326` / `UINT16`, et de la conformité des gabarits de titres par portail (ex. syntaxe CARTO `[Thème] - [Zone] (H3 Resolution X)`).

---

## 7. Alignement Commercial sur la Baseline (`benelux_fr_de`) vs Runs de Test

* **Baseline commerciale obligatoire (`benelux_fr_de`)** : tout assemblage commercial (`release_v1.0`) destiné aux 4 portails (`Snowflake`, `Datarade`, `Databricks`, `CARTO`) doit impérativement provenir d'un run `ISO` complet sur la baseline **`benelux_fr_de`** (les lots territoriaux `be_national`, `lu_crossborder_basin`, `benelux_fr_de_corridor` et les aperçus gratuits étant découpés depuis cette même baseline certifiée).
* **Runs sur surface réduite = tests uniquement (`TEST_ONLY`)** : les exécutions sur emprise réduite (`uccle_churchill`, `brussels`, capsules de dev) sont strictement réservées à la validation technique (smoke-tests, vérifications de schéma, `geo-sandbox`). Le preflight (`exports_preflight_guard.py`) et `AGENTS.md` interdisent leur promotion vers un kit portail commercial.
