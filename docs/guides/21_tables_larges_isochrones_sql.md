# docs/guides/21_tables_larges_isochrones_sql.md
# VERSION ID: 01

# Guide 21 — Étape `52` (`build_wide_feature_table_res12`) : Présence Locale vs Isochrone Reconstruit en SQL depuis `res12_tt_edges` (`Zéro /isochrone` Valhalla), Plafond K-NN Individuel vs Cumul `macro_cat_*`, Couture Diffuse & `DEAD_ZERO_COL = 0`

Ce guide documente l'architecture de l'étape finale `52` (**`build_wide_feature_table_res12`**), gouvernée par `config/csv/wide_isochrone_tuples_cfg.csv`, `core/logic_build_wide_feature_table_res12.py`, les deux mixins `WideRes12TuplesMixin` et `WideRes12MatrixMixin` (`core/mixins/build_wide_feature_table_res12/`) et les trois micro-SQL `core/sql/build_wide_feature_table_res12/01..03_*.sql` (`[REG-WIDE-01]`, `[REG-WIDE-02]`, `[REG-VAL-08]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Révolution Architecturale : Pourquoi les Isochrones Sont Reconstruits en SQL depuis `res12_tt_edges.parquet` sans Appeler l'Endpoint `/isochrone` de Valhalla (`[REG-WIDE-01]`, `[GLOBAL-ARC-45]`)

### 1.1. Les 3 Limites Rédhibitoires de l'Endpoint Géométrique `/isochrone` de Valhalla à Grande Échelle
Appeler l'endpoint géométrique `/isochrone` de Valhalla pour calculer les contours d'accessibilité autour de chaque aimant routier `h3_res12` se heurte à trois verrous physiques insurmontables à l'échelle de Bruxelles (`266,702` aimants) et de la Belgique (`~2,450,000` aimants) :
1. **Explosion CPU/HTTP et polyfill WKB** : générer et polyfiller $266\,702 \times 4\text{ modes} = 1\,066\,808$ polygones d'isochrones (`~9,8 millions` en Belgique) demanderait des dizaines d'heures de calcul géométrique et saturerait la RAM par des listes `BIGINT[]` de cellules polyfillées (violant `[GLOBAL-ARC-45]`) ;
2. **Artefacts topologiques des enveloppes concaves (*Concave Hull*)** : l'algorithme de contour géométrique `/isochrone` interpole une enveloppe polygonale autour des sommets atteints du graphe routier, ce qui englobe à tort des parcelles situées derrière un canal, une voie ferrée ou un mur de clôture ;
3. **Cécité aux portes d'entrée réelles (`BOSA <= 5 m`, `TERMINAL_BLD_ONLY`) et à l'hygiène souveraine** : un polygone `/isochrone` qui effleure le ballast d'une voie ferrée ou la clôture arrière fermée du Domaine des Trois Fontaines compterait faussement la gare ou le parc comme « atteint », alors que l'entrée routable se trouve à $800\text{ m}$ de marche !

### 1.2. Reconstruction Exacte en SQL par Fenêtrage Z-Order sur `res12_tt_edges.parquet` (`03_window_reachability.sql`)
Puisque l'étape `37` (`backprop_tt_edges_res12`) a déjà matérialisé dans **`res12_tt_edges.parquet`** (`42,875,454` arêtes triées par `ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`) les temps de parcours `travel_time_sec` et les distances réseau `network_dist_m` exacts entre chaque aimant `origin_res12` et chaque porte d'entrée qualifiée `target_res12`, un isochrone de durée $C_{\text{min}}$ (en minutes) et de rayon réseau maximal $D_{\max}$ (en mètres) est défini **exactement** par l'ensemble des entités physiques `entity_idx` reliées à `origin_res12` par une arête satisfaisant le double critère cinématique et métrique `<duration_min>:<max_dist_m>` :

$$\mathcal{I}_{m, C_{\text{min}}, D_{\max}}(o_{12}, s) = \Big\{ \text{entity\_idx} \in \mathcal{T}(s) \;\Big|\; \min_{t_{12} \in \text{portes}(\text{entity\_idx})} tt_{12}(o_{12}, t_{12}, m) \le 60 \cdot C_{\text{min}} \;\land\; \min_{t_{12}} d_{\text{net}, 12}(o_{12}, t_{12}, m) \le D_{\max} \Big\}$$

Dans `WideRes12MatrixMixin._compute_mode_profile_matrices()` (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py:72-102`), le vecteur trié des `266,702` aimants est parcouru par fenêtres Z-Order de **`z_order_window_size = 50,000` aimants** (`6` fenêtres sur Bruxelles) en exécutant `core/sql/build_wide_feature_table_res12/03_window_reachability.sql` :

```sql
WITH entity_reach AS (
    SELECT
        o.rn, t.slug_idx, t.entity_idx, t.entity_weight,
        MIN(e.travel_time_sec)::INTEGER AS min_tt,
        MIN(e.network_dist_m)::INTEGER AS min_dist
    FROM (SELECT rn, h3_res12 FROM tmp_wide12_spine WHERE rn >= {start_idx} AND rn < {end_idx}) o
    JOIN {tt_edges_expr} e
      ON e.origin_res12 = o.h3_res12
    JOIN tmp_wide12_entity_res12_targets t
      ON e.target_res12 = t.target_res12
    WHERE e.origin_res12 BETWEEN {r12_lo} AND {r12_hi}
      AND e.mode = '{m_name}'
      AND e.travel_time_sec <= {max_sec}
      AND e.network_dist_m <= {max_dist_m}
    GROUP BY o.rn, t.slug_idx, t.entity_idx, t.entity_weight
)
SELECT
    rn, slug_idx,
    {cnt_proj}
FROM entity_reach
GROUP BY rn, slug_idx;
```

- **Monotonie mathématique garantie par construction** : comme les paires `<duration_min>:<max_dist_m>` d'un profil (ex. `5:500|10:1000|15:1500` à pied) sont croissantes sur les deux composantes ($60 C_1 \le 60 C_2 \le 60 C_3$ et $D_1 \le D_2 \le D_3$), les domaines d'entités atteintes sont emboîtés ($\mathcal{I}_{C_1} \subseteq \mathcal{I}_{C_2} \subseteq \mathcal{I}_{C_3}$), garantissant **`0` violation de monotonie** (`count_5m <= count_10m <= count_15m`) sur 100 % des aimants !

---

## 2. Distinction Stricte entre Présence Physique Locale (`has_<slug>` / `<slug>_local_count`) et Accessibilité Isochrone (`is_<slug>_<c>m_<mode>` / `<slug>_<c>m_<mode>_count`)

Le script `core/sql/build_wide_feature_table_res12/02_reachable_counts.sql` construit deux tables relationnelles disjointes afin de séparer l'inventaire physique local de chaque tronçon de rue (`h3_res12`) et son bassin d'accessibilité routière :

### 2.1. Matrice Locale (`tmp_wide12_local_entities`, `02_reachable_counts.sql:9-43`)
- Recense exclusivement les entités **physiquement snappées sur l'aimant `h3_res12`** (`super_magnet_features` où `h3_res12 > 0` `[REG-WIDE-02]`, plus l'auto-présence du segment routier `road_<class>__<subclass>` de `super_magnet_index`) ;
- Applique le même filtre d'hygiène souveraine que l'étape `31` (`NOT EXISTS (... WHERE h.entity_id = f.entity_id AND NOT h.is_hygiene_valid)`) pour qu'un POI rejeté (ex. fausse mairie ou faux hôpital) ne pollue ni les colonnes locales ni les groupes consolidés `macro_cat_*` ;
- Agrège en mémoire dans `local_mat` (`np.ndarray` `int32` de forme `(266702, 132)`) le compte `COUNT(DISTINCT entity_idx)` sur chaque tuple individuel (`feature_kind = 'INDIVIDUAL_TUPLE'`, `123` colonnes) et sur chacun des `9` groupes `macro_cat_*` (`feature_kind = 'MACRO_GROUP'`, `9` colonnes).

### 2.2. Matrice Isochrone et Couture Diffuse (`tmp_wide12_entity_res12_targets`, `02_reachable_counts.sql:45-117`)
Pour projeter les cibles atteignables sur les nœuds `target_res12` de `res12_tt_edges.parquet`, la requête assemble trois populations complémentaires dans `de_all` :
1. **Cibles discrètes routées des étapes `31..34` (`routed_u`, lignes 46-55)** : chaque équipement `STRATUM_0_DISCRETE_POLE` est placé sur son ancre routable `target_res12` avec **`entity_weight = 1`** et **`is_nms_pole = FALSE`** ;
2. **Pôles pyramidaux NMS élus (`elected_nms_poles_res11`, ligne 51)** : chacun des `316` pôles `NMS_POLE` est placé sur son ancre `target_res12` avec **`entity_weight = GREATEST(1, entity_count_in_ring3)`** et **`is_nms_pole = TRUE`** ;
3. **Couture Diffuse des `324` tuples `STRATUM_1..3` (`diffuse_r11` & `r11_pole_map`, lignes 57-72 et 87-92)** :
   - Sous le paradigme **Variante B**, les commerces, restaurants et services diffus des strates `STRATUM_1_PROXIMITY_R11`, `STRATUM_2_QUARTER_R10` et `STRATUM_3_CATCHMENT_R9` (`knn_quota = 0`) n'ont pas été routés individuellement dans Valhalla ;
   - La CTE **`r11_pole_map`** coud par Hash Join `h3_res7` (ou fenêtre $\Delta\text{lat} \le 0.25^\circ, \Delta\text{lon} \le 0.35^\circ$) chaque cellule `h3_res11` contenant un commerce diffus sur le `target_res12` du **pôle NMS élu le plus proche appartenant au même `quota_group_slug`** (`COALESCE(pm.target_res12, NULLIF(o_self.anchor_res12, 0), f.h3_res12)`), avec **`entity_weight = 1`** et **`is_nms_pole = FALSE`**.

---

## 3. Plafond K-NN sur les Colonnes d'Isochrones Individuelles vs Cumul Réel Non Plafonné dans les `9` `macro_cat_*` (`02_reachable_counts.sql:99-117`)

La distinction entre **`is_nms_pole = TRUE`** et **`is_nms_pole = FALSE`** dans les CTEs `indiv_links` et `macro_links` (`02_reachable_counts.sql:99-114`) gouverne avec une précision chirurgicale la sémantique des comptages d'isochrones :

```sql
indiv_links AS (
    SELECT st.slug_idx, de.target_res12, de.entity_idx, de.entity_weight
    FROM de_ranked de
    JOIN tmp_wide12_selected_tuples st
      ON st.feature_kind = 'INDIVIDUAL_TUPLE' AND st.tuple_slug = de.tuple_slug
),
macro_links AS (
    SELECT
        st_m.slug_idx, de.target_res12, de.entity_idx,
        1::INTEGER AS entity_weight
    FROM de_ranked de
    JOIN tmp_cfg_wide_iso_tuples w
      ON w.tuple_slug = de.tuple_slug
    JOIN tmp_wide12_selected_tuples st_m
      ON st_m.feature_kind = 'MACRO_GROUP' AND st_m.tuple_slug = TRIM(w.macro_feature_group)
    WHERE TRIM(w.macro_feature_group) <> 'NONE'
      AND NOT de.is_nms_pole
)
```

| Type de Colonne dans `wide_feature_count_res12.parquet` | Population Agrégée par `SUM(entity_weight)` dans `03_window_reachability.sql` | Plafond / Comportement Mathématique | Maximum Observé à Bruxelles (`Table 2` de l'Étape `52`) |
| :--- | :--- | :--- | :---: |
| **Isochrone Individuel d'un Tuple Discret (`STRATUM_0_DISCRETE_POLE`)** *(ex. `poi_pharmacy_and_drug_store__pharmacy_10m_walk_count`)* | Entités physiques `routed_u` (`entity_weight = 1, is_nms_pole = FALSE`). | Borné par les arêtes présentes dans `res12_tt_edges.parquet` (qui retient toutes les cibles dans `tuple_mode_max_s` ou `slug_rk <= knn_quota`). | Jusqu'à **`1,184`** en `pedestrian` (arrêts/équipements dans le rayon cinématique). |
| **Isochrone Individuel d'un Pôle Pyramidal (`NMS_POLE`)** *(ex. `nms_n2_quarter_commercial_15m_auto_count`)* | Pôles NMS élus atteints, pondérés par **`entity_weight = entity_count_in_ring3`** (`is_nms_pole = TRUE`). | Restitue la **masse totale d'entités physiques contenues dans les disques `Ring-3`** des pôles NMS atteints dans l'isochrone ! | Jusqu'à **`6,717` entités** (`auto`, `bicycle`, `transit`). |
| **Isochrone Consolidé des `9` Groupes `MACRO_GROUP` (`macro_cat_*`)** *(ex. `macro_cat_quarter_commercial_15m_auto_count`, `macro_cat_healthcare_15m_tc_count`)* | **Exclusion stricte des centroïdes virtuels `AND NOT de.is_nms_pole`** + **Somme non plafonnée (`entity_weight = 1`) de toutes les entités physiques distinctes `entity_idx`** (discrètes `STRATUM_0` + diffuses `STRATUM_1..3` cousues sur les pôles NMS atteints). | **Zéro double comptage** entre les entités et les pôles NMS, et **cumul réel non plafonné** de tous les commerces, restaurants, écoles, parcs ou établissements de santé du bassin ! | **`1,385` entités physiques** en `auto`, **`1,265`** en `bicycle` et `pedestrian`, **`805`** en `transit`. |

---

## 4. Élimination des Colonnes Mortes (`DEAD_ZERO_COL = 0` `[REG-WIDE-02]`) & Dimensionnement Exact des Tables Larges de Bruxelles

### 4.1. Les 4 Filtres SQL d'Élagage de `01_selected_tuples_and_spine.sql:41-88`
Pour empêcher la génération de colonnes remplies à 100 % de `FALSE` / `0` (`DEAD_ZERO_COL`), `tmp_wide12_selected_tuples` applique quatre filtres :
1. **Pour les colonnes locales (`emit_local_col`)** : `s.local_cnt > 0` (au moins une entité snappée sur un aimant `h3_res12 > 0` du TOI) ;
2. **Pour les colonnes d'isochrones individuelles (`emit_individual_iso_cols`)** : `rt.enabled = 'true' AND rt.knn_quota > 0 AND s.tuple_slug IN (SELECT tuple_slug FROM routed_slugs)` ;
3. **Extinction automatique des modes non routés en amont** : si `TRIM(rt.walk_s_m) = '0:0'`, alors `walk_contours_min_m` est forcé à `'OFF'` (idem pour `bike`, `tc`, `auto`), complété sur les `9` `macro_cat_*` par l'extinction des modes hors périmètre métier (`walk = OFF` sur `macro_cat_highway_access` et `macro_cat_urban_core` ; `tc = OFF` sur `macro_cat_highway_access`, `macro_cat_quarter_commercial` et `macro_cat_restaurant_all`) ;
4. **Seuil d'empreinte spatiale `footprint_pct >= eff_min_pct`** (`min_footprint_pct = 3.0%` des cellules `h3_res9` du TOI, abaissé via `min_footprint_pct_override = 0.0%` pour les équipements structurants rares tels que les hôpitaux, universités, gares SNCB et P+R).

### 4.2. Décompte Exact des Colonnes et Sondes QA sur Bruxelles (`52_build_wide_feature_table_res12/reports/01_report_wide_res12_monotonicity_and_coverage.txt`)

| Catégorie de Colonnes | `INDIVIDUAL_TUPLE` | `MACRO_GROUP` (`9` `macro_cat_*`) | Total Colonnes Dynamiques | `wide_feature_bool_res12.parquet` (`BOOLEAN`) | `wide_feature_count_res12.parquet` (`INTEGER`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Épine Dorsale (`Spine`)** | — | — | — | **`7` colonnes** (`h3_res12`, `h3_res9`, `municipality_fr`, `neighborhood_fr`, `street_fr`, `road_class`, `has_active_bosa_building`) | **`10` colonnes** (`7` bool spine + `bosa_official_housing_units`, `estimated_housing_units`, `poi_total_count`) |
| **Présence Physique Locale (`local`)** | `123` (`Avg_NonZero = 1.45%`, `Max = 35`) | `9` (`Avg_NonZero = 1.51%`, `Max = 15`) | **`132` colonnes locales** | `132` colonnes `has_<slug>` | `132` colonnes `<slug>_local_count` |
| **Isochrones `pedestrian` (`walk`)** | `81` (`Avg_NonZero = 26.03%`, `Max = 1,184`) | `21` (`Avg_NonZero = 54.63%`, `Max = 1,265`) | **`102` colonnes `walk`** | `102` colonnes `is_<slug>_<c>m_walk` | `102` colonnes `<slug>_<c>m_walk_count` |
| **Isochrones `bicycle` (`bike`)** | `56` (`Avg_NonZero = 51.41%`, `Max = 6,717`) | `24` (`Avg_NonZero = 86.81%`, `Max = 1,265`) | **`80` colonnes `bike`** | `80` colonnes `is_<slug>_<c>m_bike` | `80` colonnes `<slug>_<c>m_bike_count` |
| **Isochrones `transit` (`tc`)** | `37` (`Avg_NonZero = 63.74%`, `Max = 6,717`) | `12` (`Avg_NonZero = 91.69%`, `Max = 805`) | **`49` colonnes `tc`** | `49` colonnes `is_<slug>_<c>m_tc` | `49` colonnes `<slug>_<c>m_tc_count` |
| **Isochrones `auto` (`auto`)** | `77` (`Avg_NonZero = 75.86%`, `Max = 6,717`) | `27` (`Avg_NonZero = 96.95%`, `Max = 1,385`) | **`104` colonnes `auto`** | `104` colonnes `is_<slug>_<c>m_auto` | `104` colonnes `<slug>_<c>m_auto_count` |
| **TOTAL (`266,702` Lignes Z-Ordered)** | **`374` (`123 + 251`)** | **`93` (`9 + 84`)** | **`467` (`132 + 335`)** | **`474` colonnes (`7 + 467`)** | **`477` colonnes (`10 + 467`)** |

- **Sonde `PROBE_ISOCHRONE_MONOTONICITY` (`Table 3`)** : **`monotonicity_violations = 0`** sur `205` paires de contours $\times$ `266,702` aimants (`count_c1 <= count_c2 <= count_c3` — statut **`OK`**) ;
- **Sonde `PROBE_DEAD_OR_SATURATED_COLUMNS` (`Table 4`)** : **`DEAD_ZERO_COL = 0 (none)`** et **`SATURATED_RADIUS_COL(>99%) = 0 (none)`** (statut **`OK`**).
