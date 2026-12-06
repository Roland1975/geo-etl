# docs/guides/14_grille_h3_et_parquet_1nf.md

# Guide 14 — Grille Hexagonale Multi-Résolution (`H3 Res 7..12` & `Res 15`), Expansion `Ring-3` Plate en PyArrow (`1NF` Strict), Compression des Origines (`30`) & Tri Spatial `Z-Order`

Ce guide expose les fondations géométriques, relationnelles et physiques du moteur **GEO-ETL** : la hiérarchie multi-résolution d'indexation spatiale **Uber H3 (`Res 7..12` et `Res 15`)** (`[REG-H3-RES-01]`, `[GLOBAL-ARC-49]`), l'invariant de **Première Forme Normale (`1NF`) stricte** éliminant tout `UNNEST` et toute colonne complexe dans le pipeline d'accessibilité (`[GLOBAL-ARC-33]`, `[GLOBAL-ARC-45]`), l'algorithme de compression topologique **`Res 12 -> Origin Res 11`** en distance euclidienne pure (`1.0x`) de l'étape `30` (`prep_origins_res11`, la pénalité directionnelle `ONEWAY` `1.35x` étant appliquée exclusivement en étape `37` sur `e.mode = 'auto'`), et le tri spatial **Z-Order** couplé au throttling Parquet (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`).

---

## 1. Topologie de la Grille Hexagonale Multi-Résolution (`H3 Res 7..12` et `Res 15` `[REG-H3-RES-01]`, `[GLOBAL-ARC-49]`)

### 1.1. Table Comparative Complète des Résolutions H3 du Pipeline
Contrairement aux grilles carroyées cartésiennes sujettes aux distorsions diagonales ($\sqrt{2}$), la grille discrète globale **Uber H3** offre une isotropie angulaire ($6$ voisins équidistants à distance de grille $k=1$) et une hiérarchie parent-enfant d'ouverture $1:7$ ($A_{\text{res}-1} \approx 7 \times A_{\text{res}}$). Le moteur GEO-ETL exploite **7 résolutions complémentaires**, chacune dédiée à un invariant algorithmique précis :

| Résolution H3 | Aire Moyenne | Arête / Diamètre Moyen | Rôle Architectural & Étapes DAG Consommatrices | Tables, Colonnes & Paramètres SSOT Associés |
| :---: | :---: | :---: | :--- | :--- |
| **`Res 7`** | $\sim 5{,}16\text{ km}^2$ | $\sim 1\,220\text{ m}$ / $2\,440\text{ m}$ | **Clé de partitionnement Hash Join spatial borné $O(N)$** évitant tout `CROSS JOIN` quadratique lors du rattachement des pôles NMS aux ancres routières (étape `25`) et de la couture diffuse (étape `52`). | `h3_to_parent_macro(cell, 7)` dans `02_nms_election_and_origin_attach.sql:110` et `02_reachable_counts.sql:65`. |
| **`Res 8`** | $\sim 0{,}737\text{ km}^2$ | $\sim 461\text{ m}$ / $922\text{ m}$ | **Unité de parallélisation Map-Reduce `spawn` LPT**, halo d'élagage spatial $k=3$ des nuisances (`h3_res8_halo_ring_k = 3`), régime relatif rural `RURAL_REL_RES8` (`rural_max_origins_res8 = 60`) et blocs de mutualisation HTTP Valhalla (`block_res8`, `859` blocs à Bruxelles). | `h3_res8` dans `build_entity_store`, `snap_facade_entities_res12` (`r8_micro_batch_size`), `compute_local_nuisances_res12`, `build_pyramid_poles_nms` (`block_res8`), `route_valhalla_sparse_res11`. |
| **`Res 9`** | $\sim 0{,}105\text{ km}^2$ ($105\,332\text{ m}^2$) | $\sim 174\text{ m}$ / $348\text{ m}$ | **Résolution active de découpage (`active_h3_resolution = 9`)**, pont administratif `division_h3_res9_bridge`, morphologie urbaine 3D BOSA et canopée (`h3_res9_avg_area_m2 = 105332.0`), strate métropolitaine `LEVEL_3_RES9_RING3` et parents de macro-routage régional (`4,904` parents `parent_res9` à Bruxelles). | `h3_res9` dans `build_entity_clipped_store`, `build_division_store`, `build_daas_index_res12`, `build_pyramid_poles_nms` (`nms_n3_urban_core_hub`), `probe_regional_macro_routes` (`macro_edges_res9`, `transit_hub_probes_res9`). |
| **`Res 10`** | $\sim 15\,047\text{ m}^2$ ($1{,}50\text{ ha}$) | $\sim 65{,}9\text{ m}$ / $132\text{ m}$ | **Grain méso-urbain de quartier** : agrégation socio-économique `H3_RES10_RING3` (étape `21`), élection des pôles de niveau 2 `LEVEL_2_RES10_RING3` (étape `25`) et résolution de débordement `overflow_target_res = 10` (tier `R3` des grands polygones $\ge 25\,000\text{ m}^2$ ou $\ge 11$ cellules en étapes `33` et `34`). | `h3_res10` dans `build_daas_index_res12`, `nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`, `R3_2_AT_RES10` et `R3_ALL_AT_RES10`. |
| **`Res 11`** | $\sim 2\,150\text{ m}^2$ | $\sim 24{,}9\text{ m}$ / $49{,}8\text{ m}$ | **Grain des ancres routières et des cibles locales** : compression `Res 12 -> Origin Res 11` (`92,193` ancres `origins_res11` à Bruxelles), pôles de proximité `LEVEL_1_RES11_RING3`, cibles `0D`/`1D`/`2D` (`R1`/`R2`) et graphe routier épars `sparse_edges_res11`. | `origin_res11`, `target_res11`, `anchor_res11` dans `prep_origins_res11` (`30`), `prep_targets_*` (`31..34`), `route_valhalla_sparse_res11` (`35`). |
| **`Res 12`** | $\sim 307{,}1\text{ m}^2$ | $\sim 9{,}4\text{ m}$ / $18{,}8\text{ m}$ | **Atome spatial `Super Magnet` `1:1`** : tronçon de rue habitable de $\sim 19\text{ m}$ sur lequel sont ancrés les bâtiments/portes BOSA, les POIs, les nuisances, les `63` variables DaaS, les `42,88 M` d'arêtes rétro-propagées, les `75` KPIs de centralité et les tables larges Bool/Count (`266,702` aimants à Bruxelles). | `h3_res12`, `origin_res12`, `target_res12` dans les étapes `18` à `21`, `25`, `30`, `37`, `38` et `52`. |
| **`Res 15`** | $\sim 0{,}895\text{ m}^2$ | $\sim 0{,}51\text{ m}$ / $1{,}02\text{ m}$ | **Micro-cellule sub-métrique anti-stacking** (`dedup_h3_resolution = 15`) : fusionne en une seule passe SQL vectorisée les points empilés aux mêmes coordonnées GPS (`siblings_ids`) tout en préservant les unités d'adresse BOSA distinctes (`[REG-FLT-DEDUP-01]`, `[REG-FLT-DEDUP-02]`). | `core/sql/overture_build_morphology_store/02_ov_snapping_3d_and_nuisances.sql` et `config/csv/filter_entity_store_cfg.csv`. |

### 1.2. Anatomie de la Macro SQL C++ Bit-à-Bit `h3_to_parent_macro(cell, parent_res)` (`[GLOBAL-ARC-49]`)
Un index H3 64 bits (`UBIGINT` / `BIGINT`) encode sa résolution sur 4 bits (bits `52..55`) et sa hiérarchie de 15 chiffres en base 7 (`0..6`) sur 45 bits (3 bits par résolution de `Res 1` à `Res 15`, logés des bits `44..0`). Appeler une UDF Python ligne par ligne pour calculer le parent d'un hexagone sur des dizaines de millions d'arêtes introduirait un goulot d'étranglement FFI/GIL rédhibitoire.

Pour garantir une exécution **100 % C++ vectorisée dans DuckDB**, `BaseProcessor._register_udfs()` (`core/base_processor.py:38-45`) enregistre la macro SQL bit-à-bit `h3_to_parent_macro(cell, parent_res)` :

```sql
CREATE OR REPLACE MACRO h3_to_parent_macro(cell, parent_res) AS (
    CASE
        WHEN cell IS NULL OR cell <= 0 THEN NULL
        ELSE (
            (cell::UBIGINT & ~(15::UBIGINT << 52))
            | ((parent_res::UBIGINT & 15::UBIGINT) << 52)
            | ((1::UBIGINT << (3 * (15 - parent_res)::INTEGER)) - 1::UBIGINT)
        )::BIGINT
    END
);
```

- **Décodage des 3 opérations bit-à-bit (exécutées en 1 cycle SIMD par vecteur de `2048` tuples)** :
  1. `cell::UBIGINT & ~(15::UBIGINT << 52)` : efface les 4 bits de la résolution courante aux positions `52..55` ;
  2. `| ((parent_res::UBIGINT & 15::UBIGINT) << 52)` : inscrit la nouvelle résolution `parent_res` (`7`, `8`, `9`, `10` ou `11`) dans les bits `52..55` ;
  3. `| ((1::UBIGINT << (3 * (15 - parent_res)::INTEGER)) - 1::UBIGINT)` : positionne à `111_2` (`7`, chiffre H3 inutilisé marquant la troncature parente) tous les triplets de bits des résolutions enfants strictement plus fines que `parent_res`.

---

## 2. Invariant `1NF` Strict & Expansion `Ring-3` Plate en PyArrow sans `UNNEST` (`[GLOBAL-ARC-33]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`)

### 2.1. Le Phénomène de *Vector Capacity Skew* dans DuckDB et le Garde-Fou `[GLOBAL-ARC-45]`
L'exécuteur vectorisé C++ de DuckDB traite les données par lots (*DataChunks*) de `STANDARD_VECTOR_SIZE = 2048` lignes. Lorsqu'une requête SQL combine des colonnes de type `LIST` ou `ARRAY` (par exemple `h3_grid_disk(cell, 3)` produisant $37$ voisins par ligne, ou un polyfill polygonal produisant jusqu'à plusieurs milliers de cellules) avec l'opérateur SQL `UNNEST` :
1. **Explosion de capacité mémoire des vecteurs enfants** : un seul vecteur de $2\,048$ lignes parentes déplié par `UNNEST` sur $37$ à $500$ éléments alloue brutalement des tampons contigus hors cache L3, provoquant un *Vector Capacity Skew* et une fragmentation de l'allocateur `jemalloc` ;
2. **Ordre d'évaluation SQL non déterministe (`[GLOBAL-ARC-33]`)** : l'optimiseur de requêtes DuckDB peut réordonner ou pousser un `UNNEST` à travers une jointure ou un filtre, démultipliant le volume intermédiaire en RAM avant réduction.

Le méta-test statique **`tests/global_arc/scale_up/test_GLOBAL_ARC_45_no_unnest_isochrones.py`** verrouille donc deux invariants absolus sur l'ensemble des étapes du pipeline d'accessibilité et de scoring (`build_pyramid_poles_nms`, `prep_origins_res11`, `prep_targets_0d_point`, `prep_targets_1d_line`, `prep_targets_2d_single_street`, `prep_targets_2d_multi_street`, `route_valhalla_sparse_res11`, `probe_regional_macro_routes`, `backprop_tt_edges_res12`, `compute_tt_matrix_res12`, `build_wide_feature_table_res12`) ainsi que sur `division_h3_res9_bridge` :
- **Zéro type imbriqué dans les contrats YAML** : interdiction formelle de `LIST`, `ARRAY`, `STRUCT`, `MAP` ou `[]` ; chaque colonne GeoParquet est strictement atomique (`BIGINT`, `INTEGER`, `SMALLINT`, `TINYINT`, `DOUBLE`, `BOOLEAN`, `VARCHAR`) ;
- **Zéro `UNNEST` ou `STRUCT_PACK` dans le code Python et les fichiers `.sql`** de ces étapes.

### 2.2. Expansion `Ring-3` Plate en PyArrow (`core/udfs/udfs_polyfill_flat.py:138-217`)
Pour calculer les convolutions radiales `Ring-3` ($k=3$), la suppression des non-maxima locaux `NMS (k=3)` et les distances de grille sans jamais créer de colonne `BIGINT[]` ni appeler `UNNEST`, le module `core/udfs/udfs_polyfill_flat.py` expose deux constructeurs PyArrow Zero-Copy :

1. **`expand_h3_grid_rings_to_flat_arrow_table(cells: List[int], k: int = 3, include_center: bool = True) -> pa.Table`** (lignes 138-183) :
   - Pour chaque cellule unique $c \in \text{cells}$, interroge en Cython/C `h3.int_to_str(c)` et détermine les anneaux concentriques $d \in \{0, 1, 2, 3\}$ où l'anneau $d=0$ contient $1$ hexagone (le centre $c$), $d=1$ contient $6$ hexagones, $d=2$ contient $12$ hexagones et $d=3$ contient $18$ hexagones, soit exactement :
     $$1 + \sum_{d=1}^{3} 6d = 1 + 6 + 12 + 18 = 37 \text{ lignes scalaires 1NF par cellule centrale}$$
   - Assemble directement trois tableaux typés PyArrow contigus en mémoire C++ :
     ```python
     pa.table({
         "center_cell": pa.array(out_center, type=pa.int64()),
         "neighbor_cell": pa.array(out_neighbor, type=pa.int64()),
         "ring_dist": pa.array(out_dist, type=pa.int8()),
     })
     ```
   - La table PyArrow est ensuite injectée en **Zero-Copy** (sans copie mémoire) dans DuckDB via `self.conn.register("tmp_ring3_expansion_arrow", r3_arrow)` (`core/logic_build_pyramid_poles_nms.py:121`), permettant au moteur SQL d'exécuter un simple `JOIN tmp_ring3_expansion_arrow r ON m.cell_h3 = r.neighbor_cell` 100 % plat !
2. **`compute_h3_center_child_grid_dist_arrow_table(pairs: List[Tuple[int, int, int]]) -> pa.Table`** (lignes 186-217) :
   - Prend en entrée les triplets `(pole_cell_h3, attached_origin_res11, pole_h3_res)` des pôles NMS élus, projette la cellule du pôle (ou l'ancre `Res 11`) à la résolution commune et calcule `h3.grid_distance` en retournant une table PyArrow plate `(pole_cell_h3 INT64, attached_origin_res11 INT64, ring_dist_r11 INT32)` utilisée pour auditer la distance de grille du rattachement routier (`max_ring_dist_r11` dans la Table 3 de l'étape `25`).

---

## 3. Étape `30` (`prep_origins_res11`) — Compression Topologique `Res 12 -> Origin Res 11` & Pénalité Directionnelle `ONEWAY`

### 3.1. Algorithme SQL en 3 Phases (`core/sql/overture_build_routing_targets/01_ov_origins_and_targets_0d_1d.sql`)
Calculer une matrice de temps de parcours directement depuis chacun des `266,702` aimants `h3_res12` de Bruxelles ($\sim 2{,}45\text{ M}$ en Belgique entière) multiplierait inutilement les requêtes HTTP Valhalla par un facteur $\sim 3\times$, alors que les $7$ sous-cellules `Res 12` d'un même hexagone routier `Res 11` ($\varnothing \approx 50\text{ m}$) partagent le même tronçon de rue à $\pm 15\text{ m}$ près. L'étape `30` (`prep_origins_res11`) compresse donc la grille des origines de `Res 12` vers `Res 11` tout en conservant la cinématique exacte de chaque aimant `Res 12` via une table de correspondance directionnelle :

1. **Phase 1 — Fusion `1:1` / `1:N` et Reprojection Métrique ETRS89-LAEA (EPSG:3035) (`tmp_prep_r12_cells`, lignes 5-35)** :
   - Agrège `road_topology_res12` (`1:N`) par `h3_res12` en ordonnant les segments par `is_true_intersection DESC, (flow_direction = 'TWOWAY') DESC, class_prio ASC, road_id ASC` ;
   - Effectue un `FULL OUTER JOIN` avec `super_magnet_index` (ou `road_magnets_res12`), calcule le parent `origin_res11 = h3_to_parent_macro(h3_res12, 11)` et projette le centroïde WGS84 (`OGC:CRS84`) de chaque cellule `Res 12` et de son parent `Res 11` en coordonnées métriques **ETRS89-LAEA Europe (`EPSG:3035`)** avec le 4e argument obligatoire `always_xy = true` (`[GLOBAL-ARC-10]`) :
     ```sql
     ST_X(ST_Transform(ST_Point(h3_cell_to_lng(b.h3_res12), h3_cell_to_lat(b.h3_res12)), 'OGC:CRS84', '{metric_crs}', true)) AS x_3812
     ```
2. **Phase 2 — Élection Déterministe à 5 Niveaux de l'Ancre `anchor_res12` (`origins_res11.parquet`, `13` colonnes, lignes 37-68)** :
   - Au sein de chaque cellule `origin_res11`, la sous-requête `ranked` élit l'aimant `anchor_res12` le plus apte à servir de nœud de départ universel dans Valhalla selon l'ordre de priorité strict (lignes 55-58) :
     ```sql
     ROW_NUMBER() OVER (
         PARTITION BY origin_res11
         ORDER BY is_true_intersection DESC, (flow_direction = 'TWOWAY') DESC, dist_to_res11_center_m ASC, class_prio ASC, h3_res12 ASC
     ) AS rn
     ```
   - **Justification topologique** : prioriser `is_true_intersection DESC` puis `(flow_direction = 'TWOWAY') DESC` garantit que l'ancre envoyée à Valhalla se situe sur un carrefour ou une chaussée bidirectionnelle chaque fois qu'elle existe dans l'hexagone `Res 11`, évitant d'enfermer l'origine commune dans une voie à sens unique (`ONEWAY`).
3. **Phase 3 — Carte de Décalage Euclidien `origin_res12_to_res11_map.parquet` (`8` colonnes, lignes 70-81)** :
   - Relie chacun des `266,702` aimants `h3_res12` à son ancre élue `anchor_res12` et calcule l'offset métrique euclidien pur (`1.0x`, sans pénalité `ONEWAY` afin d'éviter toute double pénalité et toute distorsion sur `pedestrian`/`bicycle`/`transit`) :
     $$d_{\text{orig\_offset\_m}}(c_{12}) = \text{ROUND}\!\left(\sqrt{(x_{12} - x_{\text{anchor}})^2 + (y_{12} - y_{\text{anchor}})^2},\; 2\right)$$
   - La pénalité directionnelle **`oneway_detour_factor = 1.35`** est appliquée exclusivement en aval lors de l'étape `37` (`backprop_tt_edges_res12`, `02_backprop_res12_edges.sql`) sous le prédicat exact `e.mode = 'auto' AND COALESCE(om.flow_direction, 'TWOWAY') IN ('ONEWAY_FWD', 'ONEWAY_REV')`.

### 3.2. Métriques Réelles Observées sur Bruxelles (`30_prep_origins_res11/reports/01_report_origins_res11_compression_and_offsets.txt`)

| Métrique d'Audit (`Table 1` & `Table 2`) | Valeur Réelle Bruxelles (`post-OM-P0 / OM-C3`) | Interprétation Physique & Gain Algorithmique |
| :--- | :---: | :--- |
| **`Total_Res12`** | **`266,702`** aimants | Intégralité de la voirie habitable de la Région de Bruxelles-Capitale et de son halo. |
| **`Unique_Origin_Res11`** | **`92,193`** ancres | Ancres routières uniques soumises au routage matriciel Valhalla en étape `35`. |
| **`Compression_Gain_x`** | **`2.89x`** | Réduction par $2.89\times$ du nombre d'origines (et par $2.89^2 \approx 8.35\times$ d'une matrice dense origines $\times$ cibles). |
| **`Pct_True_Intersection`** | **`22.34%`** | Plus d'un cinquième des ancres `origin_res11` sont élues directement sur un carrefour réel (degré $\ge 3$). |
| **Répartition `flow_direction`** | **`72.39%` `TWOWAY` / `25.00%` `ONEWAY` / `2.61%` `PEDESTRIAN_ONLY`** | Reflète les plans de circulation bruxellois (quartiers apaisés à sens uniques et zones piétonnes). |
| **Distribution `d_orig_offset_m`** | **Médiane = `14.43 m` / `P90 = 21.19 m` / `Max = 54.14 m`** | Décalage euclidien pur (`1.0x`) médian de $14{,}43\text{ m}$ ($\sim 10{,}8\text{ s}$ à pied, $\sim 1{,}5\text{ s}$ en voiture). |
| **Sonde `PROBE_OFFSET_OVER_80M`** | **`cells_over_80.0m = 0` (`max_observed = 54.14m <= 80.0m`) — `OK`** | 100 % des offsets restent strictement sous le plafond d'alerte `max_offset_alert_m = 80.0 m`. |

---

## 4. Tri Spatial `Z-Order` (`[GLOBAL-ARC-50]`), Throttling Parquet (`[GLOBAL-ARC-43]`) & Validation `_verify_z_order_sorting`

### 4.1. Clés de Tri `ORDER BY` par Livrable GeoParquet (`core/audit/utils_contract_validator.py:23-77, 109-125`)
Les index H3 64 bits suivent une courbe à remplissage d'espace hiérarchique (*Space-Filling Curve*) : deux hexagones proches sur le terrain possèdent des entiers `int64` proches. En imposant un tri `ORDER BY` strict avant chaque export GeoParquet (`ExportAndAuditMixin.export_and_validate`), le moteur garantit une localité spatiale maximale sur disque, vérifiée en **Zero-Trust** avant validation du fichier par `_verify_z_order_sorting()` (`core/audit/utils_contract_validator.py:23-77`) :

| Clé de Tri Spatial `ORDER BY` (`[GLOBAL-ARC-50]`) | Fichiers GeoParquet Soumis à la Vérification `_verify_z_order_sorting` | Condition de Détection dans `validate_parquet_file_contract` (`lignes 109-125`) |
| :--- | :--- | :--- |
| **`ORDER BY h3_res12 ASC`** | `road_magnets_res12.parquet`, `magnet_bosa_stats_res12.parquet`, `magnet_nuisances_res12.parquet`, `super_magnet_index.parquet`, `magnet_pyramid_scores_res12.parquet`, `origin_res12_to_res11_map.parquet`, `res12_tt_matrix.parquet`, `wide_feature_bool_res12.parquet`, `wide_feature_count_res12.parquet` | `is_res12 = ("h3_res12" in expected_contract and "entity_role" not in expected_contract and "road_id" not in expected_contract)` (vérifie `prev_h3 > h3_res12 == 0` en une passe SQL `LAG(h3_res12)`). |
| **`ORDER BY origin_res11 ASC`** | `origins_res11.parquet` (étape `30`), `sparse_edges_res11.parquet` (`ORDER BY origin_res11 ASC, target_res11 ASC, mode ASC`, étape `35`) | `"origin_res11" in expected_contract` (`z_order_col = "origin_res11"`). |
| **`ORDER BY target_res11 ASC`** | `elected_nms_poles_res11.parquet` (étape `25`), `targets_0d_point_res11.parquet` (étape `31`) | `"target_res11" in expected_contract and "entry_strategy" not in expected_contract` (`z_order_col = "target_res11"`). |
| **`ORDER BY target_node_id ASC`** | `targets_2d_single_street.parquet` (étape `33`), `targets_2d_multi_street.parquet` (étape `34`) | `"target_node_id" in expected_contract` (`z_order_col = "target_node_id"`). |
| **`ORDER BY parent_res9 ASC`** | `macro_edges_res9.parquet`, `transit_hub_probes_res9.parquet` (étape `36`) | `"parent_res9" in expected_contract` (`z_order_col = "parent_res9"`). |
| **`ORDER BY origin_res12 ASC`** | `res12_tt_edges.parquet` (`ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`, étape `37`) | `"origin_res12" in expected_contract and "target_res12" in expected_contract` (`z_order_col = "origin_res12"`). |
| **`ORDER BY h3_cell ASC, hierarchy_level ASC, division_id ASC`** | `division_h3_res9_bridge.parquet` (étape `15`) | `is_div_bridge = ("h3_cell" in expected_contract and "hierarchy_level" in expected_contract)` (vérifie l'ordre lexicographique sur le triplet `(h3_cell, hierarchy_level, division_id)`). |
| **`ORDER BY mode ASC, origin_h3 ASC, target_res9 ASC`** | `valhalla_isochrones_res9.parquet` (`data/infra/valhalla_cache/<graph_hash>/`, `[REG-VAL-12]`) | `is_iso_res9 = ("origin_h3" in expected_contract and "target_res9" in expected_contract and "mode" in expected_contract)` (vérifie le tri lexicographique sur `(mode, origin_h3, target_res9)`). |
| **`ORDER BY origin_res11 ASC` / `ORDER BY parent_res9 ASC`** | `edges_res11_cache.parquet`, `macro_edges_res9_cache.parquet`, `transit_probes_res9_cache.parquet` (`valhalla_cache`, `[REG-VAL-11]`) | Détecté automatiquement par `"origin_res11"` / `"parent_res9"` lors des upserts atomiques du cache incrémental Valhalla. |

### 4.2. Synergie entre `Z-Order`, `ROW_GROUP_SIZE = 100000` (`[GLOBAL-ARC-43]`) et *Zone Map Data Skipping*
L'alliance du tri Z-Order (`[GLOBAL-ARC-50]`) et du throttling d'écriture Parquet `ROW_GROUP_SIZE 100000` (`[GLOBAL-ARC-43]`) procure trois gains décisifs de performance et de mémoire :
1. **Compression ZSTD accrue sur colonnes corrélées spatialement** : comme les aimants `h3_res12` adjacents dans un même quartier sont regroupés dans le même Row Group de `100,000` lignes, leurs attributs (`h3_res9`, `municipality_fr`, `road_class`, temps de parcours $tt_1$, drapeaux booléens d'isochrones) présentent de longues séquences constantes compressées par *Run-Length Encoding (RLE)* et dictionnaire ZSTD (`res12_tt_edges.parquet` stocke `33,700,994` arêtes en seulement `111.19 MB` sur disque, et `valhalla_isochrones_res9.parquet` stocke `10,400,175` paires en `7.566 MB` !) ;
2. **Élagage instantané des Row Groups par *Zone Maps* (`min`/`max` int64)** : chaque Row Group Parquet enregistre dans son pied de page la borne minimale et maximale de `h3_res12` ou `origin_res12`. Lorsqu'une requête analytique filtre un intervalle ou une cellule (`WHERE origin_res12 BETWEEN r12_lo AND r12_hi` ou `WHERE origin_res12 = ?` dans `WideTableQueryEngine.query_by_isochrone`), DuckDB saute en $O(1)$ plus de $98\%$ des Row Groups sans les décompresser ;
3. **Fenêtrage mémoire borné `z_order_window_size = 25000` en étape `52` (mode repli)** : lorsque le mode repli sur `res12_tt_edges.parquet` est déclenché (`WideRes12MatrixMixin._compute_mode_profile_matrices()` dans `core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py`), le vecteur trié `h3_r12_vec` est découpé en fenêtres contiguës `[r12_lo, r12_hi]` de `25,000` aimants. Grâce au tri `ORDER BY origin_res12 ASC` de `res12_tt_edges.parquet`, la clause `WHERE e.origin_res12 BETWEEN {r12_lo} AND {r12_hi}` ne lit sur disque que la tranche exacte de Row Groups correspondant à la fenêtre active, maintenant l'empreinte RAM de l'étape `52` constante quelle que soit la taille du territoire (Bruxelles ou Belgique entière).
