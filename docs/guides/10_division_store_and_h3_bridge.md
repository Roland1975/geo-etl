# docs/guides/10_division_store_and_h3_bridge.md
# VERSION ID: 01

# Guide 10 — Référentiel Administratif (`build_division_store` L1..L5) & Pont Spatial Déterministe H3 Résolution 9 (`ARG_MIN`)

## 1. Vue d'Ensemble : Hiérarchie Administrative `L1..L5` et Table de Pont `division_h3_res9_bridge`

Dans un pipeline géospatial traitant des centaines de milliers de bâtiments, d'adresses et de segments routiers (`1 492 634` entités qualifiées sur `brussels`)[cite: 3], déterminer l'appartenance communale ou infra-communale de chaque objet par une jointure géométrique `ST_Intersects` ou `ST_Contains` à la volée serait prohibitif en CPU et en RAM.

L'étape **`build_division_store`** résout ce problème dès l'amont du DAG en séparant le référentiel administratif en deux familles d'artefacts complémentaires ordonnées par `DIVISION_SCHEMA_PRIORITY` (`core/resolver/utils_stage_discovery.py`)[cite: 4] :

1. **La Table de Pont Cellulaire (`division_h3_res9_bridge.parquet` — Priorité `0`)** :
   * **Nature** : Table relationnelle sans géométrie WKB projetant les polygones administratifs sur la grille hexagonale **H3 Résolution 9** (`h3_cell` / `h3_res9` et son parent `parent_h3_cell` en Résolution 8)[cite: 4].
   * **Rôle** : Transformer toute jointure spatiale point-dans-polygone en un simple `LEFT JOIN` entier 64-bit (`BIGINT`) en **O(1)** sur la colonne scalaire `h3_cell`[cite: 4].
2. **Les Tables de Contours Vectoriels par Niveau (`division_L1..L5_*.parquet` — Priorités `1` à `5`)** :
   * **Nature** : Tables GeoParquet contenant les géométries multipolygonales exactes projetées en Lambert 2008 belge (`GEOMETRY('EPSG:3812')`), l'identifiant unique `division_id`, le parent hiérarchique `parent_division_id`, le sous-type Overture (`subtype`) et les libellés multilingues (`name`, `name_fr`, `name_nl`)[cite: 4].

| Priorité UI | Schéma Parquet (`schema_key`) | Niveau (`hierarchy_level`) | Sous-types Overture Typiques (`subtype`) | Contenu Géométrique & Analytique |
| :--- | :--- | :--- | :--- | :--- |
| **`0`** | `division_h3_res9_bridge` | `1..5` (`L1..L5`) | Tous (`country` à `neighborhood`) | Cellules scalaires `h3_cell` (`BIGINT` Res 9) + `parent_h3_cell` (Res 8) + attributs de division (sans colonne `geometry`)[cite: 4]. |
| **`1`** | `division_L1_country` | `1` (`L1`) | `country` | Frontières nationales (`GEOMETRY('EPSG:3812')`)[cite: 4]. |
| **`2`** | `division_L2_region` | `2` (`L2`) | `region` | Régions administratives (ex. Région de Bruxelles-Capitale, Wallonie, Flandre)[cite: 4]. |
| **`3`** | `division_L3_province` / `division_L3_admin` | `3` (`L3`) | `county`, `localadmin` | Provinces et entités administratives de niveau 3 (utilisées en repli automatique si `L4` est absent)[cite: 4]. |
| **`4`** | `division_L4_municipality` / `division_L4_locality` | `4` (`L4`) | `municipality`, `locality` | Communes et localités (niveau par défaut du Cube OLAP : `global.cube_division_level = 4`, ex. `Uccle`)[cite: 4]. |
| **`5`** | `division_L5_neighborhood` | `5` (`L5`) | `neighborhood`, `microhood` | Quartiers infra-communaux et secteurs statistiques[cite: 4]. |

---

## 2. Jointure Administrative Déterministe en O(1) : `ARG_MIN` et Repli `L4 -> L3` (`build_entity_division_live_rel_sql`)

Lorsqu'une requête `LIVE` est exécutée dans `geo-etl-qa` sur l'une des 4 étapes thématiques amont (`ingest_overture_transit`, `build_entity_store`, `build_entity_clipped_store`, `filter_entity_store`), les fichiers Parquet d'entités (`buildings_building`, `addresses_address`, etc.) ne stockent pas en dur le nom de la commune dans chaque ligne : ils portent uniquement leur cellule d'ancrage scalaire **`h3_cell`** (`olap_contract.division_join_col`)[cite: 4].

La résolution dynamique de la dimension **`division`** est assurée par `_discover_run_division_bridge` et `build_entity_division_live_rel_sql` (`core/workbench/utils_workbench_live_rel_sql.py`)[cite: 4].

### 2.1. Cache Mémoire O(1) du Pont et du Niveau de Division (`_discover_run_division_bridge`)
Pour éviter toute latence d'accès disque lors des requêtes interactives[cite: 4] :
1. Le fichier `settings.ini` figé dans la Time Capsule est lu via `parse_capsule_ini` (mis en cache O(1) sur `stat().st_mtime_ns` dans `_CAPSULE_INI_CACHE`) afin d'extraire `global.cube_division_level` (`4` par défaut)[cite: 4].
2. Le chemin physique de `15_build_division_store/division_h3_res9_bridge.parquet` est résolu une seule fois par Run Capsule et mémorisé dans le dictionnaire global `_DIVISION_BRIDGE_CACHE`[cite: 4].

### 2.2. Pourquoi `GROUP BY h3_cell` et `ARG_MIN(..., division_id)` sont Indispensables ?
Dans la table `division_h3_res9_bridge.parquet`, une même cellule `h3_cell` Résolution 9 apparaît sur **plusieurs lignes**[cite: 4] :
* Elle est rattachée simultanément aux différents niveaux hiérarchiques (`L1` pays, `L2` région, `L3` admin, `L4` commune, `L5` quartier)[cite: 4].
* Si l'hexagone H3 chevauche une frontière communale (par exemple entre *Uccle* et *Forest* ou *Ixelles*), il possède plusieurs entrées au même niveau `L4`.

Un `LEFT JOIN` naïf sur `h3_cell` multiplierait le nombre de bâtiments ou d'adresses situés sur les cellules frontalières, brisant immédiatement l'invariant comptable **`MART (Stage 99) == CUBE (Stage 98) == LIVE 1:1 (h3_cell)`**[cite: 4].

Pour garantir une cardinalité strictement **`1:1`** (`1 h3_cell = 1 unique libellé division`), `build_entity_division_live_rel_sql` pré-agrège le pont par `GROUP BY h3_cell` en appliquant trois règles déterministes[cite: 4] :
1. **Normalisation du niveau hiérarchique (`lvl_num`)** : accepte aussi bien le format entier (`4`) que le format préfixé (`'L4'` ou `'l4'`) via `TRY_CAST(regexp_replace(CAST(hierarchy_level AS VARCHAR), '^[Ll]', '') AS INTEGER)`[cite: 4].
2. **Priorité linguistique des libellés (`c_name`)** : sélectionne le premier nom non vide parmi `name_fr`, puis `name_nl`, puis le nom générique `name`[cite: 4].
3. **Élection déterministe par `ARG_MIN` et repli `L4 -> L3`** : si plusieurs divisions de niveau `lvl` (ex. `4`) intersectent la même cellule `h3_cell`, `ARG_MIN(c_name, division_id)` retient de façon reproductible celle dont le `division_id` est lexicographiquement minimal[cite: 4]. Si aucune division de niveau `4` (`locality` / `municipality`) ne couvre la cellule, l'expression bascule automatiquement sur le niveau `3` (`localadmin`), et enfin sur `'<NULL>'`[cite: 4] :

```sql
SELECT
    s.*,
    COALESCE(_div.division, '<NULL>')::VARCHAR AS division
FROM read_parquet('12_filter_entity_store/buildings_building.parquet') s
LEFT JOIN (
    SELECT
        h3_cell::BIGINT AS _div_h3,
        COALESCE(
            ARG_MIN(
                COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), NULLIF(TRIM(name), '')),
                division_id
            ) FILTER (WHERE TRY_CAST(regexp_replace(CAST(hierarchy_level AS VARCHAR), '^[Ll]', '') AS INTEGER) = 4),
            ARG_MIN(
                COALESCE(NULLIF(TRIM(name_fr), ''), NULLIF(TRIM(name_nl), ''), NULLIF(TRIM(name), '')),
                division_id
            ) FILTER (WHERE TRY_CAST(regexp_replace(CAST(hierarchy_level AS VARCHAR), '^[Ll]', '') AS INTEGER) = 3),
            '<NULL>'
        )::VARCHAR AS division
    FROM read_parquet('15_build_division_store/division_h3_res9_bridge.parquet')
    WHERE TRY_CAST(regexp_replace(CAST(hierarchy_level AS VARCHAR), '^[Ll]', '') AS INTEGER) IN (4, 3)
      AND h3_cell IS NOT NULL
      AND h3_cell > 0
    GROUP BY h3_cell
) _div ON COALESCE(s.h3_cell, 0)::BIGINT = _div._div_h3
```

> **Note sur `build_super_entity_store` (`[18]`)** : À partir de l'étape `[18]`, les tables `super_entities_atomic` et `super_sites_consolidated` embarquent directement le `STRUCT` pré-calculé **`divisions`** (`locality_fr`, `locality_nl`, `admin_fr`, `admin_nl`, `municipality_fr`, `municipality_nl`, `name_fr`, `name_nl`)[cite: 4]. `resolve_stage_dimension_sql` (`core/workbench/utils_workbench_schema_sql.py`) lit alors directement ce `STRUCT` sans même avoir besoin de relire `division_h3_res9_bridge.parquet`[cite: 4].

---

## 3. Comportement Analytique de l'Étape `build_division_store` dans `geo-etl-qa`

Lorsque l'utilisateur sélectionne directement l'étape **`build_division_store`** dans la Top Bar du Matrix Explorer (`/matrix`) ou du Map Workbench (`/`), le moteur adapte ses calculs au caractère dual (pont H3 vs polygones `L1..L5`) de cette étape[cite: 4].

### 3.1. Métriques `H3 Cells / Contours` (`n_obs`) vs `Unique Divisions` (`n_active`)
Sur `build_division_store`, les en-têtes de colonnes Tabulator sont renommés par `STAGE_HEADERS` en **`H3 Cells / Contours`** (`n_obs`) et **`Unique Divisions`** (`n_active`)[cite: 4] :
* Dans le **Map Workbench** (`build_live_stats_sql` dans `core/workbench/utils_workbench_live_stats_sql.py`), la détection de `"division_id" in root_col_map` fixe `val_expr = 1::BIGINT` (`n_obs = COUNT(*)`, soit le nombre de couples cellule-division dans le pont) et `act_expr = COUNT(DISTINCT division_id)` (`n_active`, soit le nombre d'entités administratives uniques)[cite: 4].
* Dans le **Matrix Explorer** (`build_live_matrix_distribution_sql` dans `core/matrix/utils_matrix_live_sql.py`), une CTE dédiée **`div_totals`** calcule `CAST(COUNT(DISTINCT CAST(division_id AS VARCHAR)) AS BIGINT) AS n_active` au grain du tuple dimensionnel avant de joindre la distribution par cellule `cell_counts`, garantissant qu'une commune couvrant 500 hexagones Res 9 affiche bien `n_obs = 500`, `n_cells = 500` et `n_active = 1`[cite: 4].

### 3.2. Injection Inverse du Pont H3 sur les Tables `division_L*.parquet` (`_inject_division_bridge_h3_sql`)
Les fichiers de contours vectoriels `division_L1_country.parquet` à `division_L5_neighborhood.parquet` contiennent la colonne `division_id` et la géométrie `geometry` (`EPSG:3812`), mais ne possèdent pas de colonne `h3_cell`[cite: 4].
Pour permettre à l'utilisateur de calculer la distribution spatiale H3 (`n_cells`, `min`, `max`, `avg`, `std`, `med`, `h3_cells`) d'un fichier `division_L4_locality.parquet` en mode `LIVE` dans `/matrix`, la fonction `_inject_division_bridge_h3_sql` (`core/matrix/utils_matrix_live_sql.py`) injecte automatiquement une jointure relationnelle avec `division_h3_res9_bridge.parquet` sur `division_id`[cite: 4] :

```sql
SELECT
    s.* EXCLUDE (geometry),
    b.h3_cell
FROM read_parquet('15_build_division_store/division_L4_locality.parquet') s
JOIN read_parquet('15_build_division_store/division_h3_res9_bridge.parquet') b
  USING (division_id)
```

### 3.3. Filtrage par Niveau `L1..L5` sur le Cube/Mart et Élagage des Zéros Cartésiens
1. **Filtrage Cube/Mart par niveau (`build_cube_or_mart_stage_where`)** :
   Dans le Cube (`[98]`) et le Reduced Mart (`[99]`), l'étape `build_division_store` consolide tous les niveaux avec `hierarchy_level` en `dim_1`[cite: 4]. Lorsqu'un utilisateur sélectionne un schéma spécifique comme `division_L4_municipality`, `build_cube_or_mart_stage_where` (`core/matrix/utils_matrix_agg_helpers.py`) extrait l'entier `4` via la regex `^division_L(\d+)_` et ajoute le prédicat `TRY_CAST(regexp_replace(CAST(dim_1 AS VARCHAR), '^[Ll]', '') AS INTEGER) = 4`[cite: 4].
2. **Élagage des combinaisons cartésiennes à zéro (`post_where`)** :
   Sur un référentiel administratif, croiser cartésiennement chaque `hierarchy_level` (`L1..L5`) avec chaque `subtype` et chaque `name` (ex. `L1` $\times$ `neighborhood` $\times$ `'Uccle'`) n'a aucun sens métier[cite: 4]. C'est pourquoi `build_matrix_cartesian_sql` (`core/matrix/utils_matrix_cartesian_sql.py`) applique la règle d'élagage stricte `[QA-WBK-02]` : `WHERE COALESCE(a.n_obs, 0) > 0` lorsque `stage_id == "build_division_store"`[cite: 4].

---

## 4. Synchronisation Cartographique Hybride (Grille H3 + Contours WKB `L1..L5`) & Introspection au Clic

Dans le Map Workbench (`/`), l'exploration de `build_division_store` offre deux modes de rendu complémentaires et un enrichissement automatique des popups[cite: 4] :

1. **Inspection d'une table de niveau `division_L1..L5_*.parquet` (Rendu WKB Direct)** :
   * Comme la table possède une colonne `geometry` (`GEOMETRY('EPSG:3812')`), `fetch_micro_inspector_geojson` (`core/workbench/utils_workbench_micro.py`) extrait directement les polygones administratifs, les reprojette en `OGC:CRS84` (`ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84', true)`) et applique, si la case **`Clip to H3`** est cochée, le découpage dynamique `ST_Intersection` aux frontières exactes des cellules H3 verrouillées[cite: 4].
2. **Inspection de `division_h3_res9_bridge.parquet` (Superposition Hybride Cellules H3 + Contours `L1..L5`)** :
   * La table de pont n'ayant pas de colonne `geometry`, `fetch_micro_inspector_geojson` délègue le rendu à `fetch_fallback_h3_cells_geojson` (`core/workbench/utils_workbench_cell_geoms.py`)[cite: 4] :
     * **Étape A (Maillage H3)** : Génère les hexagones GeoJSON (`h3_int_to_geojson_feature`) pour chaque cellule distincte du pont correspondant aux filtres actifs[cite: 4].
     * **Étape B (Superposition des frontières WKB `_append_division_bridge_contours`)** : Appelle `_append_division_bridge_contours` (`core/workbench/utils_workbench_wkb_helpers.py`), qui collecte les `division_id` distincts actifs dans le pont, parcourt tous les fichiers `division_L*.parquet` du répertoire `15_build_division_store`, et superpose sur la carte MapLibre leurs contours polygonaux `OGC:CRS84` exacts avec le rôle `feature_role = "division_contour_wkb"`[cite: 4].
3. **Enrichissement Amont au Clic (`_try_upstream_enrichment`)** :
   * Lorsqu'un utilisateur clique sur une entité alors que le schéma actif est `division_h3_res9_bridge`, `_try_upstream_enrichment` (`core/workbench/utils_workbench_entity_details.py`) balaie automatiquement les fichiers `division_L*.parquet` pour récupérer l'intégralité des colonnes scalaires et des attributs `misc.*` de ce `division_id` et les afficher dans la popup MapLibre[cite: 4].