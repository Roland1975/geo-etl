# docs/guides/pipeline_iso/cibles_0d_1d_2d_et_variante_b.md

# `ISO 31` (`prep_targets_0d_point`) & `OVERTURE 60` (`overture_build_routing_targets`) : Cibles `0D_POINT`, `1D_ENTRY`, Polygones `2D` Mono/Multi-Rues & Paradigme **Variante B**

Ce guide documente la préparation des cibles routables au grain `H3 Res 11` au sein de la topologie **`4` DAGs / `29` étapes** (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS` ; baseline commerciale certifiée **`benelux_fr_de`** `14.97M` / `14 968 592` cellules `H3 Res 12`, double sentinelle canonique `TEST_ONLY` **`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t` ; les métriques Bruxelles ci-dessous servent de référence historique `TEST_ONLY`), répartie entre **`ISO 31`** (`prep_targets_0d_point`) et **`OVERTURE 60`** (`overture_build_routing_targets`, produisant `targets_0d_overture_res11`, `ov_targets_1d_line_res11`, `ov_targets_2d_single_street` et `ov_targets_2d_multi_street` sous `derived/routing/`), et détaille l'implémentation SQL du paradigme architectural **Variante B** (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[GLOBAL-ARC-10]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Vue d'Ensemble du Paradigme **Variante B** (`ISO 31` & `OVERTURE 60`)

Dans `config/csv/routing_tuples_cfg.csv` (`813` tuples), l'univers des entités urbaines est partitionné en trois régimes de routage distincts :
1. **`STRATUM_0_NON_ROUTED` (`420` tuples passifs)** : mobilier urbain, adresses BOSA, commerces B2B ou équipements purement locaux qui ne génèrent jamais de cible de routage ;
2. **`STRATUM_1_PROXIMITY_R11`, `STRATUM_2_QUARTER_R10` et `STRATUM_3_CATCHMENT_R9` (`318` tuples diffus + `6` tuples `NMS_POLE`)** : selon le paradigme **Variante B**, les catégories diffuses (`knn_quota = 0`) ne sont **jamais routées individuellement** dans Valhalla. Leurs masses locales sont agrégées sans plafond en `ISO 25` (`build_pyramid_poles_nms`) pour élire les pôles pyramidaux `NMS_POLE` (`6` strates), qui deviennent les seules cibles routables représentatives de ces catégories diffuses ;
3. **`STRATUM_0_DISCRETE_POLE` (`69` tuples discrets routés)** : équipements structurants majeurs (hôpitaux, gares, écoles, universités, mairies, supermarchés avec enseigne, pharmacies, arrêts des `13` opérateurs GTFS, P+R, bornes EV, stations-service, grands parcs, bretelles d'autoroutes et carrefours d'artères primaires/secondaires) qui exigent un temps d'accès individuel exact vers leur porte ou point d'entrée physique.

`ISO 31` et `OVERTURE 60` projettent ces cibles (`knn_quota > 0`) sur la grille routière `ov_origins_res11` selon leur famille géométrique (`geom_family`) :

| Étape Multi-DAG V3 | Famille Géométrique (`geom_family`) | Table GeoParquet Produite | Clé de Tri Z-Order (`[GLOBAL-ARC-50]`) | Référence Historique Bruxelles (`ISO_20261118T213724`) |
| :--- | :---: | :--- | :--- | :--- |
| **`ISO 31` (`prep_targets_0d_point`)** | `0D_POINT` (`POI`, `TRANSIT_STOP`, `NMS_POLE`) | `targets_0d_point_res11.parquet` (`17` cols) | `ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC` | **`7,836` entités qualifiées** (`31` tuples actifs) $\to$ **`6,564` ancres `target_res11`** (`16.23%` de gain intra-cellule, `100.00%` co-localisées). |
| **`OVERTURE 60` (`overture_build_routing_targets`)** | `0D_POINT` Overture & `1D_ENTRY` (`ROAD` : bretelles et artères) | `derived/routing/targets_0d_overture_res11.parquet` (`17` cols), `ov_targets_1d_line_res11.parquet` (`17` cols) | `ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC` | **`47,596` candidats `1D` bruts** (`4` tuples) $\to$ **`5,367` ancres `target_res11`** (`466` échantillons de viaducs purgés). |
| **`OVERTURE 60` (`overture_build_routing_targets`)** | `2D_POLY` Mono-Rue (`n_adjacent_streets == 1`) | `derived/routing/ov_targets_2d_single_street.parquet` (`28` cols) | `ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC, anchor_res11 ASC` | **`1,551` polygones mono-rue** (`21` tuples) : **`3,182` cellules `Res 11` brutes $\to$ `1,660` cibles retenues** (`1.92x`). |
| **`OVERTURE 60` (`overture_build_routing_targets`)** | `2D_POLY` Multi-Rues (`n_adjacent_streets > 1`) | `derived/routing/ov_targets_2d_multi_street.parquet` (`28` cols) | `ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC, anchor_res11 ASC` | **`1,359` polygones multi-rues** (`21` tuples) : **`12,181` cellules `Res 11` brutes $\to$ `4,856` entrées retenues** (`2.51x`). |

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
1. **Déduplication multi-aimants (`dedup_0d`, lignes 75-96)** : une même entité `0D` pouvant être snappée sur plusieurs aimants `h3_res12` en **`OVERTURE 50`** (`overture_build_morphology_store`) et **`ISO 15`** (`enrich_gtfs_layer_res12`), la CTE `dedup_0d` retient une seule ligne par `(tuple_slug, entity_id)` en priorisant `is_colocated_origin_res11 DESC, d_tgt_offset_m ASC, c.target_res11 ASC`, où le décalage total combine la distance façade-chaussée et l'offset intra-cellule `Res 12 -> Res 11` :
   $$d_{\text{tgt\_offset\_m}} = \text{ROUND}\big(d_{\text{facade\_m}}(e, c_{12}) + \text{COALESCE}(d_{\text{orig\_offset\_m}}(c_{12}),\; 0.0),\; 2\big)$$
2. **Union `1NF` avec `elected_nms_poles_res11.parquet` (`nms_poles`, lignes 97-117)** : les `316` pôles NMS élus à l'étape `25` sont convertis au schéma `17` colonnes de `targets_0d_point_res11.parquet` avec `entity_role = 'NMS_POLE'`, `primary_cat = 'pyramid_nms'`, `target_res11 = p.attached_origin_res11`, et `d_tgt_offset_m = p.d_tgt_offset_m`.
3. **Métriques réelles sur Bruxelles (`31_prep_targets_0d_point/reports/01_report_targets_0d_colocation_and_hygiene.txt`)** :
   - **`7,836` entités `0D` qualifiées** (`316` `NMS_POLE` + `2,640` `POI` + `4,880` `TRANSIT_STOP` STIB/De Lijn/TEC/SNCB) compactées en **`6,564` ancres `target_res11` uniques** (**`16.23%` de gain intra-cellule**), avec **`100.00%` de co-localisation** sur `origins_res11`.

---

## 3. OVERTURE Stage `60` (`overture_build_routing_targets`, volet `1D_ENTRY`) — Jonctions de Bretelles Autoroutières vs Carrefours Réels d'Artères & Anti-Fuite de Viaduc

OVERTURE Stage `60` (`core/sql/overture_build_routing_targets/01_ov_origins_and_targets_0d_1d.sql`) transforme les cibles routières de `ov_highway_access_targets.parquet` (`OVERTURE 48`) et les segments de `ov_road_topology_res12.parquet` (**`OVERTURE 48`**, `overture_build_road_network`) en nœuds d'entrée `1D_ENTRY` (`derived/routing/ov_targets_1d_line_res11.parquet`) selon deux stratégies distinctes (`config/csv/routing_tuples_cfg.csv`) :

### 3.1. `ONRAMP_JUNCTION_RES11` (`highway_motorway_onramp` & `highway_motorway_axis`) et Garde-Fou Anti-Viaduc (`[REG-VAL-06]`)
Un citoyen ne peut pas entrer en voiture sur une autoroute au milieu d'un viaduc, d'un pont ou d'une tranchée dépourvue de bretelle d'accès !
1. **Pour `highway_motorway_onramp`** : chaque bretelle d'accès (`motorway_link`) est rattachée par Hash Join `h3_res8` à l'ancre du réseau habitable `ov_origins_res11` la plus proche dans un rayon de `onramp_junction_max_dist_m = 250.0 m` (`d2 <= 62500.0 m2`).
2. **Pour `highway_motorway_axis`** : le SQL vérifie pour chaque échantillon de pleine voie autoroutière (`motorway`, `trunk`) s'il existe au moins une bretelle d'accès à $\le 250\text{ m}$ (`has_nearby_onramp = TRUE`). La requête finale applique le filtre strict **`WHERE has_nearby_onramp OR no_onramps_in_toi`** :
   - Sur un TOI normal doté d'échangeurs (comme Bruxelles), **100 % des échantillons de pleine voie autoroutière situés à $> 250\text{ m}$ d'une bretelle d'accès sont purgés** ;
   - Le repli `OR no_onramps_in_toi` assure uniquement la résilience sur un micro-TOI de test qui contiendrait un tronçon d'autoroute sans bretelle.

### 3.2. `TRUE_INTERSECTION_RES11` (`highway_primary_road` & `highway_secondary_road`)
Pour le réseau artériel primaire et secondaire, un automobiliste ne s'engage sur l'artère qu'au niveau d'un carrefour. Le SQL filtre donc strictement **`WHERE is_true_intersection`** (nœuds topologiques de degré $\ge 3$ identifiés en **`OVERTURE 48`**, `overture_build_road_network`), puis déduplique les candidats par `PARTITION BY tuple_slug, target_res11`.

### 3.3. Métriques de Référence Historique sur Bruxelles (`1D_ENTRY`)

| `Tuple_Slug` | `Entry_Strategy` | `Raw_Candidates` | `Uniq_Target_Res11` | `True_Intersection_Pct` | `Colocated_Origin_Res11_Pct` | `Compression_Gain_x` |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **`highway_motorway_axis`** | `ONRAMP_JUNCTION_RES11` | `1,214` | **`617`** | `17.99%` | `77.63%` | **`1.97x`** (`466` échantillons de viaducs/pleine voie purgés, `PROBE_MOTORWAY_VIADUCT_LEAK = 0` — `OK`) |
| **`highway_motorway_onramp`** | `ONRAMP_JUNCTION_RES11` | `942` | **`779`** | `24.78%` | `79.59%` | **`1.21x`** |
| **`highway_primary_road`** | `TRUE_INTERSECTION_RES11` | `21,366` | **`1,766`** | **`100.00%`** | **`100.00%`** | **`12.10x`** |
| **`highway_secondary_road`** | `TRUE_INTERSECTION_RES11` | `24,074` | **`2,205`** | **`100.00%`** | **`100.00%`** | **`10.92x`** |

---

## 4. OVERTURE Stage `60` (`overture_build_routing_targets`, volet `2D_POLY`) — Périmètres Mono-Rue vs Multi-Rues, Portes $\le 5\text{ m}$, Sentiers $\le 5\text{ m}$ & Tiers `R1 / R2 / R3` (`Zéro h3_res12`)

### 4.1. Qualification des Périmètres `2D_POLY` Directement au Grain `H3 Res 11` (`core/sql/overture_build_routing_targets/02_ov_targets_2d_and_nms_masses.sql`)
Pour modéliser l'accès réel aux grands équipements polygonaux (`21` tuples `2D_POLY` : parcs `lu_park__park`, écoles, campus universitaires, hôpitaux, supermarchés, stations-service, emprises ferroviaires `lu_transportation__railway`), OVERTURE Stage `60` produit les deux artefacts `derived/routing/ov_targets_2d_single_street.parquet` et `derived/routing/ov_targets_2d_multi_street.parquet` directement au grain **`h3_res11` (`Zéro dépendance h3_res12`)** :
1. **Agrégation de la voirie au grain `h3_res11`** : regroupe `ov_road_topology_res12` par `h3_res11 = h3_to_parent_macro(h3_res12, 11)` et `street_key`, en marquant `is_ped_path = TRUE` pour les chemins piétons (`footway`, `path`, `pedestrian`, `cycleway`, `steps`, `living_street`, `track`, `bridleway`) ;
2. **Qualification des liens façade-rue** : retient toute cellule routière `h3_res11` située à $\le 25{,}0\text{ m}$ (`facade_max_dist_m = 25.0`) du contour extérieur `ST_Boundary(p.poly_geom)` (`p.bnd_geom` en `EPSG:3035`) du polygone. Pour un bâtiment d'école ou d'hôpital niché en cœur d'îlot à $> 25\text{ m}$ de la rue, le repli `courtyard_links` active automatiquement la rue la plus proche jusqu'à `courtyard_fallback_max_dist_m = 100.0 m` (`is_courtyard_fallback = TRUE`) ;
3. **Détection des vraies portes d'adresse $\le 5\text{ m}$ et des croisements de sentiers $\le 5\text{ m}$** :
   - `has_true_bosa_door = TRUE` si une adresse Overture qualifiée se trouve à $\le 5{,}0\text{ m}$ (`bosa_door_max_dist_m = 5.0`) de la façade du polygone sur cette cellule `h3_res11` ;
   - `has_path_crossing = TRUE` si un sentier piéton (`is_ped_path`) croise ou touche la bordure du polygone à $\le 5{,}0\text{ m}$ (`path_crossing_max_dist_m = 5.0`), identifiant les vraies grilles d'entrée d'un parc !
4. **Partitionnement strict Mono-Rue vs Multi-Rues** : `n_adjacent_streets = COUNT(DISTINCT street_key)`. Les polygones ayant **`n_adjacent_streets == 1`** alimentent `ov_targets_2d_single_street.parquet`, et ceux ayant **`n_adjacent_streets > 1`** alimentent `ov_targets_2d_multi_street.parquet`.

### 4.2. Comparaison Mathématique et SQL Exacte : Mono-Rue vs Multi-Rues (`core/sql/overture_build_routing_targets/02_ov_targets_2d_and_nms_masses.sql`)

| Dimension Technique | Volet Mono-Rue (`n_adjacent_streets == 1` -> `ov_targets_2d_single_street.parquet`) | Volet Multi-Rues (`n_adjacent_streets > 1` -> `ov_targets_2d_multi_street.parquet`) |
| :--- | :--- | :--- |
| **Filtrage préalable par `entry_strategy`** | Toutes les cellules de l'unique rue bordante sont candidates, triées par `has_true_bosa_door DESC, has_path_crossing DESC, dist_to_bnd_m ASC`. | **3 stratégies de filtrage** : 1) `PATH_CROSSING_OR_FACADE` (`lu_park__park`) retient uniquement `has_path_crossing = TRUE` (repli façade si le parc n'a aucun sentier) ; 2) `ADDR_OR_FACADE` retient les portes d'adresse/passages ou la meilleure cellule de chaque rue (`st_fac_rk = 1`) ; 3) **`TERMINAL_BLD_ONLY` (`lu_transportation__railway`)** retient exclusivement les cellules dotées d'un bâtiment/gare ou d'une adresse (`is_terminal_cell = TRUE`), éliminant le ballast ferroviaire en pleine voie ! |
| **Tier 1 (`raw_r11_cnt BETWEEN 1 AND 3 AND area_m2 < 25000`)** | **`R1_1_AT_RES11`** : **1 ancre `Res 11`** (`rk_best = 1`, porte d'adresse la plus proche). | **`R1_1_AT_RES11`** : **1 ancre `Res 11`** (`r12_rk = 1`). |
| **Tier 2 (`raw_r11_cnt BETWEEN 4 AND 10 AND area_m2 < 25000`)** | **`R2_2_AT_RES11`** : **2 ancres `Res 11` aux deux extrémités opposées de la longue façade** grâce au double classement diagonal en projection métrique **`EPSG:3035`** (reprojection `OGC:CRS84 -> EPSG:3035` avec `always_xy = true` `[GLOBAL-ARC-10]`) : `rk_s = 1` sur `ORDER BY (x_3035 + y_3035) ASC` et `rk_e = 1` sur `ORDER BY (x_3035 + y_3035) DESC` ! | **`R2_3_AT_RES11`** : **jusqu'à 3 ancres `Res 11` distribuées sur des rues distinctes** grâce à `st_rk = ROW_NUMBER() OVER (PARTITION BY entity_id, street_key ...)` puis `r12_rk = ROW_NUMBER() OVER (PARTITION BY entity_id ORDER BY st_rk ASC, has_true_bosa_door DESC...) <= 3` : garantit 1 entrée sur chaque rue bordante avant d'ajouter une 2e entrée sur la même rue ! |
| **Tier 3 (`raw_r11_cnt >= 11 OR area_m2 >= 25000`)** | **`R3_2_AT_RES10`** : regroupe la façade par cellule parente `target_node_id = h3_to_parent_macro(h3_res11, 10)` (`overflow_target_res = 10`) et retient **au plus 2 ancres `Res 10`** (`r10_node_rk <= 2`), chacune représentée par sa meilleure cellule `anchor_res11`. | **`R3_ALL_AT_RES10`** : regroupe le périmètre par cellule parente `target_node_id = h3_to_parent_macro(h3_res11, 10)` (`r10_cell_rk = 1`) et retient **toutes les cellules `Res 10` d'entrée qualifiées sans plafond arbitraire** (`WHERE tier_code = 'R3_ALL_AT_RES10'`), permettant d'entrer dans la Forêt de Soignes, le Parc du Cinquantenaire ou le campus de l'ULB par n'importe quel côté ! |

### 4.3. Métriques de Référence Historique sur Bruxelles (`2D_POLY`)
- **Volet Mono-Rue (`ov_targets_2d_single_street.parquet`)** : `bld_education__school` (`579` écoles mono-rue : `554` `R1`, `25` `R2`, `943 -> 589` cibles, gain **`1.60x`**), `lu_education__school` (`224` emprises scolaires : `171` `R1`, `39` `R2`, `14` `R3`, `83.0%` `True_Addr%`, `600 -> 256` cibles, gain **`2.34x`**), `lu_park__park` (`189` parcs mono-rue : `150` `R1`, `24` `R2`, `15` `R3`, `82.0%` `Path_Cross%`, `478 -> 223` cibles, gain **`2.14x`**).
- **Volet Multi-Rues (`ov_targets_2d_multi_street.parquet`)** :
  - `lu_park__park` (`450` parcs multi-rues : `100` `R1`, `181` `R2`, `169` `R3`, **`96.4%` de `Path_Cross%` $\le 5\text{ m}$**) passe de `5,981` cellules `Res 11` de périmètre à **`2,369` entrées qualifiées** (gain **`2.52x`**) ;
  - `lu_education__school` (`434` écoles multi-rues : `55` `R1`, `274` `R2`, `105` `R3`, **`90.8%` de `True_Addr%` $\le 5\text{ m}$**) passe de `3,147` cellules à **`1,314` entrées** (gain **`2.39x`**) ;
  - `lu_transportation__railway` (`28` emprises ferroviaires multi-rues) passe de `296` cellules de périmètre à seulement **`54` entrées terminales de gare** (gain **`5.48x`** grâce à `TERMINAL_BLD_ONLY`).
