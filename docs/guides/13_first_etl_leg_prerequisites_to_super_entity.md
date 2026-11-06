# docs/guides/13_first_etl_leg_prerequisites_to_super_entity.md
# VERSION ID: 01

# Guide 13 — Construction du Premier Volet de l'ETL (`ingest_overture_transit` à `topology_face_to_face`) : Prérequis Architecturaux au `SuperEntity Store` et Lecture Différenciée `(Tuple, Entité, Cellule)`

## 1. Architecture du Premier Volet de l'ETL : Pourquoi `build_super_entity_store` ne peut pas Lire Directement les Données Brutes

L'étape **`build_super_entity_store`** a pour mission de construire le graphe urbain consolidé en rattachant chaque adresse (`ADDRESS`) et chaque point d'intérêt (`POI`) à son bâtiment ou site physique d'accueil (`host_building_id`), d'imputer une vocation fonctionnelle aux bâtiments non qualifiés (`imputed_cat`, `semantic_domain`), et de certifier la cohérence de leur desserte routière et ferrée (`topo_match_status`, `topo_flags`, `divisions`)[cite: 4].

Dans les jeux de données bruts Overture Maps et GTFS, cette réconciliation directe est impossible pour quatre raisons structurelles :
1. Les géométries brutes sont exprimées en coordonnées sphériques (`OGC:CRS84`), impropres aux calculs de distance métrique et de projection orthogonale de rayons[cite: 4].
2. Les grands polygones et le réseau routier/ferré traversent de multiples hexagones H3 sans indexation cellulaire commune, ce qui imposerait des jointures spatiales quadratiques $O(N \times M)$ hors mémoire (OOM).
3. Les flux bruts contiennent des objets hors-périmètre, des doublons topologiques (quais multiples d'une même station, parties de bâtiments) et des attributs semi-structurés hétérogènes (`misc`)[cite: 4].
4. Aucune information native ne relie un bâtiment à la rue qui lui fait physiquement face ni à la commune administrative exacte de son hexagone H3[cite: 4].

Le **premier volet de l'ETL** résout méthodiquement ces quatre obstacles à travers **6 étapes séquentielles** qui constituent chacune un prérequis obligatoire à `build_super_entity_store`[cite: 4].

---

## 2. Les 6 Prérequis Stricts de `build_super_entity_store`

### 2.1. Prérequis 1 : `ingest_overture_transit` — Contrat Unifié des 17 Schémas, Confinement `ROI` & Ancrage Scalaire `h3_cell`
* **Ce que fait l'étape** : Extrait les 15 schémas Overture Maps et les 2 schémas GTFS (`transit_stop`, `transit_route`) dans l'emprise de la Zone d'Intérêt active (`olap_contract.roi_bounded = True`), encapsule les attributs métiers dans le `STRUCT misc`, matérialise le booléen normalisé **`has_name`** (`BOOLEAN NOT NULL`) et calcule dès l'origine la cellule d'ancrage scalaire **`h3_cell`** (`BIGINT` Résolution 9)[cite: 4].
* **Pourquoi c'est indispensable pour `build_super_entity_store`** : Garantit que 100 % des entités candidates (bâtiments, adresses, POIs, routes, lignes et arrêts de transport) partagent une clé d'ancrage H3 Res 9 non nulle et un indicateur `has_name` déterministe avant même toute transformation géométrique[cite: 4].

### 2.2. Prérequis 2 : `build_entity_store` — Reprojection Métrique Belge (`EPSG:3812`) & Couverture Topologique (`h3_res8..10`)
* **Ce que fait l'étape** : Reprojette toutes les géométries `OGC:CRS84` vers le système métrique plane Lambert 2008 belge (`GEOMETRY('EPSG:3812')`) et calcule, par polyfill surfacique et segmentisation des contours (`_h3_polygon_wkb_to_cells_udf`), les tableaux d'indexation **`h3_res8`**, **`h3_res9`** et **`h3_res10`** (`BIGINT[]`)[cite: 4].
* **Pourquoi c'est indispensable pour `build_super_entity_store`** :
  1. Les passes d'appariement spatial entre adresses/POIs et bâtiments (`PASS_1_CONTAINS`, proximité métrique `match_distance_m`) exigent une unité métrique plane exacte (`EPSG:3812`)[cite: 4].
  2. Les tableaux `h3_res9` et `h3_res10` permettent de partitionner spatialement les jointures candidat-hôte par cellule H3 commune (et d'évaluer le drapeau `is_h3_fused`) au lieu de tester toutes les géométries de la région[cite: 4].

### 2.3. Prérequis 3 : `build_entity_clipped_store` — Découpage Géométrique aux Frontières H3 Résolution 9
* **Ce que fait l'étape** : Découpe physiquement les géométries étendues aux frontières exactes de chaque hexagone H3 Résolution 9 traversé et attribue à chaque morceau un identifiant de fragment traçable `<parent_id>_<h3_hex>_<idx>` ainsi que le `h3_cell` de l'hexagone correspondant[cite: 4].
* **Pourquoi c'est indispensable pour `build_super_entity_store`** : Un grand bâtiment, un parc (`base_land_use`) ou une ligne ferroviaire (`transit_route`) peut s'étendre sur plusieurs hexagones Res 9 alors que son centroïde global tombe dans un hexagone éloigné d'une entrée secondaire ou d'un POI local. Le découpage garantit que chaque cellule H3 Res 9 dispose de la portion géométrique exacte présente sur son territoire tout en conservant le lien vers l'entité mère via l'identifiant défragmenté[cite: 4].

### 2.4. Prérequis 4 : `filter_entity_store` — Purge Sémantique (`filter_in`) & Consolidation des Entités Sœurs (`siblings_ids`)
* **Ce que fait l'étape** : Filtre chaque thème selon la règle contractuelle `filter_in` de `parquet_contracts.yaml` et les listes blanches `<schema>_filter_values` de `settings.ini`, puis regroupe les entités co-localisées ou redondantes dans le tableau **`siblings_ids`** (`VARCHAR[]`)[cite: 4].
* **Pourquoi c'est indispensable pour `build_super_entity_store`** : Évite que des adresses ou des POIs ne soient rattachés par erreur à des constructions non pertinentes écartées par le filtre métier, et consolide les arrêts ou structures sœurs avant l'assemblage des `super_sites_consolidated`[cite: 4].

### 2.5. Prérequis 5 : `build_division_store` — Maillage Administratif `L1..L5` & Pont `division_h3_res9_bridge`
* **Ce que fait l'étape** : Construit les tables de contours `division_L1..L5_*.parquet` (`EPSG:3812`) et la table de pont cellulaire `division_h3_res9_bridge.parquet` associant chaque cellule `h3_cell` Res 9 aux identifiants et noms bilingues (`name_fr`, `name_nl`, `name`) des niveaux administratifs `L1` à `L5`[cite: 4].
* **Pourquoi c'est indispensable pour `build_super_entity_store`** : Permet d'injecter en **O(1)** (par simple jointure entière sur `h3_cell` avec résolution déterministe `ARG_MIN`) le `STRUCT` **`divisions`** (`locality_fr`, `locality_nl`, `admin_fr`, `municipality_fr`) directement dans chaque ligne de `super_entities_atomic` et `super_sites_consolidated`[cite: 4].

### 2.6. Prérequis 6 : `topology_face_to_face` — Rayons Normaux (`Res 14`) & Relation Façade-Rue (`facing_segments`)
* **Ce que fait l'étape** : Émet des rayons perpendiculaires depuis chaque segment routier qualifié (`face_to_face_rays.parquet`, `ray_pt_3812`, `ray_h3_res14`) et construit pour chaque bâtiment la liste ordonnée des voiries qui lui font face sans obstacle (`face_to_face_store.parquet` : `facing_segments` contenant `segment_id`, `class`, `street_fr`, `street_nl`, `distance_pass`, `distance_m`)[cite: 4].
* **Pourquoi c'est indispensable pour `build_super_entity_store`** : Sans `topology_face_to_face`, `build_super_entity_store` ne connaîtrait que l'inclusion ou la distance euclidienne brute, sans savoir sur quelle rue donne la façade d'un bâtiment[cite: 4]. C'est `face_to_face_store` qui permet à `build_super_entity_store` :
  1. de confronter le nom de rue d'une adresse (`misc.street`) aux odonymes `street_fr` / `street_nl` des `facing_segments` du bâtiment hôte[cite: 4] ;
  2. d'attribuer le statut **`topo_match_status`** (`ADEQUATE_DIRECT`, `ADEQUATE_CORNER`, `SECOND_CURTAIN`, `DIVERGENT_SERVICE_ACCESS`, `ISOLATED_UNMATCHED`)[cite: 4] ;
  3. de peupler le `STRUCT` **`topo_flags`** (`is_face_to_secondary`, `is_facing_road_with_tram`)[cite: 4].

---

## 3. Pourquoi et Comment ces Étapes se Lisent Différemment : Suivi d'un Objet à travers le Prisme `(Tuple, Entité, Cellule)`

Pour comprendre pourquoi les compteurs du Matrix Explorer (`/matrix`) et du Map Workbench (`/`) évoluent d'une étape à l'autre alors qu'ils décrivent le même territoire, suivons le cycle de vie d'**un grand bâtiment résidentiel et commercial d'angle (`bld_1`)** situé à Uccle :
*Son polygone chevauche **2 hexagones H3 Résolution 9** (`c9_a` où se trouve son centroïde, et `c9_b`), absorbe **2 annexes sœurs** (`sib_a`, `sib_b`) au filtrage, fait face à **2 segments routiers** (`Avenue Winston Churchill` en `secondary` et une voie `service`), et héberge **1 adresse** (`addr_1`) et **1 café** (`poi_1`)*[cite: 4].

### 3.1. Lecture Comparative Étape par Étape

| Étape du Premier Volet | Ce que représente le **Tuple (`n_obs`)** | Ce que représente l'**Entité (`n_active`)** | Ce que représente la **Cellule (`n_cells` & Carte)** | Valeurs pour l'exemple `bld_1` |
| :--- | :--- | :--- | :--- | :--- |
| **`1. ingest_overture_transit`** | **1 objet brut Overture** (`geometry` en `OGC:CRS84`, non découpé)[cite: 4]. | **1 objet brut** (`COUNT(*)`, aucune défragmentation ni `siblings_ids`)[cite: 4]. | **Ancrage ponctuel pur** : le bâtiment n'est rattaché qu'à l'unique cellule `h3_cell` (`c9_a`) de son centroïde[cite: 4]. | `Tuple = 1` \| `Entité = 1` \| `Cellule = 1` (`c9_a`) |
| **`2. build_entity_store`** | **1 entité métrique complète** (`geometry` en `EPSG:3812`, non découpée)[cite: 4]. | **1 entité complète** (`COUNT(*)`, `atomic_entity_1_to_1`)[cite: 4]. | **Dualité Comptable vs Spatiale** : `h3_cell = c9_a` (`1` cellule en OLAP 1:1), mais `h3_res9 = [c9_a, c9_b]` permet de l'afficher sur la carte dès qu'on clique sur `c9_a` **ou** `c9_b`[cite: 4]. | `Tuple = 1` \| `Entité = 1` \| `Cellule OLAP = 1` (`2` en couverture carte) |
| **`3. build_entity_clipped_store`** | **2 fragments géométriques** découpés (`bld_1_<hex>_0` dans `c9_a` et `bld_1_<hex>_1` dans `c9_b`)[cite: 4]. | **1 bâtiment parent unique** reconstitué par `COUNT(DISTINCT regexp_replace(id, '_[0-9a-f]+_[0-9]+$', ''))`[cite: 4]. | **Empreinte physique découpée** : chaque fragment possède son propre `h3_cell` (`c9_a` et `c9_b`), donc le bâtiment occupe désormais `2` cellules H3 en OLAP[cite: 4]. | `Tuple = 2` \| `Entité = 1` \| `Cellule = 2` (`c9_a`, `c9_b`) |
| **`4. filter_entity_store`** | **Fragment(s) qualifié(s)** ayant survécu à `filter_in` et porteurs de `siblings_ids = ['sib_a', 'sib_b']`[cite: 4]. | **3 unités actives représentées** (`1` parent défragmenté `+ 2` entités sœurs dans `siblings_ids`)[cite: 4]. | **Cellule(s) H3 qualifiée(s)** : sur la carte, le clic sur le polygone ouvre la popup affichant `Represented Units: 3`[cite: 4]. | `Tuple = 1` (si consolidé) \| `Entité = 3` \| `Cellule = 1` |
| **`5. build_division_store`** | **Couple d'appartenance `(h3_cell, division_id)`** dans le pont `division_h3_res9_bridge`[cite: 4]. | **1 commune unique** (`COUNT(DISTINCT division_id)` = `'01_div_uccle'` $\rightarrow$ `'Uccle'`)[cite: 4]. | **Maillage communal H3 Res 9** superposé aux contours vectoriels `division_L4_locality.parquet` (`division_contour_wkb`)[cite: 4]. | `Tuple = N cellules` \| `Entité = 1` (`Uccle`) \| `Cellule = N` |
| **`6. topology_face_to_face`** | **En `face_to_face_store`** : 1 ligne par bâtiment (`building_id`) jointe à `buildings_building`.<br>**En `face_to_face_rays`** : 1 ligne par point d'impact de rayon[cite: 4]. | **En `face_to_face_store`** : `1` si le bâtiment a au moins une façade routière (`best_pass != 'NONE'`), **`0` s'il est `ISOLATED`**[cite: 4]. | **En `face_to_face_store`** : `h3_cell` Res 9 du bâtiment.<br>**En `face_to_face_rays`** : cellule `ray_h3_res14` projetée vers son parent Res 9 via `h3_to_parent_udf`[cite: 4]. | `Tuple = 1` \| `Entité = 1` (`best_pass='1'`, `corner='2'`) \| `Cellule = 1` |
| **`7. build_super_entity_store`** | **En `super_entities_atomic`** : 3 tuples atomiques (`bld_1`, `addr_1`, `poi_1`).<br>**En `super_sites_consolidated`** : 1 tuple de site consolidé (`site_id = 'bld_1'`)[cite: 4]. | **En `super_entities_atomic`** : nombre d'entités appariées non isolées.<br>**En `super_sites_consolidated`** : `1` car le site contient au moins une adresse ou un POI (`len(addresses) > 0 OR len(pois) > 0`)[cite: 4]. | **Cellule d'ancrage `h3_cell` Res 9** : les géométries WKB n'étant pas dupliquées dans l'étape 18, `fetch_store_upstream_wkb_geojson` rejoint dynamiquement `filter_entity_store` pour les afficher sur la carte[cite: 4]. | `Atomic : Tuple = 3, Entité = 3`<br>`Sites : Tuple = 1, Entité = 1` |

---

## 4. Synthèse Opérationnelle pour l'Audit dans `geo-etl-qa`

Lorsqu'un architecte données ou un auditeur navigue à travers ce premier volet dans `geo-etl-qa`, cette grille de lecture `(Tuple, Entité, Cellule)` lui donne trois règles de diagnostic immédiates[cite: 4] :

1. **Audit de Conservation Entre `ingest_overture_transit` et `build_entity_store`** :
   Sur les thèmes non filtrés, le passage de `OGC:CRS84` à `EPSG:3812` doit conserver `n_obs == n_active` avec un ratio `1:1` strict sur la colonne scalaire `h3_cell`[cite: 4].
2. **Audit du Découpage H3 et de la Fusion Sœur Entre `build_entity_store`, `build_entity_clipped_store` et `filter_entity_store`** :
   * L'augmentation de `n_obs` entre `build_entity_store` et `build_entity_clipped_store` mesure exactement le nombre de coupures géométriques aux frontières H3 Res 9, tandis que **`n_active` reste invariant** grâce à la défragmentation `build_defrag_parent_id_sql`[cite: 4].
   * En `filter_entity_store`, tout écart où `n_active > n_obs` signale immédiatement une fusion topologique réussie dans `siblings_ids` (comme le regroupement des quais `transit_stop` en stations physiques)[cite: 4].
3. **Audit de Convergence dans `build_super_entity_store`** :
   En croisant dans `/matrix` les facteurs `entity_role`, `primary_cat`, `host_target_type`, `match_pass` et `topo_match_status`, l'écart entre le **Tuple (`n_obs`)** et l'**Entité active (`n_active`)** isole en un clic la totalité des objets qui n'ont pas trouvé de support dans le premier volet (`host_target_type IN ('NONE', 'NO_BUILDING')` ou `topo_match_status = 'ISOLATED_UNMATCHED'`), permettant ensuite de les ouvrir dans le Map Workbench (`Open Map`) pour inspecter simultanément leurs polygones WKB, leurs rayons `face_to_face_rays` et leurs attributs `super_sites_consolidated`[cite: 4].