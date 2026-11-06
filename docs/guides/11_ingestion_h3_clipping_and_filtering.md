# docs/guides/11_ingestion_h3_clipping_and_filtering.md
# VERSION ID: 01

# Guide 11 — Socle d'Ingestion, d'Indexation Spatiale, de Découpage H3 et de Filtrage Sémantique (`ingest_overture_transit` à `filter_entity_store`)

## 1. Vue d'Ensemble : Les 4 Étapes Fondatrices du Socle d'Entités (`_THEMATIC_COMPUTED_STAGES`)

Les quatre premières étapes thématiques du DAG (`ingest_overture_transit`, `build_entity_store`, `build_entity_clipped_store` et `filter_entity_store`, regroupées dans la constante `_THEMATIC_COMPUTED_STAGES` de `core/workbench/utils_workbench_dim_groups.py`) transforment les flux bruts Overture Maps et GTFS en un référentiel vectoriel projeté, découpé aux frontières hexagonales H3 Résolution 9 et sémantiquement qualifié[cite: 4].

Tout au long de ces quatre étapes, le référentiel traite la liste canonique des **17 schémas (`OVERTURE_SCHEMAS`)** définie comme Unique Source de Vérité (`[GLOBAL-ARC-12]`) dans `config/settings.py`[cite: 4] :
* **15 schémas Overture Maps** : `addresses_address`, `base_bathymetry`, `base_infrastructure`, `base_land`, `base_land_cover`, `base_land_use`, `base_water`, `buildings_building`, `buildings_building_part`, `divisions_division`, `divisions_division_area`, `divisions_division_boundary`, `places_place`, `transportation_connector`, `transportation_segment`[cite: 4].
* **2 schémas GTFS Transit** : `transit_stop` et `transit_route`[cite: 4].

| Ordre | Clé Primaire (`stage_id`) | Projection Géométrique (`geometry`) | Indexation H3 Physique | Structure de l'Identifiant (`id` / `entity_id`) | Rôle Majeur dans la Chaîne d'Entités |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | `ingest_overture_transit` | `OGC:CRS84` (`is_stage_crs_3812 = False`) | Scalaire `h3_cell` (`BIGINT` Res 9) | Identifiant natif Overture / GTFS (`id`) | Ingestion bornée à la `TOI`, normalisation de `has_name` (`BOOLEAN NOT NULL`), matérialisation de `h3_cell` et encapsulation du `STRUCT misc`[cite: 4]. |
| **2** | `build_entity_store` | `GEOMETRY('EPSG:3812')` (`is_stage_crs_3812 = True`) | Scalaire `h3_cell` + Tableaux `h3_res8`, `h3_res9`, `h3_res10` (`BIGINT[]`) | Identifiant natif (`id` / `entity_id`) | Reprojection métrique en Lambert 2008 belge (`EPSG:3812`) et calcul de la couverture topologique multi-résolution (`Res 8`, `9`, `10`)[cite: 4]. |
| **3** | `build_entity_clipped_store` | `GEOMETRY('EPSG:3812')` découpée par hexagone Res 9 | Scalaire `h3_cell` (du fragment) + Tableaux `h3_res8..10` | Suffixe de fragment `_[0-9a-f]+_[0-9]+$` | Découpage physique des géométries étendues aux frontières des cellules H3 Résolution 9 (1 ligne = 1 fragment cellulaire)[cite: 4]. |
| **4** | `filter_entity_store` | `GEOMETRY('EPSG:3812')` qualifiée | Scalaire `h3_cell` + Tableaux `h3_res8..10` | Identifiant de fragment + tableau `siblings_ids` (`VARCHAR[]`) | Filtrage sur `filter_in` / `<schema>_filter_values` et déduplication/regroupement des entités sœurs dans `siblings_ids`[cite: 4]. |

---

## 2. Évolution Géométrique, Topologique et Sémantique d'une Étape à l'Autre

### 2.1. `ingest_overture_transit` : Confinement ROI, Normalisation `has_name` & Ancrage `h3_cell` Dès la Source
Dans les premières versions du pipeline, l'étape d'ingestion se contentait de déposer des géométries brutes sans index H3 scalaire ni booléen `has_name` normalisé, ce qui obligeait le serveur QA à recalculer des centroïdes à la volée[cite: 4]. Depuis l'introduction du contrat `olap_contract` (Time Capsule v1.41), trois verrous sont appliqués dès `ingest_overture_transit`[cite: 4] :
1. **Confinement Spatial `ROI` Immédiat (`olap_contract.roi_bounded = True`)** : La baseline GTFS nationale et les extractions Overture sont filtrées sur la Zone d'Intérêt active dès `ingest_overture_transit`, éliminant tout résidu national hors-zone[cite: 4].
2. **Matérialisation de la Colonne Scalaire `h3_cell` (`BIGINT` Res 9)** : Chaque entité reçoit dès l'ingestion sa cellule d'ancrage scalaire `h3_cell` en Résolution 9, permettant un `GROUP BY h3_cell` direct sans appel à `ST_Centroid` ni `h3_latlng_to_cell_udf` dans `geo-etl-qa`[cite: 4].
3. **Normalisation Stricte de `has_name` (`BOOLEAN NOT NULL`)** : Le booléen `has_name` est évalué et persisté de manière homogène sur tous les thèmes Overture et GTFS (`transit_stop`, `transit_route`) dès l'ingestion[cite: 4].
4. **Résolution des Noms de Fichiers (`raw_` vs Canonique)** : Dans `core/resolver/utils_stage_discovery.py`, la fonction `extract_schema_key` retire automatiquement le préfixe éventuel `raw_` (`clean_stem = file_stem[4:] if file_stem.startswith("raw_") else file_stem`) ainsi que tout suffixe historique `_{toi_name}` afin d'exposer le nom de schéma canonique (`buildings_building`, `transit_route`, etc.)[cite: 4].

### 2.2. `build_entity_store` : Passage en Projection Métrique `EPSG:3812` & Couverture Topologique `BIGINT[]`
L'étape `build_entity_store` prépare les entités pour les opérations métriques (distances en mètres, rayons normaux, intersections surfaciques) tout en conservant le grain **1 ligne = 1 entité entière non découpée**[cite: 4] :
* **Projection `EPSG:3812`** : Toutes les géométries passent de `OGC:CRS84` vers `GEOMETRY('EPSG:3812')`[cite: 4].
* **Double Représentation H3 (Scalaire Comptable vs Tableaux Topologiques)** :
  * La colonne scalaire **`h3_cell`** (`BIGINT`) identifie l'unique cellule H3 Résolution 9 d'ancrage comptable de l'entité[cite: 4].
  * Les colonnes tableaux **`h3_res8`**, **`h3_res9`** et **`h3_res10`** (`BIGINT[]`), calculées via la logique de polyfill et de segmentisation des contours (`_h3_polygon_wkb_to_cells_udf` dans `core/engine/udfs_h3_polygons.py`), listent l'ensemble des hexagones intersectés par l'emprise géométrique de l'entité[cite: 4].

### 2.3. `build_entity_clipped_store` : Découpage Géométrique H3 Résolution 9 & Traçabilité Parent
Lorsqu'un polygone (`buildings_building`, `base_land_use`) ou une polyligne (`transportation_segment`, `transit_route`) chevauche plusieurs cellules H3 Résolution 9, `build_entity_clipped_store` découpe physiquement la géométrie aux frontières exactes de chaque hexagone Res 9[cite: 4] :
* **Multiplicité des Fragments** : Une entité mère couvrant $k$ hexagones Res 9 est scindée en $k$ lignes distinctes, chacune associée à la géométrie du fragment intersecté et à sa cellule `h3_cell` respective[cite: 4].
* **Marquage de l'Identifiant de Fragment (`_<hex>_<idx>`)** : Pour garantir l'unicité de la clé primaire du fragment tout en préservant la filiation avec l'entité d'origine, chaque fragment reçoit un identifiant suffixé de la forme `<parent_id>_<h3_hex>_<fragment_idx>` (par exemple `'b1_deadbeef_0'` et `'b1_deadbeef_1'`)[cite: 4].

### 2.4. `filter_entity_store` : Qualification Métier (`filter_in`) & Consolidation des Entités Sœurs (`siblings_ids`)
L'étape `filter_entity_store` produit le référentiel d'entités qualifiées qui sert d'entrée directe à toutes les étapes aval (`topology_face_to_face`, `build_super_entity_store`, `build_feature_store`, `build_isochrone_origins`)[cite: 4] :
1. **Filtrage Sémantique Contractuel (`filter_in` & `ini_filter_values`)** :
   * Dans `parquet_contracts.yaml`, chaque contrat de thème déclare l'attribut discriminant `filter_in` (par exemple `filter_in: "misc.subtype"` pour `buildings_building`, ou `""` pour `addresses_address`)[cite: 4].
   * Dans `settings.ini`, la section `[filter_entity_store]` fixe la liste blanche des modalités retenues sous la clé `<schema_key>_filter_values` (ex. `buildings_building_filter_values = ["residential", "commercial"]` ou `addresses_address_filter_values = ["*"]`)[cite: 4].
   * Dans `geo-etl-qa`, `introspect_stage_schema` (`core/resolver/utils_run_resolver.py`) expose ces deux métadonnées dans `StageSchemaMetadata.filter_in` (sans le préfixe `misc.`) et `StageSchemaMetadata.ini_filter_values`[cite: 4].
2. **Consolidation Topologique dans `siblings_ids` (`VARCHAR[]`)** :
   Lorsque plusieurs entités adjacentes ou co-localisées (comme des quais/arrêts d'une même station `transit_stop` ou des parties de bâtiments contiguës) sont fusionnées sous une entité représentante unique, les identifiants des entités absorbées sont conservés dans le tableau **`siblings_ids`** (`VARCHAR[]`)[cite: 4].

---

## 3. Modélisation OLAP 4D, Défragmentation `n_active` & Verrou Taxonomique dans `geo-etl-qa`

### 3.1. Contrat `OlapStageContract` (`atomic_entity_1_to_1`) & Lecture Scalaire Pure
Pour les quatre étapes `ingest_overture_transit`, `build_entity_store`, `build_entity_clipped_store` et `filter_entity_store`, le contrat `OlapStageContract` (`core/resolver/models_contracts.py` et `_resolve_olap_contract` dans `core/resolver/utils_run_resolver.py`) impose[cite: 4] :
* `grain_mode = "atomic_entity_1_to_1"`[cite: 4] ;
* `h3_scalar_col = "h3_cell"` et `h3_native_res = 9`[cite: 4] ;
* `division_join_col = "h3_cell"`[cite: 4] ;
* `allow_array_unnest = False`[cite: 4].

Conformément au garde-fou statique `test_QA_ARC_05_epsg_4326_ban_and_always_xy_guardrail` (`tests/qa_arc/test_QA_ARC_06_guardrails.py`), toute utilisation de `UNNEST(h3_res*)`, `h3_res9[1]` ou `ST_Centroid(...)` est formellement bannie des moteurs SQL du Workbench et du Matrix Explorer (`[QA-WBK-04]`)[cite: 4]. La fonction `resolve_stage_h3_agg_expr` (`core/workbench/utils_workbench_h3_agg_sql.py`) lit directement `h3_cell` (ou projette son parent `h3_to_parent_udf(h3_cell, 8)` lorsque la résolution demandée est `8`)[cite: 4].

### 3.2. Les 4 Dimensions Thématiques par Défaut (`_DEFAULT_THEME_DIMS`) & Verrou Cartésien `dom_1_2`
Dans `core/engine/default_cube_dims.py`, chaque thème Overture/GTFS est doté de ses dimensions analytiques par défaut (allant jusqu'à 4 facteurs combinant le `STRUCT misc`, le booléen `has_name` et la commune `division` issue du pont H3 Res 9)[cite: 4] :
* `buildings_building` / `base_land_use` : `["misc.subtype", "misc.class", "has_name", "division"]`[cite: 4] ;
* `places_place` : `["misc.basic_category", "misc.category", "has_name", "division"]`[cite: 4] ;
* `transportation_segment` : `["misc.class", "misc.subclass", "has_name", "division"]`[cite: 4] ;
* `addresses_address` : `["misc.postcode", "misc.street", "has_name", "division"]`[cite: 4] ;
* `transit_stop` / `transit_route` : `["misc.operator", "misc.route_type", "has_name", "division"]`[cite: 4].

Lorsque l'utilisateur active l'option **`Full Cartesian (Include 0s)`** avec au moins 3 dimensions (`num_dims >= 3`) sur l'une de ces quatre étapes et que les deux premiers facteurs sont des axes taxonomiques (différents de `has_name` et `division`), `_build_domain_ctes_and_predicates` (`core/matrix/utils_matrix_cartesian_domains.py`) active le verrou **`thematic_coupled`** (`[QA-WBK-02]`)[cite: 4] :
* Au lieu d'effectuer un produit cartésien aveugle `dom_1 CROSS JOIN dom_2` (qui croiserait par exemple le `subtype = 'residential'` avec la `class = 'retail'`), le moteur génère la CTE conjointe **`dom_1_2`** (`SELECT dim_1, dim_2 FROM _mtx_base_agg GROUP BY dim_1, dim_2 ORDER BY SUM(n_obs) DESC LIMIT 100`)[cite: 4].
* Seuls les couples taxonomiques `(dim_1, dim_2)` réellement observés dans les données sont ensuite croisés avec `dom_3` (`has_name`) et `dom_4` (`division`) pour révéler les zéros géographiques pertinents[cite: 4].

### 3.3. Défragmentation Analytique : Comment Évoluent `n_obs` et `n_active` de `[00]` à `[12]` ?
Dans `core/workbench/utils_workbench_live_stats_sql.py` (`build_live_stats_sql`), le calcul de **`n_obs`** (`Count (Obs)`) et de **`n_active`** (`Active (Uniq)`) reflète fidèlement la transformation physique des lignes entre `[00]` et `[12]`[cite: 4] :

1. **En `ingest_overture_transit` (`[00]`) et `build_entity_store` (`[10]`)** :
   * Les géométries ne sont pas encore découpées : `n_obs = COUNT(*)` et, en l'absence de `siblings_ids`, `n_active = COUNT(*)`[cite: 4].
2. **En `build_entity_clipped_store` (`[11]`) et `filter_entity_store` (`[12]`)** :
   * `n_obs = COUNT(*)` compte le **nombre de fragments géométriques** présents dans la sélection[cite: 4].
   * Pour éviter de compter plusieurs fois les morceaux d'un même bâtiment ou d'une même route découpée, `build_live_stats_sql` appelle `build_defrag_parent_id_sql` (`core/workbench/utils_workbench_stage_crs.py`), qui retire le suffixe H3 de découpage via `regexp_replace(COALESCE(entity_id, id)::VARCHAR, '_[0-9a-f]+_[0-9]+$', '')`, et y ajoute les entités sœurs fusionnées dans `siblings_ids`[cite: 4] :

```sql
-- Si la colonne siblings_ids est présente (ex. filter_entity_store) :
val_expr = len(COALESCE(siblings_ids, []::VARCHAR[])) + 1
act_expr = COUNT(DISTINCT regexp_replace(COALESCE(entity_id, id)::VARCHAR, '_[0-9a-f]+_[0-9]+$', ''))
         + COALESCE(SUM(len(COALESCE(siblings_ids, []::VARCHAR[]))), 0)

-- Si siblings_ids est absente (ex. build_entity_clipped_store) :
val_expr = 1::BIGINT
act_expr = COUNT(DISTINCT regexp_replace(COALESCE(entity_id, id)::VARCHAR, '_[0-9a-f]+_[0-9]+$', ''))
```

> **Exemple concret vérifié par le test unitaire `test_QA_WBK_01_cube_fast_path_and_live_defragmentation`** (`tests/qa_wbk/test_QA_WBK_01_hybrid_engine.py`) : Lorsqu'un bâtiment `b1` est découpé en deux fragments `'b1_deadbeef_0'` et `'b1_deadbeef_1'` aux côtés d'un bâtiment `'b2'` dans la même cellule H3 Res 9, la requête `LIVE` retourne exactement **`total_obs = 3`** (3 fragments physiques) et **`total_active = 2`** (2 bâtiments parents uniques `b1` et `b2`)[cite: 4].

---

## 4. Synchronisation Cartographique `OGC:CRS84`, Découpage à la Volée (`Clip to H3`) & Mode `FALLBACK`

### 4.1. Détection Automatique du CRS (`is_stage_crs_3812`) et Garde-Fou `[QA-ARC-05]`
Dans `core/workbench/utils_workbench_stage_crs.py`, la fonction `is_stage_crs_3812(stage_id, root_col_map)` gouverne la reprojection cartographique vers MapLibre GL JS[cite: 4] :
* Si `stage_id == "ingest_overture_transit"`, elle retourne **`False`** : les géométries `geometry` sont déjà en `OGC:CRS84` et sont passées directement à `ST_AsGeoJSON(geometry)` sans transformation inutile[cite: 4].
* Si `stage_id` appartient à `("build_entity_store", "build_entity_clipped_store", "filter_entity_store")`, elle retourne **`True`** : `fetch_micro_inspector_geojson` (`core/workbench/utils_workbench_micro.py`) applique alors systématiquement `ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84', true)` avec le 4e argument `always_xy = true` obligatoire et la directive de session `SET geometry_always_xy = true;`, toute référence à `'EPSG:4326'` étant interdite par `[QA-ARC-05]`[cite: 4].

### 4.2. Filtrage Spatial Multi-Résolution, Option `Clip to H3` (`[QA-WBK-11]`) & `represented_count`
Lorsqu'un analyste verrouille des cellules H3 sur la carte dans l'une des étapes `[00]` à `[12]`[cite: 4] :
1. **Filtrage Spatial Hybride (`resolve_stage_h3_sql`)** :
   * Sur `[10]`, `[11]` et `[12]`, où les tableaux `h3_res8`, `h3_res9`, `h3_res10` sont présents, `resolve_stage_h3_sql` (`core/workbench/utils_workbench_sql.py`) utilise `list_contains(h3_res<R>, <cell_int>::BIGINT)` (ou transcode vers la résolution parente/enfant via `h3_to_parent_udf`), ce qui permet de sélectionner toutes les géométries qui **touchent** l'hexagone verrouillé même si leur centroïde `h3_cell` se trouve dans l'hexagone voisin[cite: 4].
2. **Découpage Dynamique aux Frontières H3 (`Clip to H3`)** :
   * Lorsque la case **`Clip to H3`** (`#toggle-clip-h3`) est cochée dans l'interface, `_build_h3_union_wkt` (`core/workbench/utils_workbench_wkb_helpers.py`) construit le polygone WKT `OGC:CRS84` unifié des cellules sélectionnées (`shapely.ops.unary_union`), et DuckDB découpe les géométries à la volée via `ST_Intersection(g_wgs, ST_GeomFromText('<clip_wkt>'))` (`metadata.clipped_to_h3 = True`)[cite: 4].
   * Cette fonctionnalité permet de visualiser sur `build_entity_store` (`[10]`) ou `filter_entity_store` (`[12]`) l'effet exact d'un découpage aux frontières H3 sélectionnées[cite: 4].
3. **Propagation de `represented_count` dans la Popup MapLibre** :
   * Lors de l'extraction GeoJSON dans `fetch_micro_inspector_geojson`, l'expression `len(COALESCE(siblings_ids, []::VARCHAR[])) + 1` est projetée dans la propriété GeoJSON `represented_count` et affichée dans la popup MapLibre sous le libellé **`Represented Units`** (`POPUP_REPRESENTED_UNITS`, ex. `3` unités représentées pour un bâtiment avec 2 `siblings_ids`)[cite: 4].

### 4.3. Résolution Transparente des Capsules Partielles (`CURRENT_RUN` vs `FALLBACK`)
Dans un cycle de développement itératif où une étape amont lourde (telle que `build_entity_store` ou `ingest_overture_transit`) est désactivée (`enabled = False`) pour réutiliser les Parquets d'un run de référence antérieur via `fallback_build_entity_store_dir` dans `settings.ini`, `resolve_stage_directory` (`core/resolver/utils_stage_discovery.py`) résout automatiquement le répertoire cible[cite: 4] :
* Si les fichiers `*.parquet` sont présents dans la Time Capsule courante, `source_type` vaut **`"CURRENT_RUN"`**[cite: 4].
* S'ils proviennent du chemin `*.fallback_<stage_id>_dir` déclaré dans `settings.ini`, `source_type` vaut **`"FALLBACK"`**, et le sélecteur d'étapes de la Top Bar (`qaPopulateStageAndThemeSelectors` dans `web/static/js/qa_common_utils.js`) affiche explicitement **`build_entity_store (FALLBACK)`** tout en maintenant l'ensemble des fonctionnalités d'audit et de cartographie[cite: 4].