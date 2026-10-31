# docs/guides/05_guide_super_entity_store_et_topology_status.md
# VERSION ID: 01

# GUIDE 05 — Architecture du `super_entity_store` (`[18]`), Taxonomie `topology_status` & Traçabilité Multi-Parquets

Ce guide documente le fonctionnement de l'étape de réconciliation topologique et fonctionnelle **`[18] build_super_entity_store`**, la signification exacte des statuts de qualification (`topology_status`) et la méthode permettant de retrouver ou croiser ces informations dans les fichiers Parquet à chaque étape du pipeline (`[12]` $\rightarrow$ `[99]`).

---

## 1. Particularités Architecturales de `[18] build_super_entity_store`

Contrairement aux étapes purement géométriques (`[10]`, `[11]`, `[12]`), l'étape `[18]` opère une **réconciliation relationnelle tripartite** entre :
1. **Le Bâti Hôte** (`buildings_building` qualifié par `[16] topology_face_to_face`).
2. **Les Adresses & POI** (`addresses_address`, `places_place`, `infrastructure`, `land_use` issus de `[12] filter_entity_store`).
3. **Le Réseau Routier** (`transportation_segment` et les rayons de façade de `[16]`).

Pour répondre simultanément aux besoins d'audit unitaire (1:1) et d'analyse de sites urbains consolidés (1:N), l'étape `[18]` produit **deux tables Parquet distinctes** :

| Fichier Parquet (`18_build_super_entity_store/`) | Grain | Volume (Réf. Uccle) | Rôle Fonctionnel |
| :--- | :--- | :--- | :--- |
| **`super_entities_atomic.parquet`** | **Entité Atomique (`1:1`)** | `31 792` lignes | Chaque entité qualifiée conserve son `entity_id` unique et hérite de son bâtiment hôte (`host_building_id`), de son segment routier de référence (`best_segment_id`) et de son diagnostic (`topology_status`). |
| **`super_sites_consolidated.parquet`** | **Site Consolidé (`1:N`)** | `5 655` lignes | Regroupement par bâtiment hôte ou ancre spatiale (`site_id`), agrégeant les compteurs de POI, d'adresses et de fonctions présentes au sein d'une même enveloppe bâtie. |

### Particularités Clés de `super_entities_atomic.parquet` :
* **Rattachement `host_building_id`** :
  * Pour un bâtiment (`entity_type = 'building'`), `host_building_id` est égal à son propre `entity_id`.
  * Pour une adresse ou un POI (`place`), `host_building_id` pointe vers le polygone `building` qui le contient (ou le bâtiment le plus proche dans le rayon d'appariement).
  * **Cas sans bâtiment hôte** (~`3,72 %` sur Uccle) : Les entités de plein air (arrêts de bus sur trottoir, bornes en voirie, parcs, adresses sur parcelles non bâties) ont `host_building_id = NULL` mais possèdent tout de même un rattachement routier (`best_segment_id`).
* **Distance d'appariement (`match_distance_m`)** :
  * Mesure la distance euclidienne (en mètres, `EPSG:3812`) entre l'entité et son segment routier de référence.
  * Valeur sentinelle : **`-1.0`** lorsque l'entité est totalement isolée (`best_segment_id IS NULL`, ~`5,21 %` sur Uccle).

---

## 2. Taxonomie Complète de `topology_status`

La colonne `topology_status` (`VARCHAR NOT NULL`) synthétise le degré de cohérence entre la position géométrique de l'entité, les rayons de façade du bâtiment (`[16]`) et la hiérarchie routière :

| Valeur `topology_status` | Priorité / Qualité | Signification Métier & Géométrique |
| :--- | :--- | :--- |
| **`CONFIRMED_PRIMARY`** | Haute (Nominal) | L'entité (ou son bâtiment hôte) fait directement face à sa voirie carrossable principale en premier rideau, avec concordance directe sur le segment élu (`best_segment_id`). |
| **`CONFIRMED_SECONDARY_CORNER`** | Haute (Parcelle d'angle) | Le bâtiment est situé à un carrefour (`corner_cardinality >= 2` dans `[16]`) et donne sur plusieurs rues nommées ; l'entité est rattachée à l'une des façades secondaires confirmées par les rayons H3 Res 14. |
| **`DIVERGENT_SERVICE_ACCESS`** | Moyenne (Accès dissocié) | Le tronçon physiquement le plus proche (Passe 1) est une voie mineure ou piétonne (`service`, `footway`, `path`, `cycleway`, `track`), mais l'algorithme a pu rétablir le rattachement sur la vraie rue carrossable située en arrière-plan (Passe 2 à 4). |
| **`FALLBACK_PROXIMITY`** | Basse (Repli spatial) | Aucun rayon de façade direct n'a confirmé la relation (ex. POI hors bâti ou bâtiment à géométrie complexe), mais un segment routier a été trouvé par proximité géométrique dans le rayon de tolérance. |
| **`ISOLATED_UNMATCHED`** | Sentinelle (Isolé) | L'entité (ou le bâtiment en cœur d'îlot / fond de parc) n'intersecte aucun segment routier dans les 4 passes de distance. `best_segment_id` vaut `NULL` et `match_distance_m` vaut `-1.0`. |

---

## 3. Comment Retrouver ces Valeurs dans les Parquets selon l'Étape Envisagée

Une même réalité topologique change de représentation physique (tableaux de structs, colonnes scalaires, compteurs ou booléens aplatis) au fur et à mesure que l'on progresse dans le DAG.

### Matrice de Traçabilité Multi-Étapes

| Étape du Pipeline | Fichier Parquet Cible | Clé de Jointure / Grain | Où et comment retrouver l'information topologique ? |
| :--- | :--- | :--- | :--- |
| **`[12]` `filter_entity_store`** | `12_filter_entity_store/*.parquet` | `entity_id` + `h3_cell` (Fragment Res 9) | Pas encore de `topology_status`. Contient `siblings_ids` (`VARCHAR[]`) permettant de relier les fragments H3 Res 9 d'un même bâtiment ou site. |
| **`[16]` `topology_face_to_face`** | `table_a_ray_casting.parquet` | `(building_id, ray_h3_res14, segment_id)` | Traces brutes des rayons H3 Res 14 (`distance_pass` de `1` à `4`, `segment_class`). Utile pour diagnostiquer pourquoi un bâtiment a touché un `footway` en Passe 1. |
| **`[16]` `topology_face_to_face`** | `table_b_face_to_face_store.parquet` | `building_id` (`1:1` Bâtiment) | Colonnes `best_segment_id`, `best_pass` (`1..4` ou `-1`), `corner_cardinality`, `facing_segments` (`STRUCT[]`), `is_facing_residential`, `is_facing_road_with_tram`, `is_facing_road_with_bus`. |
| **`[18]` `build_super_entity_store`** | `super_entities_atomic.parquet` | `entity_id` (`1:1` Entité) | **Source canonique** de `topology_status`, `host_building_id`, `best_segment_id`, `match_distance_m` et `h3_cell` (scalaire Res 9). |
| **`[18]` `build_super_entity_store`** | `super_sites_consolidated.parquet` | `site_id` (`1:1` Site / Bâtiment hôte) | Vue agrégée par site : conserve le `topology_status` dominant du site, le `best_segment_id` et les compteurs d'entités hébergées (`n_addresses`, `n_places`). |
| **`[51]` `build_context_store_res10`** | `context_store_res10.parquet` | `h3_cell` (Cellule H3 Res 10) | Dans la colonne `topology_type` (`STRUCT`) : les statuts et passes sont projetés en booléens (`has_pass_1..4`, `is_facing_residential`, `is_corner_building`, `is_facing_road_with_tram/bus`). |
| **`[52]` `build_wide_feature_table_res11`** | `wide_feature_table_res11.parquet` | `h3_cell` (Cellule H3 Res 11) | Colonnes booléennes aplaties à la racine (`has_pass_1..4`, `is_face_to_residential`, etc.) héritées du parent Res 10. |
| **`[98]` `map_res8_cube`** | `datamart_res8_cube_res9.parquet` | `(macro_cell_res8, h3_cell, stage_id, report_id)` | Filtrer sur `stage_id = 'build_super_entity_store'` : la dimension `topology_status` est directement stockée dans les axes dimensionnels du cube avec sa mesure `n_obs`. |
| **`[99]` `reduce_res8_reports`** | `reduced_reports_datamart.parquet` | `(macro_cell_res8, stage_id, report_id)` | Agrégation finale par macro-cellule H3 Res 8 et par division administrative (visible en clair dans `report_build_super_entity_store.txt`). |

---

## 4. Requêtes DuckDB Types pour l'Investigation et le Debug

### A. Retrouver à la fois le diagnostic `[18]` et le détail des segments `[16]` d'un bâtiment
Pour comprendre pourquoi une entité a reçu le statut `DIVERGENT_SERVICE_ACCESS` ou `CONFIRMED_SECONDARY_CORNER`, joignez `super_entities_atomic` (`[18]`) et `table_b_face_to_face_store` (`[16]`) via `host_building_id = building_id` :

    SELECT
        se.entity_id,
        se.entity_type,
        se.entity_subtype,
        se.topology_status,
        se.match_distance_m,
        se.best_segment_id AS super_best_segment,
        f2f.best_pass,
        f2f.corner_cardinality,
        f2f.facing_segments
    FROM read_parquet('data/runs/<run_id>/18_build_super_entity_store/super_entities_atomic.parquet') se
    LEFT JOIN read_parquet('data/runs/<run_id>/16_topology_face_to_face/table_b_face_to_face_store.parquet') f2f
        ON se.host_building_id = f2f.building_id
    WHERE se.topology_status = 'DIVERGENT_SERVICE_ACCESS'
    LIMIT 20;

### B. Croiser les entités atomiques (`[18]`) avec le `wide_feature_table_res11` (`[52]`)
Pour vérifier comment une entité de `[18]` (indexée en H3 Res 9 dans `h3_cell`) se projette dans les sous-cellules H3 Res 11 de `[52]`, utilisez la relation parent-enfant H3 (`h3_cell_to_parent(w.h3_cell, 9)`) :

    SELECT
        se.topology_status,
        COUNT(DISTINCT se.entity_id) AS n_entities_res9,
        COUNT(DISTINCT w.h3_cell) AS n_subcells_res11,
        SUM(CASE WHEN w.is_face_to_residential THEN 1 ELSE 0 END) AS res11_facing_residential
    FROM read_parquet('data/runs/<run_id>/18_build_super_entity_store/super_entities_atomic.parquet') se
    JOIN read_parquet('data/runs/<run_id>/52_build_wide_feature_table_res11/wide_feature_table_res11.parquet') w
        ON h3_cell_to_parent(w.h3_cell, 9) = se.h3_cell
    GROUP BY se.topology_status
    ORDER BY n_entities_res9 DESC;

### C. Vérifier la réconciliation de `topology_status` dans le Cube OLAP (`[98]`)
Pour auditer directement la distribution des `topology_status` par macro-cellule H3 Res 8 sans relire les tables géométriques :

    SELECT
        macro_cell_res8,
        dim_1 AS topology_status,
        SUM(metric_val) AS total_entities
    FROM read_parquet('data/runs/<run_id>/98_map_res8_cube/datamart_res8_cube_res9.parquet')
    WHERE stage_id = 'build_super_entity_store'
      AND report_id LIKE '%topology%'
    GROUP BY 1, 2
    ORDER BY 1, 3 DESC;