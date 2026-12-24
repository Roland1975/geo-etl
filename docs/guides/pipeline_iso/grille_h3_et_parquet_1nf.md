# docs/guides/pipeline_iso/grille_h3_et_parquet_1nf.md

# Grille Hexagonale Multi-Résolution (`H3 Res 7..12` & `Res 15`), Expansion `Ring-3` Plate en PyArrow (`1NF` Strict), Compression des Origines (`OVERTURE 58`) & Tri Spatial `Z-Order`

Ce guide expose les fondations géométriques, relationnelles et physiques du moteur **GEO-ETL** sur ses **`4` DAGs / `29` étapes** (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS` ; baseline commerciale certifiée **`benelux_fr_de`** `14.97M` / `14 968 592` cellules `H3 Res 12` sur `2 682` tuiles `H3 Res 6`, double sentinelle canonique `TEST_ONLY` **`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t`) : la hiérarchie multi-résolution d'indexation spatiale **Uber H3 (`Res 7..12` et `Res 15`)** (`[REG-H3-RES-01]`, `[GLOBAL-ARC-49]`), l'invariant de **Première Forme Normale (`1NF`) stricte** éliminant tout `UNNEST` et toute colonne complexe dans le pipeline d'accessibilité (`[GLOBAL-ARC-33]`, `[GLOBAL-ARC-45]`), l'algorithme de compression topologique **`Res 12 -> Origin Res 11`** en distance euclidienne pure (`1.0x`) d'`OVERTURE 58` (`overture_build_habitable_origins`, la pénalité directionnelle `ONEWAY` `1.35x` étant appliquée exclusivement en `ISO 37` sur `e.mode = 'auto'`), et le tri spatial **Z-Order** couplé au throttling Parquet (`[GLOBAL-ARC-43]`, `[GLOBAL-ARC-50]`).

---

## 1. Topologie de la Grille Hexagonale Multi-Résolution (`H3 Res 7..12` et `Res 15` `[REG-H3-RES-01]`, `[GLOBAL-ARC-49]`)

### 1.1. Table Comparative Complète des Résolutions H3 du Pipeline
Contrairement aux grilles carroyées cartésiennes sujettes aux distorsions diagonales ($\sqrt{2}$), la grille discrète globale **Uber H3** offre une isotropie angulaire ($6$ voisins équidistants à distance de grille $k=1$) et une hiérarchie parent-enfant d'ouverture $1:7$ ($A_{\text{res}-1} \approx 7 \times A_{\text{res}}$). Le moteur GEO-ETL exploite **7 résolutions complémentaires**, chacune dédiée à un invariant algorithmique précis :

| Résolution H3 | Aire Moyenne | Arête / Diamètre Moyen | Rôle Architectural & Étapes Multi-DAG V3 Consommatrices | Tables, Colonnes & Paramètres SSOT Associés |
| :---: | :---: | :---: | :--- | :--- |
| **`Res 7`** | $\sim 5{,}16\text{ km}^2$ | $\sim 1\,220\text{ m}$ / $2\,440\text{ m}$ | **Clé de partitionnement Hash Join spatial borné $O(N)$** évitant tout `CROSS JOIN` quadratique lors du rattachement des pôles NMS aux ancres routières (`ISO 25`) et de la couture diffuse (`ISO 52`), ainsi que palier d'isochrones `INFRA 40/45`. | `h3_to_parent_macro(cell, 7)` dans `02_nms_election_and_origin_attach.sql` et `02_reachable_counts.sql`. |
| **`Res 8`** | $\sim 0{,}737\text{ km}^2$ | $\sim 461\text{ m}$ / $922\text{ m}$ | **Halo d'élagage spatial $k=3$ des nuisances (`h3_res8_halo_ring_k = 3`)**, régime relatif rural `RURAL_REL_RES8` (`rural_max_origins_res8 = 60`), blocs de mutualisation HTTP Valhalla (`block_res8`) et palier d'isochrones `INFRA 40/45`. | `h3_res8` dans `overture_build_morphology_store`, `enrich_gtfs_layer_res12`, `build_pyramid_poles_nms` (`block_res8`), `infra_build_routing_pillars`. |
| **`Res 9`** | $\sim 0{,}105\text{ km}^2$ ($105\,332\text{ m}^2$) | $\sim 174\text{ m}$ / $348\text{ m}$ | **Résolution métier active (`active_h3_resolution = 9`)**, pont administratif `division_h3_res9_bridge` (`OVERTURE 30`), morphologie 3D et canopée (`OVERTURE 50`, `ISO 21`), strate métropolitaine `LEVEL_3_RES9_RING3` (`ISO 25`), parents de macro-routage régional et sondes (`INFRA 50/55`), isochrones `INFRA 40/45`. | `h3_res9` dans `overture_build_division_store`, `overture_build_morphology_store`, `build_daas_index_res12`, `build_pyramid_poles_nms`, `infra_build_routing_pillars`, `infra_build_transit_probes`. |
| **`Res 10`** | $\sim 15\,047\text{ m}^2$ ($1{,}50\text{ ha}$) | $\sim 65{,}9\text{ m}$ / $132\text{ m}$ | **Grain méso-urbain de quartier** : agrégation socio-économique `H3_RES10_RING3` (`ISO 21`), élection des pôles de niveau 2 `LEVEL_2_RES10_RING3` (`ISO 25`), résolution de débordement `overflow_target_res = 10` (`OVERTURE 60`) et palier fin d'isochrones `INFRA 40/45`. | `h3_res10` dans `build_daas_index_res12`, `overture_build_routing_targets`, `nms_n2_*`, `R3_2_AT_RES10` et `R3_ALL_AT_RES10`. |
| **`Res 11`** | $\sim 2\,150\text{ m}^2$ | $\sim 24{,}9\text{ m}$ / $49{,}8\text{ m}$ | **Grain des ancres routières et des cibles locales** : compression `Res 12 -> Origin Res 11` (`OVERTURE 58`), pôles de proximité `LEVEL_1_RES11_RING3` (`ISO 25`), cibles `0D`/`1D`/`2D` (`OVERTURE 60`, `ISO 31`) et graphe routier épars `edges_res11_cache` (`INFRA 50`). | `origin_res11`, `target_res11`, `anchor_res11` dans `overture_build_habitable_origins` (`58`), `overture_build_routing_targets` (`60`), `prep_targets_0d_point` (`31`), `infra_build_routing_pillars` (`50`). |
| **`Res 12`** | $\sim 307{,}1\text{ m}^2$ | $\sim 9{,}4\text{ m}$ / $18{,}8\text{ m}$ | **Atome spatial `Super Magnet` `1:1`** : tronçon de rue habitable de $\sim 19\text{ m}$ sur lequel sont ancrés les bâtiments/portes BOSA, POIs, nuisances, `63` variables DaaS, arêtes rétro-propagées, `75` KPIs de centralité et tables larges Bool/Count. | `h3_res12`, `origin_res12`, `target_res12` dans `OVERTURE 48/50/58`, `ISO 15/21/25/37/38/52`. |
| **`Res 15`** | $\sim 0{,}895\text{ m}^2$ | $\sim 0{,}51\text{ m}$ / $1{,}02\text{ m}$ | **Micro-cellule sub-métrique anti-stacking** (`dedup_h3_resolution = 15`) : fusionne en une seule passe SQL vectorisée les points empilés aux mêmes coordonnées GPS (`siblings_ids`) tout en préservant les unités d'adresse BOSA distinctes (`[REG-FLT-DEDUP-01]`, `[REG-FLT-DEDUP-02]`). | `core/sql/overture_build_morphology_store/02a_ov_snapping_and_3d.sql` et `config/csv/filter_entity_store_cfg.csv`. |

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

Le méta-test statique **`tests/global_arc/scale_up/test_GLOBAL_ARC_45_no_unnest_isochrones.py`** verrouille donc deux invariants absolus sur l'ensemble des **`13` étapes `1NF`** déclarées dans `GLOBAL-ARC-45` (`4` `OVERTURE` : `overture_build_division_store`, `overture_profile_territory_rules`, `overture_build_habitable_origins`, `overture_build_routing_targets` ; `2` `INFRA` : `infra_build_isochrones_res9`, `infra_build_routing_pillars` ; `5` `ISO` : `build_pyramid_poles_nms`, `prep_targets_0d_point`, `backprop_tt_edges_res12`, `compute_tt_matrix_res12`, `build_wide_feature_table_res12` ; `2` `EXPORTS` : `exp_build_canonical_packs`, `exp_build_rollups_and_gis`) :
- **Zéro type imbriqué dans les contrats YAML** : interdiction formelle de `LIST`, `ARRAY`, `STRUCT`, `MAP` ou `[]` ; chaque colonne GeoParquet est strictement atomique (`BIGINT`, `INTEGER`, `SMALLINT`, `TINYINT`, `DOUBLE`, `BOOLEAN`, `VARCHAR`) ;
- **Zéro `UNNEST` ou `STRUCT_PACK` dans le code Python et les fichiers `.sql`** de ces étapes.

### 2.2. Expansion `Ring-3` Plate en PyArrow (`core/udfs/udfs_polyfill_flat.py`, `216 L`)
Pour calculer les convolutions radiales `Ring-3` ($k=3$), la suppression des non-maxima locaux `NMS (k=3)` et les distances de grille sans jamais créer de colonne `BIGINT[]` ni appeler `UNNEST`, le module `core/udfs/udfs_polyfill_flat.py` (`216 L`) expose deux constructeurs PyArrow Zero-Copy :

1. **`expand_h3_grid_rings_to_flat_arrow_table(cells: List[int], k: int = 3, include_center: bool = True) -> pa.Table`** :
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
   - La table PyArrow est ensuite injectée en **Zero-Copy** (sans copie mémoire) dans DuckDB via `self.conn.register("tmp_ring3_expansion_arrow", r3_arrow)` (`core/logic_build_pyramid_poles_nms.py`), permettant au moteur SQL d'exécuter un simple `JOIN tmp_ring3_expansion_arrow r ON m.cell_h3 = r.neighbor_cell` 100 % plat !
2. **`compute_h3_center_child_grid_dist_arrow_table(pairs: List[Tuple[int, int, int]]) -> pa.Table`** :
   - Prend en entrée les triplets `(pole_cell_h3, attached_origin_res11, pole_h3_res)` des pôles NMS élus, projette la cellule du pôle (ou l'ancre `Res 11`) à la résolution commune et calcule `h3.grid_distance` en retournant une table PyArrow plate `(pole_cell_h3 INT64, attached_origin_res11 INT64, ring_dist_r11 INT32)` utilisée pour auditer la distance de grille du rattachement routier (`max_ring_dist_r11` dans la Table 3 de l'étape `25`).

---

## 3. Étape `58` `OVERTURE` (`overture_build_habitable_origins`) — Compression Topologique `Res 12 -> Origin Res 11` & Pénalité Directionnelle `ONEWAY`

### 3.1. Algorithme SQL en 3 Phases (`core/sql/overture_build_habitable_origins/01_ov_habitable_origins.sql`)
Calculer une matrice de temps de parcours directement depuis chaque aimant `h3_res12` multiplierait inutilement les requêtes HTTP Valhalla par un facteur $\sim 3\times$, alors que les $7$ sous-cellules `Res 12` d'un même hexagone routier `Res 11` ($\varnothing \approx 50\text{ m}$) partagent le même tronçon de rue à $\pm 15\text{ m}$ près. L'étape `OVERTURE 58` (**`overture_build_habitable_origins`**, remplaçant l'historique `prep_origins_res11`) compresse donc la grille des origines de `Res 12` vers `Res 11` dans `derived/routing/ov_origins_res11.parquet` (`16` cols) et `derived/routing/ov_origin_res12_to_res11_map.parquet` (`11` cols) tout en conservant la cinématique exacte de chaque aimant `Res 12` :

1. **Phase 1 — Fusion `1:1` / `1:N` et Reprojection Métrique ETRS89-LAEA (`EPSG:3035`, `tmp_ov_r12_cells`)** :
   - Agrège `ov_road_topology_res12` (`1:N`) par `h3_res12` en ordonnant les segments par `is_true_intersection DESC, (flow_direction = 'TWOWAY') DESC, class_prio ASC, road_id ASC` ;
   - Joint `ov_road_magnets_res12`, calcule le parent `origin_res11 = h3_to_parent_macro(h3_res12, 11)` et projette le centroïde WGS84 (`OGC:CRS84`) de chaque cellule `Res 12` et de son parent `Res 11` en coordonnées métriques **ETRS89-LAEA Europe (`EPSG:3035`)** avec le 4e argument obligatoire `always_xy = true` (`[GLOBAL-ARC-10]`) :
     ```sql
     ST_X(ST_Transform(ST_Point(h3_cell_to_lng(b.h3_res12), h3_cell_to_lat(b.h3_res12)), 'OGC:CRS84', '{metric_crs}', true)) AS x_3035
     ```
2. **Phase 2 — Élection Déterministe à 5 Niveaux de l'Ancre `anchor_res12` (`derived/routing/ov_origins_res11.parquet`, `16` colonnes)** :
   - Au sein de chaque cellule `origin_res11`, la sous-requête `ranked` élit l'aimant `anchor_res12` le plus apte à servir de nœud de départ universel dans Valhalla selon l'ordre de priorité strict :
     ```sql
     ROW_NUMBER() OVER (
         PARTITION BY origin_res11
         ORDER BY is_true_intersection DESC, (flow_direction = 'TWOWAY') DESC, dist_to_res11_center_m ASC, class_prio ASC, h3_res12 ASC
     ) AS rn
     ```
   - **Justification topologique** : prioriser `is_true_intersection DESC` puis `(flow_direction = 'TWOWAY') DESC` garantit que l'ancre envoyée à Valhalla se situe sur un carrefour ou une chaussée bidirectionnelle chaque fois qu'elle existe dans l'hexagone `Res 11`, évitant d'enfermer l'origine commune dans une voie à sens unique (`ONEWAY`).
3. **Phase 3 — Carte de Décalage Euclidien `derived/routing/ov_origin_res12_to_res11_map.parquet` (`11` colonnes)** :
   - Relie chaque aimant `h3_res12` à son ancre élue `anchor_res12` et calcule l'offset métrique euclidien pur (`1.0x`, sans pénalité `ONEWAY` afin d'éviter toute double pénalité et toute distorsion sur `pedestrian`/`bicycle`/`transit`) :
     $$d_{\text{orig\_offset\_m}}(c_{12}) = \text{ROUND}\!\left(\sqrt{(x_{12} - x_{\text{anchor}})^2 + (y_{12} - y_{\text{anchor}})^2},\; 2\right)$$
   - La pénalité directionnelle **`oneway_detour_factor = 1.35`** est appliquée exclusivement en aval lors d'`ISO 37` (`backprop_tt_edges_res12`, `02_backprop_res12_edges.sql`) sous le prédicat exact `e.mode = 'auto' AND COALESCE(om.flow_direction, 'TWOWAY') IN ('ONEWAY_FWD', 'ONEWAY_REV')`.

### 3.2. Échelle Corridor (`benelux_fr_de`) & Métriques de Référence Historique `TEST_ONLY` sur Bruxelles (Équivalent `OVERTURE 58`)
À l'échelle commerciale certifiée **`benelux_fr_de`**, la grille compte **`14 968 592` cellules `H3 Res 12`** (`14.97M`) sur **`2 682` tuiles `H3 Res 6`**, tandis que les validations courantes opèrent sur la double sentinelle canonique `TEST_ONLY` (**`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t`). Le tableau ci-dessous consigne la référence historique d'étalonnage **`TEST_ONLY`** sur Bruxelles (`266,702` aimants) :

| Métrique d'Audit (`Table 1` & `Table 2`) | Valeur Réelle Bruxelles *(Référence Historique `TEST_ONLY`)* | Interprétation Physique & Gain Algorithmique |
| :--- | :---: | :--- |
| **`Total_Res12`** | **`266,702`** aimants | Intégralité de la voirie habitable de la Région de Bruxelles-Capitale et de son halo. |
| **`Unique_Origin_Res11`** | **`92,193`** ancres | Ancres routières uniques soumises au routage matriciel Valhalla en `INFRA 50`. |
| **`Compression_Gain_x`** | **`2.89x`** | Réduction par $2.89\times$ du nombre d'origines (et par $2.89^2 \approx 8.35\times$ d'une matrice dense origines $\times$ cibles). |
| **`Pct_True_Intersection`** | **`22.34%`** | Plus d'un cinquième des ancres `origin_res11` sont élues directement sur un carrefour réel (degré $\ge 3$). |
| **Répartition `flow_direction`** | **`72.39%` `TWOWAY` / `25.00%` `ONEWAY` / `2.61%` `PEDESTRIAN_ONLY`** | Reflète les plans de circulation bruxellois (quartiers apaisés à sens uniques et zones piétonnes). |
| **Distribution `d_orig_offset_m`** | **Médiane = `14.43 m` / `P90 = 21.19 m` / `Max = 54.14 m`** | Décalage euclidien pur (`1.0x`) médian de $14{,}43\text{ m}$ ($\sim 10{,}8\text{ s}$ à pied, $\sim 1{,}5\text{ s}$ en voiture). |
| **Sonde `PROBE_OFFSET_OVER_80M`** | **`cells_over_80.0m = 0` (`max_observed = 54.14m <= 80.0m`) — `OK`** | 100 % des offsets restent strictement sous le plafond d'alerte `max_offset_alert_m = 80.0 m`. |

---

## 4. Tri Spatial `Z-Order` (`[GLOBAL-ARC-50]`), Throttling Parquet (`[GLOBAL-ARC-43]`) & Validation `_verify_z_order_sorting`

### 4.1. Clés de Tri `ORDER BY` par Livrable GeoParquet (`core/audit/utils_contract_validator.py`)
Les index H3 64 bits suivent une courbe à remplissage d'espace hiérarchique (*Space-Filling Curve*) : deux hexagones proches sur le terrain possèdent des entiers `int64` proches. En imposant un tri `ORDER BY` strict avant chaque export GeoParquet (`ExportAndAuditMixin.export_and_validate`), le moteur garantit une localité spatiale maximale sur disque, vérifiée en **Zero-Trust** avant validation du fichier par `_verify_z_order_sorting()` (`core/audit/utils_contract_validator.py`) :

| Clé de Tri Spatial `ORDER BY` (`[GLOBAL-ARC-50]`) | Fichiers GeoParquet Soumis à la Vérification `_verify_z_order_sorting` | Condition de Détection dans `validate_parquet_file_contract` |
| :--- | :--- | :--- |
| **`ORDER BY h3_res12 ASC`** | `ov_road_magnets_res12`, `ov_magnet_bosa_stats_res12`, `ov_magnet_nuisances_res12`, `gtfs_magnet_nuisances_res12`, `super_magnet_index`, `magnet_pyramid_scores_res12`, `ov_origin_res12_to_res11_map`, `res12_tt_matrix`, `wide_feature_bool_res12`, `wide_feature_count_res12` | `is_res12 = ("h3_res12" in expected_contract and "entity_role" not in expected_contract and "road_id" not in expected_contract)` (vérifie `prev_h3 > h3_res12 == 0` en une passe SQL `LAG(h3_res12)`). |
| **`ORDER BY origin_res11 ASC`** | `ov_origins_res11.parquet` (`OVERTURE 58`), `edges_res11_cache` (`INFRA 50`, `ORDER BY origin_res11 ASC, target_res11 ASC, mode ASC`) | `"origin_res11" in expected_contract` (`z_order_col = "origin_res11"`). |
| **`ORDER BY target_res11 ASC`** | `elected_nms_poles_res11.parquet` (`ISO 25`), `targets_0d_point_res11.parquet` (`ISO 31`), `targets_0d_overture_res11` & `ov_targets_1d_line_res11` (`OVERTURE 60`) | `"target_res11" in expected_contract and "entry_strategy" not in expected_contract` (`z_order_col = "target_res11"`). |
| **`ORDER BY target_node_id ASC`** | `ov_targets_2d_single_street.parquet`, `ov_targets_2d_multi_street.parquet` (`OVERTURE 60`) | `"target_node_id" in expected_contract` (`z_order_col = "target_node_id"`). |
| **`ORDER BY parent_res9 ASC`** | `macro_edges_res9_cache` (`INFRA 50`), `transit_probes_res9_cache` (`INFRA 55`) | `"parent_res9" in expected_contract` (`z_order_col = "parent_res9"`). |
| **`ORDER BY origin_res12 ASC`** | `res12_tt_edges.parquet` (`ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`, `ISO 37`) | `"origin_res12" in expected_contract and "target_res12" in expected_contract` (`z_order_col = "origin_res12"`). |
| **`ORDER BY h3_cell ASC, hierarchy_level ASC, division_id ASC`** | `division_h3_res9_bridge.parquet` (`OVERTURE 30`) | `is_div_bridge = ("h3_cell" in expected_contract and "hierarchy_level" in expected_contract)` (vérifie l'ordre lexicographique sur le triplet `(h3_cell, hierarchy_level, division_id)`). |
| **`ORDER BY mode ASC, origin_res ASC, origin_h3 ASC, target_h3 ASC`** | `valhalla_isochrones_pyramid` (`shared_isochrones` `INFRA 40` & `transit_isochrones` `INFRA 45`, `h3_res6_v3`, `[REG-VAL-12]`) | Tri lexicographique strict sur `(mode, origin_res, origin_h3, target_h3)` ; le DAG `EXPORTS` (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`) complète les **`16` étapes** Z-Order (`[GLOBAL-ARC-50]`) sur les clés scalaires `h3_res12`/`h3_res11`/`h3_res9`. |

### 4.2. Synergie entre `Z-Order`, `ROW_GROUP_SIZE = 100000` (`[GLOBAL-ARC-43]`) et *Zone Map Data Skipping*
L'alliance du tri Z-Order (`[GLOBAL-ARC-50]`, `16` étapes multi-DAG incluant `EXPORTS`) et du throttling d'écriture Parquet `ROW_GROUP_SIZE 100000` (`[GLOBAL-ARC-43]`) procure trois gains décisifs de performance et de mémoire :
1. **Compression ZSTD accrue sur colonnes corrélées spatialement** : comme les aimants `h3_res12` adjacents dans un même quartier sont regroupés dans le même Row Group de `100,000` lignes, leurs attributs (`h3_res9`, `municipality_fr`, `road_class`, temps de parcours $tt_1$, drapeaux booléens d'isochrones) présentent de longues séquences constantes compressées par *Run-Length Encoding (RLE)* et dictionnaire ZSTD (capsule complète `benelux_fr_de` `1 752 567 105` lignes en `9 189.057 MB` ZSTD ; sur la référence historique `TEST_ONLY` Bruxelles, `res12_tt_edges.parquet` stocke `33,700,994` arêtes en `111.19 MB` sur disque) ;
2. **Élagage instantané des Row Groups par *Zone Maps* (`min`/`max` int64)** : chaque Row Group Parquet enregistre dans son pied de page la borne minimale et maximale de `h3_res12` ou `origin_res12`. Lorsqu'une requête analytique filtre un intervalle ou une cellule (`WHERE origin_res12 BETWEEN r12_lo AND r12_hi` ou `WHERE origin_res12 = ?` dans `WideTableQueryEngine.query_by_isochrone`), DuckDB saute en $O(1)$ plus de $98\%$ des Row Groups sans les décompresser ;
3. **Chemin primaire pyramide `h3_res6_v3` vs fenêtrage de repli `z_order_window_size = 25000` en `ISO 52`** : sur le chemin primaire **`h3_res6_v3`** (`WideRes12RadialOffsetMixin` + `core/utils/execution/exec_wide12_radial_borders.py`), la pyramide est consommée par lots disjoints triés **`tier_origin_batch_size = 100000`** et streamée par tranches **`border_window_size = 500000`** (maintenant la RAM constante sur `14.97M` cellules `benelux_fr_de`). Ce n'est qu'en mode repli explicite sur `res12_tt_edges.parquet` (`WideRes12MatrixMixin._compute_mode_profile_matrices()` dans `core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py`) que le vecteur trié `h3_r12_vec` est découpé en fenêtres **`z_order_window_size = 25000`** avec pushdown `WHERE e.origin_res12 BETWEEN {r12_lo} AND {r12_hi}`.
