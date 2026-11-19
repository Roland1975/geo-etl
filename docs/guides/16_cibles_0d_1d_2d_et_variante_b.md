# docs/guides/16_cibles_0d_1d_2d_et_variante_b.md
# VERSION ID: 01

# Guide 16 — Étapes `31` $\rightarrow$ `34` : Cibles `0D_POINT`, Hygiène Souveraine & Union `NMS_POLE` (`31`), Segments `1D_ENTRY` (`32`), Polygones `2D` Mono-Rue (`33`) vs Multi-Rues (`34`) & Paradigme **Variante B**

Ce guide documente les quatre étapes parallélisables de préparation des cibles routables au grain `H3 Res 11` (**Étapes `31`, `32`, `33` et `34`**) et détaille l'implémentation SQL du paradigme architectural **Variante B** (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[GLOBAL-ARC-10]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Vue d'Ensemble du Paradigme **Variante B** (Étapes `31` à `34`)

Dans `config/csv/routing_tuples_cfg.csv` (`795` tuples), l'univers des entités urbaines est partitionné en trois régimes de routage distincts :
1. **`STRATUM_0_NON_ROUTED` (`420` tuples passifs)** : mobilier urbain, adresses BOSA, commerces B2B ou équipements purement locaux qui ne génèrent jamais de cible de routage ;
2. **`STRATUM_1_PROXIMITY_R11`, `STRATUM_2_QUARTER_R10` et `STRATUM_3_CATCHMENT_R9` (`324` tuples diffus + `6` tuples `NMS_POLE`)** : selon le paradigme **Variante B**, les `324` catégories de commerces, restaurants, boulangeries et cabinets médicaux diffus (`knn_quota = 0`) ne sont **jamais routées individuellement** dans Valhalla. Leurs masses locales ont été agrégées sans plafond à l'étape `25` (`build_pyramid_poles_nms`) pour élire les **`316` pôles pyramidaux `NMS_POLE`** (`6` strates), qui deviennent les seules cibles routables représentatives de ces `324` catégories diffuses ;
3. **`STRATUM_0_DISCRETE_POLE` (`45` tuples discrets routés)** : équipements structurants majeurs (hôpitaux, gares SNCB, écoles, universités, mairies, supermarchés avec enseigne, pharmacies, arrêts STIB/De Lijn/TEC, P+R, bornes EV, stations-service, grands parcs, bretelles d'autoroutes et carrefours d'artères primaires/secondaires) qui exigent un temps d'accès individuel exact vers leur porte ou point d'entrée physique.

Les quatre étapes `31` à `34` projettent ces **`45` tuples discrets + `6` tuples `NMS_POLE` (`51` tuples à `knn_quota > 0`, plus les tuples éligibles de `STRATUM_0_DISCRETE_POLE`)** sur la grille routière `origins_res11` selon leur famille géométrique (`geom_family`) :

| Étape DAG | Famille Géométrique (`geom_family`) | Table GeoParquet Produite | Clé de Tri Z-Order (`[GLOBAL-ARC-50]`) | Volume Réel Bruxelles (`ISO_20261118T213724`) |
| :--- | :---: | :--- | :--- | :--- |
| **`31` (`prep_targets_0d_point`)** | `0D_POINT` (`POI`, `TRANSIT_STOP`, `NMS_POLE`) | `targets_0d_point_res11.parquet` (`17` cols) | `ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC` | **`7,836` entités qualifiées** (`31` tuples actifs) $\to$ **`6,564` ancres `target_res11`** (`16.23%` de gain intra-cellule, `100.00%` co-localisées). |
| **`32` (`prep_targets_1d_line`)** | `1D_ENTRY` (`ROAD` : bretelles et artères) | `targets_1d_line_res11.parquet` (`17` cols) | `ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC` | **`47,596` candidats bruts** (`4` tuples) $\to$ **`5,367` ancres `target_res11`** (`466` échantillons de viaducs purgés). |
| **`33` (`prep_targets_2d_single_street`)** | `2D_POLY` Mono-Rue (`n_adjacent_streets == 1`) | `targets_2d_single_street.parquet` (`27` cols) | `ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC, anchor_res11 ASC` | **`1,551` polygones mono-rue** (`21` tuples) : **`3,182` cellules `Res 11` brutes $\to$ `1,660` cibles retenues** (`1.92x`). |
| **`34` (`prep_targets_2d_multi_street`)** | `2D_POLY` Multi-Rues (`n_adjacent_streets > 1`) | `targets_2d_multi_street.parquet` (`27` cols) | `ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC, anchor_res11 ASC` | **`1,359` polygones multi-rues** (`21` tuples) : **`12,181` cellules `Res 11` brutes $\to$ `4,856` entrées retenues** (`2.51x`). |

---

## 2. Étape `31` (`prep_targets_0d_point`) — Filtre d'Hygiène Souveraine, Corroboration Bâtiment/Land-Use `Res 11` & Union `NMS_POLE`

### 2.1. Corroboration Spatiale `tmp_corrob_bld_lu_r11` et les 3 Règles d'Hygiène Souveraine (`core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql:5-68`)
Les bases de points d'intérêt collaboratives ou commerciales (Overture `places_place`) contiennent de nombreux faux positifs sémantiques : une annexe administrative ou un parking communal tagué `town_hall`, un cabinet de kinésithérapie ou un laboratoire d'analyses tagué `hospital`, ou un night-shop de $25\text{ m}^2$ tagué `grocery_store`. S'ils n'étaient pas filtrés, ces faux positifs court-circuiteraient le temps d'accès $tt_1$ vers la vraie mairie, le vrai centre hospitalier ou le vrai supermarché !

Le script `01_targets_0d_and_hygiene.sql` construit d'abord la table de corroboration **`tmp_corrob_bld_lu_r11`** (lignes 5-25) qui inspecte sur chaque cellule `h3_res11` la présence d'un bâtiment (`BUILDING`) ou d'une emprise (`LAND_USE`) nommé(e) corroborant une administration (`has_named_gov_bld`) ou un complexe hospitalier (`has_named_hosp_poly`), puis applique le **Filtre d'Hygiène Souveraine (`is_hygiene_valid`, lignes 47-68)** sur les trois catégories critiques :

| `tuple_slug` Ciblé | Exclusions Lexicales Strictes (`NOT regexp_matches(...)`) | Condition de Corroboration Positive Obligatoire (`AND (...)`) | Exemples Réels Purgés à Bruxelles (`PROBE_SOVEREIGN_HYGIENE_REJECTED_POIS`) |
| :--- | :--- | :--- | :--- |
| **`poi_government_office__town_hall` & `poi_government_office__government_office`** | `annexe\|dépôt\|depot\|garage\|parking\|auto-école\|rijschool\|syndicat\|vakbond\|cimetière\|begraafplaats\|crèche\|kinderdagverblijf\|bibliothèque\|bibliotheek\|police\|politie\|pompier\|brandweer\|cpas\|ocmw` | `has_named_gov_bld = TRUE` sur la même cellule `h3_res11` **OU** nom matchant `(maison communale\|hôtel de ville\|hotel de ville\|stadhuis\|gemeentehuis\|administration communale\|gemeentebestuur)` | Dépôts communaux, annexes techniques, bureaux de police locale et antennes CPAS/OCMW mal catégorisés. |
| **`poi_hospital__hospital`** | `dentiste\|dental\|tandarts\|kiné\|kine\|fysio\|physio\|vétérinaire\|veterin\|dierenarts\|pharmacie\|apotheek\|opticien\|optiek\|ambulance\|morgue\|funérarium\|maison de repos\|rusthuis\|woonzorg\|crèche\|laborabo\|blood\|sang` | `has_named_hosp_poly = TRUE` sur la même cellule `h3_res11` **OU** nom matchant le dictionnaire hospitalier belge `(hôpital\|hopital\|hospital\|clinique\|kliniek\|ziekenhuis\|chu\b\|uz\b\|chirec\|cavell\|molière\|brugmann\|erasme\|saint-luc\|saint-pierre\|bordet\|delta\|iris\|huderf\|valida\|reinaert\|st-elisabeth\|sint-jan\|st-jean\|az\b)` | `Centre Médical Pédiatrique`, `Hôpital Delta - Morgue`, cabinets dentaires et maisons médicales de quartier. |
| **`poi_food_and_beverage_store__grocery_store`** | Toute épicerie indépendante sans enseigne reconnue | `has_explicit_brand = TRUE` **OU** nom/marque matchant une chaîne de supermarchés reconnue (`delhaize\|carrefour\|aldi\|lidl\|colruyt\|okay\|intermarch\|spar\b\|match\b\|smatch\|louis delhaize\|proxy\|shop & go\|market\|express\|albert heijn\|ah\b\|jumbo\|bio-planet\|färm\|farm\|sequoia\|biomarché\|barn\|the barn\|naturalia\|biocoop\|delitraiteur\|rob\b\|picard\|cora\b\|makro\|leader price\|renmans\|cru\b\|eat & go\|white night\|freshmed`) | Épiceries de nuit, primeurs de quartier et supérettes exotiques sans enseigne (qui restent comptés en étape `25` dans la masse `N1_RETAIL_DAILY`, mais n'usurpent pas le quota discret `supermarket_anchor` !). |

### 2.2. Déduplication par `entity_id`, Calcul de `d_tgt_offset_m` & Union avec les `316` Pôles `NMS_POLE` (`01_targets_0d_and_hygiene.sql:74-118`)
1. **Déduplication multi-aimants (`dedup_0d`, lignes 75-96)** : une même entité `0D` pouvant être snappée sur plusieurs aimants `h3_res12` en étape `19`, la CTE `dedup_0d` retient une seule ligne par `(tuple_slug, entity_id)` en priorisant `is_colocated_origin_res11 DESC, d_tgt_offset_m ASC, c.target_res11 ASC`, où le décalage total combine la distance façade-chaussée et l'offset intra-cellule `Res 12 -> Res 11` :
   $$d_{\text{tgt\_offset\_m}} = \text{ROUND}\big(d_{\text{facade\_m}}(e, c_{12}) + \text{COALESCE}(d_{\text{orig\_offset\_m}}(c_{12}),\; 0.0),\; 2\big)$$
2. **Union `1NF` avec `elected_nms_poles_res11.parquet` (`nms_poles`, lignes 97-117)** : les `316` pôles NMS élus à l'étape `25` sont convertis au schéma `17` colonnes de `targets_0d_point_res11.parquet` avec `entity_role = 'NMS_POLE'`, `primary_cat = 'pyramid_nms'`, `target_res11 = p.attached_origin_res11`, et `d_tgt_offset_m = p.d_tgt_offset_m`.
3. **Métriques réelles sur Bruxelles (`31_prep_targets_0d_point/reports/01_report_targets_0d_colocation_and_hygiene.txt`)** :
   - **`7,836` entités `0D` qualifiées** (`316` `NMS_POLE` + `2,640` `POI` + `4,880` `TRANSIT_STOP` STIB/De Lijn/TEC/SNCB) compactées en **`6,564` ancres `target_res11` uniques** (**`16.23%` de gain intra-cellule**), avec **`100.00%` de co-localisation** sur `origins_res11`.

---

## 3. Étape `32` (`prep_targets_1d_line`) — Jonctions de Bretelles Autoroutières vs Carrefours Réels d'Artères & Anti-Fuite de Viaduc

L'étape `32` (`core/sql/prep_targets_1d_line/01_targets_1d_onramps_and_intersections.sql`) transforme les `14,748` cibles routières brutes de `highway_access_targets.parquet` et les segments de `road_topology_res12.parquet` en nœuds d'entrée `1D_ENTRY` selon deux stratégies distinctes (`config/csv/routing_tuples_cfg.csv`) :

### 3.1. `ONRAMP_JUNCTION_RES11` (`highway_motorway_onramp` & `highway_motorway_axis`) et Garde-Fou Anti-Viaduc (`[REG-VAL-06]`)
Un citoyen ne peut pas entrer en voiture sur une autoroute au milieu d'un viaduc, d'un pont ou d'une tranchée dépourvue de bretelle d'accès !
1. **Pour `highway_motorway_onramp` (`tmp_1d_onramps`, lignes 5-23)** : chaque bretelle d'accès (`motorway_link`) est rattachée par Hash Join `h3_res8` à l'ancre du réseau habitable `origins_res11` la plus proche dans un rayon de `onramp_junction_max_dist_m = 250.0 m` (`d2 <= 62500.0 m2`).
2. **Pour `highway_motorway_axis` (`tmp_1d_axis_candidates`, lignes 25-56 et 83)** : la CTE `onramp_check` vérifie pour chaque échantillon de pleine voie autoroutière (`motorway`, `trunk`) s'il existe au moins une bretelle `tmp_1d_onramps` à $\le 250\text{ m}$ (`has_nearby_onramp = TRUE`). La requête finale applique le filtre strict **`WHERE a.has_nearby_onramp OR a.no_onramps_in_toi`** (ligne 83) :
   - Sur un TOI normal doté d'échangeurs (comme Bruxelles), **100 % des échantillons de pleine voie autoroutière situés à $> 250\text{ m}$ d'une bretelle d'accès sont purgés** ;
   - Le repli `OR a.no_onramps_in_toi` (`NOT EXISTS (SELECT 1 FROM tmp_1d_onramps)`) assure uniquement la résilience sur un micro-TOI de test qui contiendrait un tronçon d'autoroute sans bretelle.

### 3.2. `TRUE_INTERSECTION_RES11` (`highway_primary_road` & `highway_secondary_road`)
Pour le réseau artériel primaire et secondaire (`tmp_1d_arterial_candidates`, lignes 58-72), un automobiliste ne s'engage sur l'artère qu'au niveau d'un carrefour. Le SQL filtre donc strictement **`WHERE is_true_intersection`** (nœuds topologiques de degré $\ge 3$ identifiés en étape `18`), puis déduplique les candidats par `PARTITION BY tuple_slug, target_res11` (`dedup_1d`, lignes 95-103).

### 3.3. Métriques Réelles sur Bruxelles (`32_prep_targets_1d_line/reports/01_report_targets_1d_onramps_and_intersections.txt`)

| `Tuple_Slug` | `Entry_Strategy` | `Raw_Candidates` | `Uniq_Target_Res11` | `True_Intersection_Pct` | `Colocated_Origin_Res11_Pct` | `Compression_Gain_x` |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **`highway_motorway_axis`** | `ONRAMP_JUNCTION_RES11` | `1,214` | **`617`** | `17.99%` | `77.63%` | **`1.97x`** (`466` échantillons de viaducs/pleine voie purgés, `PROBE_MOTORWAY_VIADUCT_LEAK = 0` — `OK`) |
| **`highway_motorway_onramp`** | `ONRAMP_JUNCTION_RES11` | `942` | **`779`** | `24.78%` | `79.59%` | **`1.21x`** |
| **`highway_primary_road`** | `TRUE_INTERSECTION_RES11` | `21,366` | **`1,766`** | **`100.00%`** | **`100.00%`** | **`12.10x`** |
| **`highway_secondary_road`** | `TRUE_INTERSECTION_RES11` | `24,074` | **`2,205`** | **`100.00%`** | **`100.00%`** | **`10.92x`** |

---

## 4. Étapes `33` & `34` (`prep_targets_2d_single_street` vs `prep_targets_2d_multi_street`) — Périmètres `2D_POLY`, Portes BOSA $\le 5\text{ m}$, Sentiers $\le 5\text{ m}$ & Tiers `R1 / R2 / R3` (`Zéro h3_res12`)

### 4.1. Qualification des Périmètres `2D_POLY` Directement au Grain `H3 Res 11` (`01_poly_perimeter_candidates.sql`)
Pour modéliser l'accès réel aux grands équipements polygonaux (`21` tuples `2D_POLY` : parcs `lu_park__park`, écoles, campus universitaires, hôpitaux, supermarchés, stations-service, emprises ferroviaires `lu_transportation__railway`), les étapes `33` et `34` opèrent directement au grain **`h3_res11` (`Zéro dépendance h3_res12`)** :
1. **Agrégation de la voirie au grain `h3_res11` (`tmp_road_r11`)** : regroupe `road_topology_res12` par `h3_res11 = h3_to_parent_macro(h3_res12, 11)` et `street_key`, en marquant `is_ped_path = TRUE` pour les chemins piétons (`footway`, `path`, `pedestrian`, `cycleway`, `steps`, `living_street`, `track`, `bridleway`) ;
2. **Qualification des liens façade-rue (`tmp_poly_raw_r11_links`)** : retient toute cellule routière `h3_res11` située à $\le 25{,}0\text{ m}$ (`facade_max_dist_m = 25.0`) du contour extérieur `ST_Boundary(p.geom_3812)` du polygone. En étape `33`, si un bâtiment d'école ou d'hôpital est niché en cœur d'îlot à $> 25\text{ m}$ de la rue, la CTE `courtyard_links` (`01_poly_perimeter_candidates.sql:46-58`) active automatiquement un repli sur la rue la plus proche jusqu'à `courtyard_fallback_max_dist_m = 100.0 m` (`is_courtyard_fallback = TRUE`) ;
3. **Détection des vraies portes BOSA $\le 5\text{ m}$ (`tmp_poly_bosa_doors`) et des croisements de sentiers $\le 5\text{ m}$ (`tmp_poly_path_crossings`)** :
   - `has_true_bosa_door = TRUE` si une adresse officielle BOSA (`flt_addr`) se trouve à $\le 5{,}0\text{ m}$ (`bosa_door_max_dist_m = 5.0`) de la façade du polygone sur cette cellule `h3_res11` ;
   - `has_path_crossing = TRUE` si un sentier piéton (`is_ped_path`) croise ou touche la bordure du polygone à $\le 5{,}0\text{ m}$ (`path_crossing_max_dist_m = 5.0`), identifiant les vraies grilles d'entrée d'un parc !
4. **Partitionnement strict Mono-Rue vs Multi-Rues** : la CTE `poly_stats` compte `n_adjacent_streets = COUNT(DISTINCT street_key)`. Les polygones ayant **`n_adjacent_streets == 1`** sont traités par l'étape `33` (`s1_facade_tiers`), et ceux ayant **`n_adjacent_streets > 1`** par l'étape `34` (`sn_perim_tiers`).

### 4.2. Comparaison Mathématique et SQL Exacte : Mono-Rue (`33`) vs Multi-Rues (`34`)

| Dimension Technique | Étape `33` — Mono-Rue (`n_adjacent_streets == 1`, `02_single_street_tiers.sql`) | Étape `34` — Multi-Rues (`n_adjacent_streets > 1`, `02_multi_street_tiers.sql`) |
| :--- | :--- | :--- |
| **Filtrage préalable par `entry_strategy`** | Toutes les cellules de l'unique rue bordante sont candidates, triées par `has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC`. | **3 stratégies de filtrage (`lignes 41-52`)** : 1) `PATH_CROSSING_OR_FACADE` (`lu_park__park`) retient uniquement `has_path_crossing = TRUE` (repli façade si le parc n'a aucun sentier) ; 2) `ADDR_OR_FACADE` retient les portes BOSA/passages ou la meilleure cellule de chaque rue (`st_fac_rk = 1`) ; 3) **`TERMINAL_BLD_ONLY` (`lu_transportation__railway`)** retient exclusivement les cellules dotées d'un bâtiment/gare ou d'une adresse BOSA (`is_terminal_cell = TRUE`), éliminant le ballast ferroviaire en pleine voie ! |
| **Tier 1 (`raw_r11_cnt BETWEEN 1 AND 3 AND area_m2 < 25000`)** | **`R1_1_AT_RES11`** : **1 ancre `Res 11`** (`rk_best = 1`, porte BOSA la plus proche). | **`R1_1_AT_RES11`** : **1 ancre `Res 11`** (`r12_rk = 1`). |
| **Tier 2 (`raw_r11_cnt BETWEEN 4 AND 10 AND area_m2 < 25000`)** | **`R2_2_AT_RES11`** : **2 ancres `Res 11` aux deux extrémités opposées de la longue façade** grâce au double classement diagonal en `EPSG:3812` (`lignes 36-37, 62`) : `rk_start = 1` sur `ORDER BY (x_3812 + y_3812) ASC` et `rk_end = 1` sur `ORDER BY (x_3812 + y_3812) DESC` ! | **`R2_3_AT_RES11`** : **jusqu'à 3 ancres `Res 11` distribuées sur des rues distinctes** grâce à `st_rk = ROW_NUMBER() OVER (PARTITION BY entity_id, street_key ...)` puis `r12_rk = ROW_NUMBER() OVER (PARTITION BY entity_id ORDER BY st_rk ASC, has_true_bosa_door DESC...) <= 3` : garantit 1 entrée sur chaque rue bordante avant d'ajouter une 2e entrée sur la même rue ! |
| **Tier 3 (`raw_r11_cnt >= 11 OR area_m2 >= 25000`)** | **`R3_2_AT_RES10`** : regroupe la façade par cellule parente `target_node_id = h3_to_parent_macro(h3_res11, 10)` (`overflow_target_res = 10`) et retient **au plus 2 ancres `Res 10`** (`r10_node_rk <= 2`), chacune représentée par sa meilleure cellule `anchor_res11`. | **`R3_ALL_AT_RES10`** : regroupe le périmètre par cellule parente `target_node_id = h3_to_parent_macro(h3_res11, 10)` (`r10_cell_rk = 1`) et retient **toutes les cellules `Res 10` d'entrée qualifiées sans plafond arbitraire** (`WHERE tier_code = 'R3_ALL_AT_RES10'`), permettant d'entrer dans la Forêt de Soignes, le Parc du Cinquantenaire ou le campus de l'ULB par n'importe quel côté ! |

### 4.3. Métriques Réelles sur Bruxelles (`33` & `34`)
- **En étape `33` (`Single-Street`)** : `bld_education__school` (`579` écoles mono-rue : `554` `R1`, `25` `R2`, `943 -> 589` cibles, gain **`1.60x`**), `lu_education__school` (`224` emprises scolaires : `171` `R1`, `39` `R2`, `14` `R3`, `83.0%` `True_Addr%`, `600 -> 256` cibles, gain **`2.34x`**), `lu_park__park` (`189` parcs mono-rue : `150` `R1`, `24` `R2`, `15` `R3`, `82.0%` `Path_Cross%`, `478 -> 223` cibles, gain **`2.14x`**).
- **En étape `34` (`Multi-Street`)** :
  - `lu_park__park` (`450` parcs multi-rues : `100` `R1`, `181` `R2`, `169` `R3`, **`96.4%` de `Path_Cross%` $\le 5\text{ m}$**) passe de `5,981` cellules `Res 11` de périmètre à **`2,369` entrées qualifiées** (gain **`2.52x`**) ;
  - `lu_education__school` (`434` écoles multi-rues : `55` `R1`, `274` `R2`, `105` `R3`, **`90.8%` de `True_Addr%` BOSA $\le 5\text{ m}$**) passe de `3,147` cellules à **`1,314` entrées** (gain **`2.39x`**) ;
  - `lu_transportation__railway` (`28` emprises ferroviaires multi-rues) passe de `296` cellules de périmètre à seulement **`54` entrées terminales de gare** (gain **`5.48x`** grâce à `TERMINAL_BLD_ONLY`).
