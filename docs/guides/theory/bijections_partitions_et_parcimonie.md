# docs/guides/theory/bijections_partitions_et_parcimonie.md

# Théorèmes de Structure : Bijections Inter-CSV, Partitions Disjointes & Parcimonie (`~2%`)

Ce guide démontre mathématiquement et empiriquement les **5 théorèmes d'invariance structurelle et de parcimonie** qui relient les tables SSOT `config/csv/*_cfg.csv` et bornent la complexité combinatoire du pipeline `GEO-ETL`.

---

## 1. Théorème 1 — Bijection Niveaux Spatiaux $\leftrightarrow$ Strates de Routage (`level_id` $\leftrightarrow$ `routing_stratum`)

**Énoncé** : Il existe une correspondance hiérarchique déterministe entre les 4 niveaux d'échelle spatiale $A_1$ (`level_id`) et les 5 strates de routage $A_2$ (`_VALID_ROUTING_STRATA`), paramétrée en étape `25` (`build_pyramid_poles_nms`) par les **6 strates pyramidales** de `config/csv/pyramid_strata_nms_cfg.csv` :

| Niveau Spatial (`level_id`) | Strate de Routage (`routing_stratum`) | Pôle Pyramidal (`pole_stratum_slug`) | `h3_res` | `ring_k` / `nms_k` | `tau_low` / `tau_med_urban` / `tau_high` | `tau_abs_floor` / `rel_res8_ratio` / `rural_max` | Groupes Alimentant la Masse (`input_quota_groups_pipe`) | Budgets Modaux (`walk` / `bike` / `tc` / `auto` `s:m`) | Quota K-NN (`q + m`) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :--- | :---: |
| `LEVEL_0_LOCAL` *(implicite)* | `STRATUM_0_NON_ROUTED` | *(Aucun — Présence locale)* | `12` | `0 / 0` | `-` | `-` | `NONE` (`420` tuples non routés) | `0:0` / `0:0` / `0:0` / `0:0` | `0 + 0` |
| `LEVEL_0_DISCRETE` *(implicite)* | `STRATUM_0_DISCRETE_POLE` | *(Aucun — Ancres `0D/1D/2D`)* | `12 -> 11` | `0 / 0` | `-` | `-` | `21` groupes discrets (`69` tuples) | Par groupe dans `routing_tuples_cfg.csv` | `1..3 + 0..1` |
| `LEVEL_1_RES11_RING3` | `STRATUM_1_PROXIMITY_R11` | `nms_n1_retail_daily` | `11` | `3 / 3` | `2.0 / 10.0 / 18.0` | `3.0 / 2.0 / 60` | `nms_n1_retail_daily\|supermarket_anchor\|pharmacy` | `900:1200` / `600:2500` / `0:0` / `0:0` | `1 + 1` |
| `LEVEL_1_RES11_RING3` | `STRATUM_1_PROXIMITY_R11` | `nms_n1_transit_hub_surface` | `11` | `3 / 3` | `1.5 / 7.5 / 12.0` | `2.5 / 2.0 / 60` | `nms_n1_transit_hub_surface\|stop_bus_any\|stop_tram_any` | `900:1200` / `600:2500` / `0:0` / `0:0` | `1 + 0` |
| `LEVEL_2_RES10_RING3` | `STRATUM_2_QUARTER_R10` | `nms_n2_quarter_commercial` | `10` | `3 / 3` | `5.0 / 18.0 / 35.0` | `5.0 / 2.0 / 60` | `nms_n2_quarter_commercial\|supermarket_anchor` | `900:1200` / `900:3500` / `1200:5000` / `600:5000` | `1 + 1` |
| `LEVEL_2_RES10_RING3` | `STRATUM_2_QUARTER_R10` | `nms_n2_health_care_local` | `10` | `3 / 3` | `3.0 / 9.0 / 18.0` | `3.0 / 2.0 / 60` | `nms_n2_health_care_local\|pharmacy` | `900:1200` / `900:3500` / `1200:5000` / `600:5000` | `1 + 1` |
| `LEVEL_2_RES10_RING3` | `STRATUM_2_QUARTER_R10` | `nms_n2_leisure_green_culture` | `10` | `3 / 3` | `2.5 / 10.0 / 18.0` | `3.5 / 2.0 / 60` | `nms_n2_leisure_green_culture\|major_park` | `900:1200` / `900:3500` / `1200:5000` / `600:5000` | `1 + 1` |
| `LEVEL_3_RES9_RING3` | `STRATUM_3_CATCHMENT_R9` | `nms_n3_urban_core_hub` | `9` | `3 / 3` | `20.0 / 60.0 / 150.0` | `25.0 / 2.0 / 60` | `*` (toutes les entités non-adresses actives) | `0:0` / `1200:5000` / `1800:10000` / `900:10000` | `1 + 1` |

*Remarque sur la synergie d'ancrage* : `input_quota_groups_pipe` inclut à la fois les entités diffuses de la strate (`nms_n1_*`, `nms_n2_*`) et les locomotives discrètes correspondantes (`supermarket_anchor`, `pharmacy`, `stop_bus_any`, `stop_tram_any`, `major_park`) afin qu'un supermarché ou une pharmacie renforce le score gravitaire Ring-3 de la rue commerçante ou du pôle de santé adjacent.

---

## 2. Théorème 2 — Bijection `1:1` entre `routing_tuples_cfg.csv` (`813` Tuples) et `wide_isochrone_tuples_cfg.csv` (`813` Tuples)

**Énoncé** : L'application $\Phi : \texttt{routing\_tuples\_cfg.csv} \to \texttt{wide\_isochrone\_tuples\_cfg.csv}$ est une **bijection stricte `1:1` sur les `813` clés primaires `tuple_slug`**, conservant identiquement le sextuplet structurel :

$$\forall s \in \mathcal{T}_{813}, \quad \Phi(s)\big|_{\text{struct}} = \big(\texttt{tuple\_slug},\; \texttt{entity\_role},\; \texttt{primary\_cat},\; \texttt{secondary\_cat},\; \texttt{routing\_stratum},\; \texttt{quota\_group\_slug}\big)$$

Cette bijection est vérifiée dynamiquement au démarrage de l'étape `52` par `WideRes12TuplesMixin.get_wide_isochrone_tuples_cfg()` (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py`) qui lève une `ValueError` taguée `[REG-VAL-08] [GLOBAL-ARC-30]` à la moindre divergence de clé ou de `routing_stratum`.

### Matrice Croisée des `813` Tuples (`routing_stratum` $\times$ Activation Routage / Présence Locale / Isochrones Individuels)

| Strate de Routage (`routing_stratum`) | Total Tuples CSV | `rt.enabled = true` (`ISO 25/31`, `INFRA 50`) | `wt.enabled = true` (`ISO 52`) | `emit_local_col = true` (`has_<slug>` / `<slug>_local_count`) | `emit_individual_iso_cols = true` (`<slug>_<c>m_<mode>_count`) | Détail des Tuples à Isochrones Individuels (`75` au total) |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`STRATUM_0_DISCRETE_POLE`** | **`69`** | `69` | `69` | `69` | **`69`** | Les `69` équipements structurants discrets (`21` groupes K-NN : écoles, hôpitaux, pharmacies, supermarchés, gares et arrêts des `13` opérateurs GTFS, mairies, grands parcs, accès autoroutiers `1D`). |
| **`STRATUM_1_PROXIMITY_R11`** | **`35`** | `33` | `35` | `35` | **`2`** | Uniquement les **`2` pôles NMS** de Niveau 1 : `nms_n1_retail_daily` et `nms_n1_transit_hub_surface` (les `33` tuples diffus n'émettent que leur colonne locale + alimentent `macro_cat_*`). |
| **`STRATUM_2_QUARTER_R10`** | **`267`** | `108` | `267` | `267` | **`3`** | Uniquement les **`3` pôles NMS** de Niveau 2 : `nms_n2_quarter_commercial`, `nms_n2_health_care_local` et `nms_n2_leisure_green_culture` (les `264` tuples diffus n'émettent que leur colonne locale + alimentent `macro_cat_*`). |
| **`STRATUM_3_CATCHMENT_R9`** | **`22`** | `2` | `22` | `21` | **`1`** | Uniquement le **`1` pôle NMS** de Niveau 3 : `nms_n3_urban_core_hub` (`emit_local_col = false`, `emit_individual_iso_cols = true` ; les `21` tuples diffus émettent leur colonne locale + alimentent `macro_cat_*`). |
| **`STRATUM_0_NON_ROUTED`** | **`420`** | `0` | `362` | `362` | **`0`** | `0` tuple routé (`knn_quota = 0`) ; `362` tuples actifs pour la seule présence locale sur façade (`58` tuples techniques/bruit désactivés `wt.enabled = false`). |
| **TOTAL CANONIQUE** | **`813`** | **`212`** | **`755`** | **`754`** | **`75`** | **`69` tuples discrets (`STRATUM_0_DISCRETE_POLE`) + `6` pôles NMS (`STRATUM_1..3`) = `75` tuples.** |

---

## 3. Théorème 3 — Partition Disjointe des `27` `quota_group_slug` Actifs (`5` Cycles Éducatifs $\subset$ `27` Groupes $\to$ `9` `macro_feature_group`)

**Énoncé** : L'ensemble $\mathcal{T}_{\text{routable}}$ des **`393` tuples routables** (`routing_stratum != 'STRATUM_0_NON_ROUTED'`, soit $69 + 35 + 267 + 22 = 393$, tandis que les `420` tuples `STRATUM_0_NON_ROUTED` portent `quota_group_slug = 'NONE'`) est partitionné en exactement **`27` sous-ensembles non vides deux à deux disjoints** :

$$\mathcal{T}_{\text{routable}} = \bigsqcup_{g=1}^{27} \mathcal{G}_g, \qquad |\mathcal{T}_{\text{routable}}| = 393 = \underbrace{69}_{21\text{ groupes } S_0} + \underbrace{35}_{2\text{ groupes } S_1} + \underbrace{267}_{3\text{ groupes } S_2} + \underbrace{22}_{1\text{ groupe } S_3}$$

### Table Complète des `27` `quota_group_slug` Actifs dans `routing_tuples_cfg.csv`

| # | `routing_stratum` | `quota_group_slug` | Nb Tuples (Total / Actifs) | `geom_family` | Quota K-NN (`q + m`) | Budgets Modaux (`walk` / `bike` / `tc` / `auto` `s:m`) | Macro Régional (`INFRA 50/55`) | Projection vers `macro_feature_group` (`ISO 52`) |
| :---: | :--- | :--- | :---: | :--- | :---: | :--- | :---: | :--- |
| `01` | `STRATUM_0_DISCRETE_POLE` | `edu_creche_preschool` | `4 / 4` | `0D_POINT\|2D_POLY` | `2 + 1` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_education` |
| `02` | `STRATUM_0_DISCRETE_POLE` | `edu_kindergarten_primary` | `4 / 4` | `0D_POINT\|2D_POLY` | `2 + 1` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_education` |
| `03` | `STRATUM_0_DISCRETE_POLE` | `edu_secondary_school` | `4 / 4` | `0D_POINT\|2D_POLY` | `2 + 1` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_education` |
| `04` | `STRATUM_0_DISCRETE_POLE` | `edu_higher_university` | `6 / 6` | `0D_POINT\|2D_POLY` | `1 + 1` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_education` |
| `05` | `STRATUM_0_DISCRETE_POLE` | `edu_general_school` | `5 / 5` | `0D_POINT\|2D_POLY` | `2 + 0` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_education` |
| `06` | `STRATUM_0_DISCRETE_POLE` | `hospital` | `3 / 3` | `0D_POINT\|2D_POLY` | `2 + 1` | `900:1200` / `900:4000` / `1800:8000` / `900:8000` | `true` | `macro_cat_healthcare` |
| `07` | `STRATUM_0_DISCRETE_POLE` | `pharmacy` | `3 / 3` | `0D_POINT\|2D_POLY` | `2 + 0` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_healthcare` |
| `08` | `STRATUM_0_DISCRETE_POLE` | `supermarket_anchor` | `2 / 2` | `0D_POINT\|2D_POLY` | `2 + 1` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_grocery` |
| `09` | `STRATUM_0_DISCRETE_POLE` | `major_park` | `1 / 1` | `2D_POLY` | `3 + 1` | `900:1200` / `600:2500` / `1200:4500` / `600:4500` | `false` | `macro_cat_park` |
| `10` | `STRATUM_0_DISCRETE_POLE` | `town_hall` | `2 / 2` | `0D_POINT` | `1 + 1` | `900:1200` / `900:3500` / `1800:8000` / `900:6000` | `true` | `macro_cat_urban_core` |
| `11` | `STRATUM_0_DISCRETE_POLE` | `sncb_rail` | `6 / 6` | `0D_POINT\|2D_POLY` | `2 + 1` | `900:1200` / `900:3500` / `1800:8000` / `900:6000` | `true` | `macro_cat_public_transit` |
| `12` | `STRATUM_0_DISCRETE_POLE` | `stop_metro` | `2 / 2` | `0D_POINT` | `2 + 0` | `900:1200` / `600:2500` / `0:0` / `0:0` | `false` | `macro_cat_public_transit` |
| `13` | `STRATUM_0_DISCRETE_POLE` | `stop_tram_any` | `6 / 6` | `0D_POINT` | `2 + 0` | `900:1200` / `600:2500` / `0:0` / `0:0` | `false` | `macro_cat_public_transit` |
| `14` | `STRATUM_0_DISCRETE_POLE` | `stop_bus_any` | `11 / 11` | `0D_POINT` | `2 + 0` | `600:800` / `0:0` / `0:0` / `0:0` | `false` | `macro_cat_public_transit` |
| `15` | `STRATUM_0_DISCRETE_POLE` | `park_and_ride` | `1 / 1` | `0D_POINT` | `1 + 1` | `600:800` / `900:3500` / `1800:8000` / `900:8000` | `false` | `macro_cat_public_transit` |
| `16` | `STRATUM_0_DISCRETE_POLE` | `highway_motorway_onramp` | `1 / 1` | `1D_ENTRY` | `1 + 1` | `0:0` / `0:0` / `0:0` / `900:10000` | `true` | `macro_cat_highway_access` |
| `17` | `STRATUM_0_DISCRETE_POLE` | `highway_motorway_axis` | `1 / 1` | `1D_ENTRY` | `1 + 1` | `0:0` / `0:0` / `0:0` / `900:10000` | `true` | `macro_cat_highway_access` |
| `18` | `STRATUM_0_DISCRETE_POLE` | `highway_primary_road` | `1 / 1` | `1D_ENTRY` | `2 + 0` | `0:0` / `0:0` / `0:0` / `900:8000` | `true` | `macro_cat_highway_access` |
| `19` | `STRATUM_0_DISCRETE_POLE` | `highway_secondary_road` | `1 / 1` | `1D_ENTRY` | `1 + 0` | `0:0` / `0:0` / `0:0` / `900:6000` | `true` | `macro_cat_highway_access` |
| `20` | `STRATUM_0_DISCRETE_POLE` | `gas_station` | `4 / 4` | `0D_POINT\|2D_POLY` | `1 + 0` | `0:0` / `0:0` / `0:0` / `600:6000` | `false` | `macro_cat_highway_access` |
| `21` | `STRATUM_0_DISCRETE_POLE` | `ev_charging` | `1 / 1` | `0D_POINT` | `1 + 0` | `600:800` / `0:0` / `0:0` / `600:4500` | `false` | `macro_cat_highway_access` |
| `22` | `STRATUM_1_PROXIMITY_R11` | `nms_n1_retail_daily` | `32 / 32` | `0D_POINT` | `1 + 1` *(pôle)* | `900:1200` / `600:2500` / `0:0` / `0:0` *(pôle)* | `false` | `macro_cat_grocery\|macro_cat_restaurant_all` |
| `23` | `STRATUM_1_PROXIMITY_R11` | `nms_n1_transit_hub_surface` | `3 / 1` | `0D_POINT` | `1 + 0` *(pôle)* | `900:1200` / `600:2500` / `0:0` / `0:0` *(pôle)* | `false` | `macro_cat_public_transit` |
| `24` | `STRATUM_2_QUARTER_R10` | `nms_n2_quarter_commercial` | `174 / 58` | `0D_POINT\|LOCAL_ONLY` | `1 + 1` *(pôle)* | `900:1200` / `900:3500` / `1200:5000` / `600:5000` *(pôle)* | `false` | `macro_cat_quarter_commercial\|macro_cat_restaurant_all` |
| `25` | `STRATUM_2_QUARTER_R10` | `nms_n2_health_care_local` | `38 / 30` | `0D_POINT\|2D_POLY` | `1 + 1` *(pôle)* | `900:1200` / `900:3500` / `1200:5000` / `600:5000` *(pôle)* | `false` | `macro_cat_healthcare` |
| `26` | `STRATUM_2_QUARTER_R10` | `nms_n2_leisure_green_culture` | `55 / 20` | `0D_POINT\|2D_POLY` | `1 + 1` *(pôle)* | `900:1200` / `900:3500` / `1200:5000` / `600:5000` *(pôle)* | `false` | `macro_cat_education\|macro_cat_park` |
| `27` | `STRATUM_3_CATCHMENT_R9` | `nms_n3_urban_core_hub` | `22 / 2` | `0D_POINT\|2D_POLY` | `1 + 1` *(pôle)* | `0:0` / `1200:5000` / `1800:10000` / `900:10000` *(pôle)* | `true` | `macro_cat_urban_core\|macro_cat_park` |

### Emboîtement des `5` Cycles Éducatifs $\subset$ `21` Groupes Discrets $\subset$ `27` Groupes K-NN $\to$ `macro_cat_education` (`54` Tuples)
La hiérarchie éducative illustre l'emboîtement multi-échelle sans recouvrement :
1. **Étage K-NN Discret (`STRATUM_0_DISCRETE_POLE`, `23` tuples répartis en `5` cycles disjoints)** :
   - `edu_creche_preschool` (`4` tuples : `bld_education__preschool`, `poi_family_service__child_care_and_day_care`, `poi_family_service__day_care_preschool`, `poi_preschool__preschool`, quota $2+1$) ;
   - `edu_kindergarten_primary` (`4` tuples : `bld_education__elementary_school`, `bld_education__kindergarten`, `lu_education__kindergarten`, `poi_elementary_school__elementary_school`, quota $2+1$) ;
   - `edu_secondary_school` (`4` tuples : `bld_education__high_school`, `bld_education__middle_school`, `poi_high_school__high_school`, `poi_middle_school__middle_school`, quota $2+1$) ;
   - `edu_higher_university` (`6` tuples : `bld_education__college`, `bld_education__college_university`, `bld_education__university`, `lu_education__college`, `lu_education__university`, `poi_college_university__college_university`, quota $1+1$) ;
   - `edu_general_school` (`5` tuples génériques Overture : `bld_education__place_of_learning`, `bld_education__school`, `lu_education__school`, `poi_place_of_learning__private_school`, `poi_place_of_learning__school`, quota $2+0$).
   Chaque cycle dispose de son propre quota K-NN en `INFRA 50` et de son propre KPI `tt1_edu_*` en `ISO 38`, empêchant une école maternelle proche de masquer une école secondaire ou un campus universitaire.
2. **Étage Pyramidal & Local (`31` tuples spécialisés additionnels)** :
   - `26` tuples d'écoles spécialisées (académies de musique, écoles d'art, auto-écoles, écoles de langues, soutien scolaire) rattachés à `nms_n2_leisure_green_culture` en `STRATUM_2_QUARTER_R10` + `5` tuples éducatifs non routés (`STRATUM_0_NON_ROUTED`, ex. `bld_education__campus_building`, `lu_education__college_university`).
3. **Agrégation Macro en Étape `52` (`macro_cat_education`, `54` tuples au total : $23 + 26 + 5 = 54$, dont `49` actifs dans `wide_isochrone_tuples_cfg.csv`)** :
   - Fédère les 5 cycles éducatifs discrets et les écoles spécialisées diffuses cousues sur leur pôle `nms_n2_leisure_green_culture` en un compteur consolidé dédupliqué par `entity_idx`.

---

## 4. Théorème 4 — Exception `MACRO_GROUP_CONSOLIDATED` en Étape `52` et Couture Diffuse (`02_reachable_counts.sql`)

**Énoncé** : Alors que tout tuple individuel (`feature_kind = 'INDIVIDUAL_TUPLE'`) appartient à une et une seule strate `routing_stratum` $\in$ `_VALID_ROUTING_STRATA`, les **`9` `macro_feature_group`** (`feature_kind = 'MACRO_GROUP'`, couvrant `543` tuples sur `813`, les `270` restants étant à `'NONE'`) transcendent la frontière entre `STRATUM_0_DISCRETE_POLE`, `STRATUM_1..3` et `STRATUM_0_NON_ROUTED`.

### Mécanisme SQL de la Couture Diffuse (`core/sql/build_wide_feature_table_res12/02_reachable_counts.sql`)
Pour qu'une boulangerie (`STRATUM_1_PROXIMITY_R11`), un restaurant (`STRATUM_2_QUARTER_R10`) ou un cabinet médical (`STRATUM_2_QUARTER_R10`) — non routés individuellement dans Valhalla — soient comptabilisés à leur juste distance d'accès dans `macro_cat_grocery`, `macro_cat_restaurant_all` ou `macro_cat_healthcare` :
1. La CTE `diffuse_r11` extrait la cellule `f_res11 = h3_to_parent_macro(f.h3_res12, 11)` et le `quota_group_slug` de chaque entité diffuse `STRATUM_1..3` présente dans `super_magnet_features.parquet`.
2. La CTE `r11_pole_map` réalise un **Hash Join borné sur `h3_res7`** (`h3_to_parent_macro(p.target_res11, 7) = h3_to_parent_macro(d.f_res11, 7)` ou fenêtre glissante $|\Delta\text{lat}| \le 0.25^\circ \land |\Delta\text{lon}| \le 0.35^\circ$) pour associer chaque cellule `f_res11` à l'`anchor_res12` (`target_res12`) du pôle NMS élu le plus proche du même `quota_group_slug`.
3. Dans `all_iso_entities`, chaque entité diffuse hérite de ce `target_res12` (`COALESCE(pm.target_res12, NULLIF(o_self.anchor_res12, 0), f.h3_res12)`) avec son propre `entity_id` et un poids unitaire `entity_weight = 1` (`is_nms_pole = FALSE`), tandis que dans `macro_links` les pôles NMS synthétiques sont exclus (`AND NOT de.is_nms_pole`) pour éviter tout double comptage entre le pôle abstrait et ses entités physiques constitutives.

### Répartition Exacte des `813` Tuples à travers les `9` `macro_feature_group` (+ `'NONE'`)

| `macro_feature_group` | Total Tuples CSV (`wt.enabled`) | Strates `routing_stratum` Fédérées | Groupes `quota_group_slug` Fédérés | Strate d'Audit Étape `52` |
| :--- | :---: | :--- | :--- | :---: |
| `macro_cat_restaurant_all` | `148` (`142`) | `STRATUM_1_PROXIMITY_R11`, `STRATUM_2_QUARTER_R10`, `STRATUM_0_NON_ROUTED` | `nms_n1_retail_daily`, `nms_n2_quarter_commercial`, `NONE` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_quarter_commercial` | `117` (`117`) | `STRATUM_2_QUARTER_R10` | `nms_n2_quarter_commercial` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_healthcare` | `75` (`68`) | `STRATUM_0_DISCRETE_POLE`, `STRATUM_2_QUARTER_R10`, `STRATUM_0_NON_ROUTED` | `hospital`, `pharmacy`, `nms_n2_health_care_local`, `NONE` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_park` | `59` (`58`) | `STRATUM_0_DISCRETE_POLE`, `STRATUM_2_QUARTER_R10`, `STRATUM_3_CATCHMENT_R9`, `STRATUM_0_NON_ROUTED` | `major_park`, `nms_n2_leisure_green_culture`, `nms_n3_urban_core_hub`, `NONE` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_education` | `54` (`49`) | `STRATUM_0_DISCRETE_POLE`, `STRATUM_2_QUARTER_R10`, `STRATUM_0_NON_ROUTED` | `edu_creche_preschool`, `edu_kindergarten_primary`, `edu_secondary_school`, `edu_higher_university`, `edu_general_school`, `nms_n2_leisure_green_culture`, `NONE` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_grocery` | `29` (`28`) | `STRATUM_0_DISCRETE_POLE`, `STRATUM_1_PROXIMITY_R11`, `STRATUM_0_NON_ROUTED` | `supermarket_anchor`, `nms_n1_retail_daily`, `NONE` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_urban_core` | `23` (`23`) | `STRATUM_0_DISCRETE_POLE`, `STRATUM_3_CATCHMENT_R9` | `town_hall`, `nms_n3_urban_core_hub` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_public_transit` | `29` (`29`) | `STRATUM_0_DISCRETE_POLE`, `STRATUM_1_PROXIMITY_R11` | `sncb_rail`, `stop_metro`, `stop_tram_any`, `stop_bus_any`, `park_and_ride`, `nms_n1_transit_hub_surface` | `MACRO_GROUP_CONSOLIDATED` |
| `macro_cat_highway_access` | `9` (`9`) | `STRATUM_0_DISCRETE_POLE` | `highway_motorway_onramp`, `highway_motorway_axis`, `highway_primary_road`, `highway_secondary_road`, `gas_station`, `ev_charging` | `MACRO_GROUP_CONSOLIDATED` |
| `'NONE'` *(Hors Macro-Groupe)* | `270` (`232`) | `STRATUM_0_NON_ROUTED` | `NONE` | `STRATUM_0_NON_ROUTED` |

---

## 5. Théorème 5 — Calcul Quantitatif de Parcimonie (`~2%` de Cellules Actives dans l'Hypercube)

**Énoncé** : L'application séquentielle des règles de stratification (`Variante B`), d'activation modale sélective et de seuil d'empreinte territoriale (`min_footprint_pct = 1.0%`) réduit l'espace combinatoire brut de l'Hypercube $(A_1 \times A_2 \times A_3 \times A_4) \otimes (M_1 \times \dots \times M_6)$ à **`~2%` de colonnes analytiques effectivement matérialisées**, avec **zéro colonne morte (`DEAD_ZERO_COL = 0` `[REG-WIDE-02]`)** :

1. **Étage 1 — Réduction des Colonnes d'Isochrones en `ISO 52` (`9 756` $\to$ `690` colonnes max configurées $\to$ `~180..320` colonnes effectives selon le TOI)** :
   - *Espace cartésien naïf* : $813\text{ tuples} \times 4\text{ modes} \times 3\text{ contours} = \mathbf{9\,756}$ colonnes d'isochrones (+ $813$ colonnes locales = $10\,569$ colonnes par table large, soit $21\,138$ colonnes sur la paire `bool`/`count`).
   - *Élagage par Stratification (`Théorème 2`)* : seuls **`75` tuples individuels** (`69` `STRATUM_0_DISCRETE_POLE` + `6` `NMS_POLE`) et les **`9` `macro_feature_group`** (`84` entités fonctionnelles sur $813$, soit **$10{,}3\%$**) sont autorisés à émettre des colonnes d'isochrones (`emit_individual_iso_cols = true`).
   - *Élagage Modal Cinématique (`NONE`)* : désactivation des modes non pertinents dans `wide_isochrone_tuples_cfg.csv` (ex. `walk = NONE`, `bike = NONE`, `tc = NONE` sur `highway_*` et `gas_station` ; `tc = NONE` sur `nms_n1_*` et les commerces de proximité ; `walk = NONE` sur `nms_n3_urban_core_hub`). Sur les $75 \times 4 \times 3 = 900$ colonnes d'isochrones individuelles possibles, seules **`690` colonnes** sont configurées hors `NONE` dans le CSV (**$7{,}07\%$** de l'espace naïf de $9\,756$ colonnes).
   - *Élagage Dynamique par Empreinte Spatiale (`footprint_pct >= eff_min_pct` et élimination des colonnes nulles `[REG-WIDE-02]`)* : en `ISO 52`, tout tuple dont la couverture `Res 9` sur le TOI est inférieure à `min_footprint_pct = 1.0%` (ou dont le vecteur NumPy est identiquement nul `int( np.any(cnt_vec > 0) ) == 0` dans `WideRes12MatrixMixin._assemble_wide_res12_arrow_tables`) est écarté avant l'assemblage PyArrow, ramenant le nombre de colonnes d'isochrones actives sur un run réel à **$\sim 180..250$ colonnes** (soit **$\sim 1{,}8\%$ à $2{,}6\%$** des $9\,756$ colonnes théoriques).
2. **Étage 2 — Réduction de la Matrice de Centralité DaaS en Étape `38` (`75` KPIs sur `~3 600` combinaisons théoriques $\approx 2{,}08\%$)** :
   - *Espace combinatoire théorique* sur les `27` groupes K-NN : $27\text{ groupes} \times 4\text{ modes} \times 3\text{ rangs K-NN} \times 11\text{ règles de calcul} = \mathbf{3\,564}$ colonnes potentielles.
   - *Sélection DaaS (`wide_daas_kpis_cfg.csv`)* : exactement **`75` colonnes** à haute valeur explicative et non colinéaires sont matérialisées dans `res12_tt_matrix.parquet`, soit un taux de densité exact de :
     $$\rho_{\text{DaaS}} = \frac{75}{3\,564} = \mathbf{2{,}10\%} \approx \mathbf{2\%}$$
