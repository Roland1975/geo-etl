# docs/guides/ssot_csv/csv_pyramid_strata_nms_cfg.md

# Guide 10 — Anatomie Exhaustive de `config/csv/pyramid_strata_nms_cfg.csv` (`6` Strates Pyramidales, `23` Colonnes)

Ce guide documente l'intégralité du contrat paramétrique **`config/csv/pyramid_strata_nms_cfg.csv`**, qui gouverne en étape `25` (`build_pyramid_poles_nms`) la convolution radiale `Ring-3` ($37$ hexagones H3 sans `UNNEST`), les trois schémas de pondération gravitaire (`raw`, `aff`, `loco`), la suppression des non-maxima locaux (`nms_k = 3`), le double seuil adaptatif Urbain vs Rural belge (`URBAN_ABS` vs `RURAL_REL_RES8`) et l'élection des `6` familles de pôles pyramidaux `NMS_POLE` (`[REG-VAL-08]`, `[REG-SUPER-02]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Identité & Règles Métier de `pyramid_strata_nms_cfg.csv`

### 1.1. Fiche d'Identité SSOT
- **Chemin SSOT** : `config/csv/pyramid_strata_nms_cfg.csv`.
- **Dimensions physiques** : `29` lignes physiques = `1` ligne d'en-tête (`# config/csv/pyramid_strata_nms_cfg.csv`) + `21` lignes de dictionnaire documentaire `# [BUSINESS RULES & ENUMS DICTIONARY]` + `1` ligne d'en-tête CSV + **`6` lignes de données** $\times$ **`23` colonnes** (`col[0]` à `col[22]`).
- **Clé primaire (`col[0]`)** : `pole_stratum_slug` (`6` identifiants uniques en bijection `1:1` avec les `6` lignes `entity_role = 'NMS_POLE'` de `routing_tuples_cfg.csv` et `wide_isochrone_tuples_cfg.csv` : `nms_n1_retail_daily`, `nms_n1_transit_hub_surface`, `nms_n2_quarter_commercial`, `nms_n2_health_care_local`, `nms_n2_leisure_green_culture`, `nms_n3_urban_core_hub`).
- **Clé `.ini` associée** : `build_pyramid_poles_nms.pyramid_strata_nms_cfg_csv` dans `config/ini/iso_build_pyramid_poles_nms.ini` (accompagnée de `routing_tuples_cfg_csv` et `brands_affluence_cfg_csv`).
- **Étape DAG consommatrice directe** : étape `25` (`build_pyramid_poles_nms`), orchestrée par `BuildPyramidPolesNmsExecutor` (`executors/exec_build_pyramid_poles_nms.py`), `BuildPyramidPolesNmsProcessor` (`core/logic_build_pyramid_poles_nms.py`), `PyramidNmsAuditMixin` (`core/mixins/build_pyramid_poles_nms/mixin_pyramid_nms_audit.py`), les UDFs vectorisées C++/PyArrow `expand_h3_grid_rings_to_flat_arrow_table` & `compute_h3_center_child_grid_dist_arrow_table` (`core/udfs/udfs_polyfill_flat.py`) et les 2 micro-SQL `01_local_masses_and_ring3_scores.sql` & `02_nms_election_and_origin_attach.sql`.
- **Étapes DAG consommatrices aval des GeoParquet produits** :
  - `ISO 31` (`prep_targets_0d_point`) : injecte `elected_nms_poles_res11.parquet` dans `targets_0d_point_res11.parquet` (`nms_poles` CTE dans `01_targets_0d_and_hygiene.sql`) ;
  - `INFRA 50` (`infra_build_routing_pillars`) : route chaque bloc `h3_res8` vers ses pôles `NMS_POLE` les plus proches selon `knn_quota + knn_safety_margin` (`edges_res11_cache`) et route les ancres parentes `Res 9` vers `nms_n3_urban_core_hub` (`macro_edges_res9_cache`) ;
  - `INFRA 55` (`infra_build_transit_probes`) : utilise le pôle `nms_n3_urban_core_hub` de score maximal comme hub central dynamique des sondes multimodales `/route` (`transit_probes_res9_cache`) ;
  - `ISO 37` (`backprop_tt_edges_res12`) & `ISO 38` (`compute_tt_matrix_res12`) (`0` HTTP) : consomment les partitions `h3_res6_v3` `INFRA`, rétro-propagent les arêtes vers les pôles NMS et calculent les KPIs `tt1_nms_*`, `barrier_ratio_n1_retail_walk`, `barrier_ratio_n2_quarter_walk`, `modal_tc_vs_auto_n3_urban_core`, `modal_bike_vs_auto_n3_urban_core`, `gravity_food_walk`, `gravity_scale_ratio_n1_n2` et `gravity_scale_ratio_n2_n3` ;
  - `ISO 52` (`build_wide_feature_table_res12`, `0` HTTP) : projette les isochrones individuels des `6` pôles pondérés par `SUM(entity_weight)` et coud les `318` tuples diffus de `STRATUM_1..3` sur l'`anchor_res12` de leur pôle NMS élu.
- **Contrats YAML cibles (`config/contracts/contract_build_pyramid_poles_nms.yaml`)** :
  1. `magnet_pyramid_scores_res12.parquet` (`19` colonnes au grain `h3_res12`, trié par `ORDER BY h3_res12 ASC`) : `h3_res12`, `h3_res11`, `h3_res10`, `h3_res9`, `score_n1_retail_raw`, `score_n1_retail_aff`, `score_n1_retail_loco`, `score_n1_transit_raw`, `score_n1_transit_loco`, `score_n2_commercial_raw`, `score_n2_commercial_aff`, `score_n2_commercial_loco`, `score_n2_healthcare_raw`, `score_n2_healthcare_loco`, `score_n2_leisure_raw`, `score_n2_leisure_loco`, `score_n3_core_raw`, `score_n3_core_aff`, `score_n3_core_loco` ;
  2. `elected_nms_poles_res11.parquet` (`25` colonnes au grain des pôles élus, trié par `ORDER BY target_res11 ASC, pole_stratum_slug ASC, pole_id ASC`).

### 1.2. Architecture Multi-Échelle des 6 Strates Pyramidales (`Res 11 / 10 / 9`)
Le fichier organise la coalescence spatiale des aménités urbaines en **3 niveaux hiérarchiques emboîtés** :
1. **Niveau 1 (`LEVEL_1_RES11_RING3`, `STRATUM_1_PROXIMITY_R11`, `h3_res = 11`)** : disque `ring_k = 3` de $37$ cellules `Res 11` (rayon $\sim 100\text{ m}$, surface $\approx 8\text{ ha}$), capturant les grappes de commerces alimentaires quotidiens (`nms_n1_retail_daily`) et les carrefours d'arrêts de bus/tram (`nms_n1_transit_hub_surface`).
2. **Niveau 2 (`LEVEL_2_RES10_RING3`, `STRATUM_2_QUARTER_R10`, `h3_res = 10`)** : disque `ring_k = 3` de $37$ cellules `Res 10` (rayon $\sim 250\text{ m}$, surface $\approx 55{,}7\text{ ha}$), capturant les artères commerciales de quartier (`nms_n2_quarter_commercial`), les pôles de santé ambulatoire (`nms_n2_health_care_local`) et les pôles culturels/sportifs/espaces verts (`nms_n2_leisure_green_culture`).
3. **Niveau 3 (`LEVEL_3_RES9_RING3`, `STRATUM_3_CATCHMENT_R9`, `h3_res = 9`)** : disque `ring_k = 3` de $37$ cellules `Res 9` (rayon $\sim 600\text{ m}$, surface $\approx 3{,}9\text{ km}^2$), capturant les cœurs d'agglomération et centres-villes multifonctionnels (`nms_n3_urban_core_hub`).

### 1.3. Noyau de Convolution Radiale `ring_k = 3` ($37$ Hexagones) & Schémas de Pondération (`raw`, `aff`, `loco`)
1. **Déduplication locale et pondération par entité (`core/sql/build_pyramid_poles_nms/01_local_masses_and_ring3_scores.sql:18-92`)** :
   - Toute entité non-adresse (`f.entity_role != 'ADDRESS'` et `f.h3_res12 != 0`) appartenant à un tuple actif non-`STRATUM_0_NON_ROUTED` est dédupliquée par `(entity_id, tuple_slug)` (en prenant `MIN(f.h3_res12)` pour qu'un polygone ou bâtiment snappé sur plusieurs façades ne compte que pour une seule entité physique) ;
   - Par jointure RegExp UTF-8 à frontières de mots (`regexp_matches`) sur `brands_affluence_cfg.csv`, chaque entité reçoit ses trois poids élémentaires (`core/logic_build_pyramid_poles_nms.py:86` passe `score_neutral = 2.5` correspondant au milieu de l'échelle `[1.0, 5.0]` de `affluence_score` dans `brands_affluence_cfg.csv`) :
     $$w_{\text{raw}}(e) = 1.0, \qquad w_{\text{aff}}(e) = \text{ROUND}\!\left(\frac{\text{COALESCE}(\text{matched\_score},\; 2.5)}{2.5},\; 4\right) \in [0.40, 2.00], \qquad w_{\text{loco}}(e) = \text{ROUND}\big(\text{COALESCE}(\text{matched\_gw},\; 1.0),\; 4\big) \in [0.80, 2.50]$$
2. **Expansion C++/PyArrow `1NF` sans `UNNEST` (`core/logic_build_pyramid_poles_nms.py:106-113`)** :
   - Les cellules H3 actives contenant au moins une entité (`tmp_pyramid_cell_masses`) sont passées à `expand_h3_grid_rings_to_flat_arrow_table(active_cells, k=3, include_center=True)`, qui génère directement en mémoire PyArrow la table plate `tmp_h3_rings_flat(center_cell UBIGINT, neighbor_cell UBIGINT, ring_dist TINYINT)` pour $d \in \{0, 1, 2, 3\}$ ($1 + 6 + 12 + 18 = 37$ hexagones).
3. **Convolution par décroissance radiale (`02_nms_election_and_origin_attach.sql:10-28`)** :
   - Pour chaque strate $s$ et chaque cellule $c$, le vecteur `ring_weights_pipe = 1.00|0.70|0.40|0.20` est découpé en SQL via `CAST(SPLIT_PART(TRIM(cfg.ring_weights_pipe), '|', r.ring_dist + 1) AS DOUBLE)` ($w_0 = 1.00$, $w_1 = 0.70$, $w_2 = 0.40$, $w_3 = 0.20$) :
     $$\text{r3\_score}_{M}(s, c) = \text{ROUND}\!\left(\sum_{n \in \text{Disk}_3(c)} w_{d(c, n)} \cdot \text{local}_{M}(s, n),\; 4\right), \qquad M \in \{\text{raw},\; \text{aff},\; \text{loco}\}$$

### 1.4. Filtre de Suppression des Non-Maxima Locaux `nms_k = 3` (`is_max_loco`)
Dans `02_nms_election_and_origin_attach.sql:56-75`, l'opérateur NMS (`Non-Maximum Suppression`) de rayon `nms_k = 3` compare chaque cellule candidate $s$ à ses $36$ voisins $n$ ($d(s, n) \in \{1, 2, 3\}$). Afin d'éviter qu'un plateau de deux cellules ex-æquo ne s'annule mutuellement ou n'élise deux pôles collés, la domination `has_ strictly_greater_neighbor` utilise un **ordre total strict à 3 niveaux** (`r3_score_loco` $\to$ masse centrale `local_loco` $\to$ ordre lexicographique d'indice H3 `n.cell_h3 < s.cell_h3`) :

$$\text{is\_max\_loco}(s) \iff \big(s.\text{r3\_score\_loco} > 0\big) \;\land\; \neg\,\exists\, n \in \text{Disk}_3(s)\setminus\{s\} \text{ tel que } \begin{cases} n.\text{r3\_score\_loco} > s.\text{r3\_score\_loco} \\ \lor\; \big(n.\text{r3\_score\_loco} = s.\text{r3\_score\_loco} \land n.\text{local\_loco} > s.\text{local\_loco}\big) \\ \lor\; \big(n.\text{r3\_score\_loco} = s.\text{r3\_score\_loco} \land n.\text{local\_loco} = s.\text{local\_loco} \land n.\text{cell\_h3} < s.\text{cell\_h3}\big) \end{cases}$$

### 1.5. Synergie `input_quota_groups_pipe` & Double Seuil Adaptatif Urbain vs Rural BE (`URBAN_ABS` vs `RURAL_REL_RES8` `[REG-VAL-08]`)
1. **Synergie entre tissu diffus et locomotives discrètes (`01_local_masses_and_ring3_scores.sql:101-102`)** :
   - La condition `TRIM(ps.input_quota_groups_pipe) = '*' OR list_contains(string_split(TRIM(ps.input_quota_groups_pipe), '|'), w.quota_group_slug)` injecte dans chaque strate pyramidale à la fois ses entités diffuses (`nms_n1_*`, `nms_n2_*`) et les locomotives discrètes correspondantes (`supermarket_anchor`, `pharmacy`, `stop_bus_any`, `stop_tram_any`, `major_park`). Ainsi, un supermarché ou une pharmacie ancre gravitairement le pôle commercial ou médical de son quartier.
2. **Moyenne parente `mean_loco_res8` normalisée par l'habitat (`02_nms_election_and_origin_attach.sql:40-54, 78`)** :
   - Au sein de chaque bloc parent `b8 = h3_to_parent_macro(cell_h3, 8)`, la moyenne du score `loco` est divisée par le **maximum** entre le nombre de cellules candidates commerciales et le nombre total de cellules habitées `origins_res11` du bloc ramenées à la résolution de la strate (`n_orig_r11`, `n_orig_r10` ou `n_orig_r9`) :
     $$\text{mean\_loco\_res8}(b_8) = \frac{\sum_{c \in b_8} \text{r3\_score\_loco}(c)}{\max\!\big(\text{COUNT}(c \in b_8),\; N_{\text{orig}}(b_8,\; \text{h3\_res})\big)}$$
   - **Pourquoi ce dénominateur est critique en zone rurale** : dans un village wallon ou flamand où un seul hexagone `Res 11` concentre la boulangerie et la pharmacie au milieu de $40$ hexagones purement résidentiels, une moyenne naïve `AVG(r3_score_loco)` sur la seule cellule active vaudrait $\text{r3\_score\_loco}(c)$ lui-même, donnant un ratio relatif égal à $1.0 < 2.0$ ! En divisant par $N_{\text{orig}}(b_8, \text{h3\_res}) = 40$, le pic commercial villageois ressort avec un ratio de dominance $\gg 2.0$.
3. **Loi d'élection à double seuil adaptatif (`02_nms_election_and_origin_attach.sql:84-99`)** :
   - Un bloc `h3_res8` est qualifié de rural si et seulement si :
     $$\text{is\_rural\_block}(b_8) \iff \big(\text{n\_orig\_r11}(b_8) \le \texttt{rural\_max\_origins\_res8}\big) \;\land\; \Big(\max_{c \in b_8} \text{r3\_score\_loco}(c) < \tau_{\text{med\_urban}}\Big)$$
   - Une cellule $c$ est élue pôle pyramidal (`is_elected = TRUE`) si et seulement si :
     $$\text{is\_elected}(c) \iff \text{is\_max\_loco}(c) \;\land\; \big(\text{r3\_score\_loco}(c) \ge \tau_{\text{abs\_floor}}\big) \;\land\; \left[\underbrace{\text{r3\_score\_loco}(c) \ge \tau_{\text{med\_urban}}}_{\texttt{selection\_regime = 'URBAN\_ABS'}} \;\lor\; \underbrace{\left(\text{is\_rural\_block}(b_8) \;\land\; \frac{\text{r3\_score\_loco}(c)}{\max(0.5,\; \text{mean\_loco\_res8}(b_8))} \ge \texttt{rel\_res8\_ratio}\right)}_{\texttt{selection\_regime = 'RURAL\_REL\_RES8'}}\right]$$

### 1.6. Attachement Déterministe à une Ancre `Origin Res 11` & Garde-Fous *Fail-Fast*
- **Attachement routier (`02_nms_election_and_origin_attach.sql:101-115` & `core/logic_build_pyramid_poles_nms.py:130-154`)** : chaque pôle élu `e.cell_h3` (à résolution `11`, `10` ou `9`) est rattaché à une ancre routière habitable `o.origin_res11` (`origins_res11.parquet`) par jointure bornée sur `h3_res7` (`h3_to_parent_macro(o.origin_res11, 7) = h3_to_parent_macro(e.cell_h3, 7)`), ordonnée par 5 critères déterministes :
  1. `CASE WHEN h3_to_parent_macro(o.origin_res11, e.h3_res) = e.cell_h3 THEN 0 ELSE 1 END ASC` (priorité absolue à une ancre routière située **à l'intérieur même** de l'hexagone élu `e.cell_h3`) ;
  2. Distance euclidienne planaire `EPSG:3035` croissante au centroïde du pôle ;
  3. `CASE WHEN o.is_true_intersection THEN 0 ELSE 1 END ASC` (priorité aux carrefours routiers réels) ;
  4. `o.class_prio ASC` (priorité à la voirie principale) ;
  5. `o.origin_res11 ASC` (bris d'égalité déterministe), puis calcul de `grid_dist_to_center` via l'UDF C++ `compute_h3_center_child_grid_dist_arrow_table`.
- **Garde-fous *Fail-Fast*** :
  1. `RelationIntrospectionMixin._validate_routing_stratum_csv()` (`mixin_relation_introspection.py:104-119`) vérifie au chargement que `routing_stratum` $\in$ `STRATUM_1..3`, `h3_res` $\in \{9, 10, 11\}$, `ring_k == 3`, `nms_k == 3`, `0 < tau_abs_floor <= tau_med_urban` et `knn_quota >= 1`.
  2. `PyramidNmsAuditMixin._compute_table2_and_table3_rows()` (`mixin_pyramid_nms_audit.py:85-93`) vérifie après élection que `orphan_cnt = COUNT(*) WHERE target_res11 IS NULL OR target_res11 = 0 OR anchor_res12 IS NULL OR anchor_res12 = 0` vaut strictement **`0`**, sinon lève une `ValueError` taguée `[REG-VAL-08] [GLOBAL-ARC-27]`.

---

## 2. Dictionnaire Exhaustif des 23 Colonnes & Énumérations de `pyramid_strata_nms_cfg.csv`

Le fichier comportant exactement **`6` lignes de données**, la table ci-dessous récapitule **100 % des valeurs et occurrences des `23` colonnes (`col[0]` à `col[22]`)** sans aucune omission :

| `col` | Nom de Colonne | Type SQL Cible (`elected_nms_poles_res11`) | Nb Valeurs Distinctes | Intégralité des Valeurs & Occurrences Exactes (sur les `6` lignes) | Rôle Mathématique & Consommation SQL |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `pole_stratum_slug` | `VARCHAR` | `6` | `nms_n1_retail_daily` (`1`), `nms_n1_transit_hub_surface` (`1`), `nms_n2_quarter_commercial` (`1`), `nms_n2_health_care_local` (`1`), `nms_n2_leisure_green_culture` (`1`), `nms_n3_urban_core_hub` (`1`). | Clé primaire de la strate et préfixe de `pole_id = <pole_stratum_slug>__<hex15>`. |
| `col[1]` | `routing_stratum` | `VARCHAR` | `3` | `STRATUM_2_QUARTER_R10` (`3`), `STRATUM_1_PROXIMITY_R11` (`2`), `STRATUM_3_CATCHMENT_R9` (`1`). | Strate de routage correspondante dans `_VALID_ROUTING_STRATA` (`[REG-VAL-08]`). |
| `col[2]` | `level_id` | `VARCHAR` | `3` | `LEVEL_2_RES10_RING3` (`3`), `LEVEL_1_RES11_RING3` (`2`), `LEVEL_3_RES9_RING3` (`1`). | Identifiant de niveau sur l'Axe $A_1$ de l'Hypercube. |
| `col[3]` | `h3_res` | `TINYINT` | `3` | `10` (`3`), `11` (`2`), `9` (`1`). | Résolution H3 native sur laquelle sont agrégées les masses et exécutés `Ring-3` et `NMS k=3`. |
| `col[4]` | `ring_k` | `TINYINT` *(param)* | `1` | `3` (`6`). | Rayon en anneaux H3 du noyau de convolution ($1 + 6 + 12 + 18 = 37$ hexagones). |
| `col[5]` | `nms_k` | `TINYINT` *(param)* | `1` | `3` (`6`). | Rayon en anneaux H3 du disque de suppression des non-maxima locaux ($36$ voisins comparés). |
| `col[6]` | `ring_weights_pipe` | `VARCHAR` *(param)* | `1` | `1.00\|0.70\|0.40\|0.20` (`6`). | Poids de décroissance radiale $w_0=1.00$ ($d=0$), $w_1=0.70$ ($d=1$), $w_2=0.40$ ($d=2$), $w_3=0.20$ ($d=3$). |
| `col[7]` | `tau_low` | `DOUBLE` *(audit)* | `5` | `2.0` (`1` : `n1_retail`), `1.5` (`1` : `n1_transit`), `5.0` (`1` : `n2_comm`), `3.0` (`1` : `n2_health`), `2.5` (`1` : `n2_leisure`), `20.0` (`1` : `n3_core`). | Seuil bas indicatif documenté dans le rapport d'audit `pyramid_poles_nms_summary.txt`. |
| `col[8]` | `tau_med_urban` | `DOUBLE` (`tau_med_urban`) | `5` | `10.0` (`2` : `n1_retail`, `n2_leisure`), `7.5` (`1` : `n1_transit`), `18.0` (`1` : `n2_comm`), `9.0` (`1` : `n2_health`), `60.0` (`1` : `n3_core`). | Seuil absolu d'élection en régime urbain (`selection_regime = 'URBAN_ABS'`). |
| `col[9]` | `tau_high` | `DOUBLE` *(audit)* | `4` | `18.0` (`3` : `n1_retail`, `n2_health`, `n2_leisure`), `12.0` (`1` : `n1_transit`), `35.0` (`1` : `n2_comm`), `150.0` (`1` : `n3_core`). | Seuil de haute polarité métropolitaine. |
| `col[10]` | `tau_abs_floor` | `DOUBLE` (`tau_abs_floor`) | `5` | `3.0` (`2` : `n1_retail`, `n2_health`), `2.5` (`1` : `n1_transit`), `5.0` (`1` : `n2_comm`), `3.5` (`1` : `n2_leisure`), `25.0` (`1` : `n3_core`). | Plancher absolu incompressible (`r3_score_loco >= tau_abs_floor`) requis même en régime rural `RURAL_REL_RES8`. |
| `col[11]` | `rel_res8_ratio` | `DOUBLE` *(param)* | `1` | `2.0` (`6`). | Ratio minimal de dominance relative par rapport à la moyenne du bloc parent `h3_res8` ($\ge 2.0\times$). |
| `col[12]` | `rural_max_origins_res8` | `INTEGER` *(param)* | `1` | `60` (`6`). | Plafond d'ancres routières `origins_res11` dans un bloc `h3_res8` qualifiant le bloc de rural (`n_orig_r11 <= 60`). |
| `col[13]` | `input_quota_groups_pipe` | `VARCHAR` *(param)* | `6` | `nms_n1_retail_daily\|supermarket_anchor\|pharmacy` (`1`), `nms_n1_transit_hub_surface\|stop_bus_any\|stop_tram_any` (`1`), `nms_n2_quarter_commercial\|supermarket_anchor` (`1`), `nms_n2_health_care_local\|pharmacy` (`1`), `nms_n2_leisure_green_culture\|major_park` (`1`), `*` (`1`). | Liste séparée par `\|` des `quota_group_slug` de `routing_tuples_cfg.csv` dont les entités alimentent la masse de la strate (`*` = tous les groupes). |
| `col[14]` | `walk_s_m` | `SMALLINT` / `INTEGER` (`walk_max_s`, `walk_max_m`) | `2` | `900:1200` (`5` : toutes les strates `N1` et `N2`), `0:0` (`1` : `nms_n3_urban_core_hub`). | Budget piéton propagé dans `elected_nms_poles_res11` et synchronisé avec `routing_tuples_cfg.csv`. |
| `col[15]` | `bike_s_m` | `SMALLINT` / `INTEGER` (`bike_max_s`, `bike_max_m`) | `3` | `900:3500` (`3` : les 3 strates `N2`), `600:2500` (`2` : les 2 strates `N1`), `1200:5000` (`1` : `nms_n3_urban_core_hub`). | Budget cyclable propagé dans `elected_nms_poles_res11`. |
| `col[16]` | `tc_s_m` | `SMALLINT` / `INTEGER` (`tc_max_s`, `tc_max_m`) | `3` | `1200:5000` (`3` : les 3 strates `N2`), `0:0` (`2` : les 2 strates `N1`), `1800:10000` (`1` : `nms_n3_urban_core_hub`). | Budget transport en commun propagé dans `elected_nms_poles_res11`. |
| `col[17]` | `auto_s_m` | `SMALLINT` / `INTEGER` (`auto_max_s`, `auto_max_m`) | `3` | `600:5000` (`3` : les 3 strates `N2`), `0:0` (`2` : les 2 strates `N1`), `900:10000` (`1` : `nms_n3_urban_core_hub`). | Budget automobile propagé dans `elected_nms_poles_res11`. |
| `col[18]` | `knn_quota` | `TINYINT` (`knn_quota`) | `1` | `1` (`6`). | Quota K-NN post-Valhalla (`1` pôle élu retenu par strate). |
| `col[19]` | `knn_safety_margin` | `TINYINT` (`knn_safety_margin`) | `2` | `1` (`5` : `nms_n1_retail_daily`, les 3 `nms_n2_*`, `nms_n3_urban_core_hub`), `0` (`1` : `nms_n1_transit_hub_surface`). | Marge de sécurité K-NN pré-Valhalla ($1+1=2$ candidats sauf $1+0=1$ pour `nms_n1_transit_hub_surface`). |
| `col[20]` | `enabled` | `BOOLEAN` | `1` | `true` (`6`). | Active l'élection de la strate en étape `25`. |
| `col[21]` | `contract_ref` | `VARCHAR` | `1` | `elected_nms_poles_res11` (`6`). | Contrat YAML cible dans `config/contracts/contract_build_pyramid_poles_nms.yaml`. |
| `col[22]` | `code_entrypoint` | `VARCHAR` | `1` | `core/logic_build_pyramid_poles_nms.py` (`6`). | Module Python souverain de l'étape `25`. |

---

## 3. Projection de `pyramid_strata_nms_cfg.csv` dans l'Hypercube `4 Axes × 6 Modalités`

| Dimension de l'Hypercube | Colonnes de `pyramid_strata_nms_cfg.csv` | Rôle de Contrôle & Paramétrage Multi-Échelle | Cellules Forcées à Vide (`0:0` / `0` / Exclusions) |
| :--- | :--- | :--- | :--- |
| **Axe $A_1$ (`level_id`)** | `level_id`, `h3_res` (`11`, `10`, `9`), `ring_k` (`3`) | Instancie formellement les 3 niveaux supérieurs de l'Axe $A_1$ : `LEVEL_1_RES11_RING3` ($\sim 8\text{ ha}$), `LEVEL_2_RES10_RING3` ($\sim 55{,}7\text{ ha}$) et `LEVEL_3_RES9_RING3` ($\sim 3{,}9\text{ km}^2$). | Le Niveau 0 (`Res 12` local) est exclu de l'élection NMS (`h3_res in (9, 10, 11)` vérifié par `_validate_routing_stratum_csv`). |
| **Axe $A_2$ (`routing_stratum`)** | `routing_stratum` (`STRATUM_1..3`) | Mappe les 6 strates sur `STRATUM_1_PROXIMITY_R11` (`2`), `STRATUM_2_QUARTER_R10` (`3`) et `STRATUM_3_CATCHMENT_R9` (`1`). | `STRATUM_0_NON_ROUTED` (`420` tuples) est filtré dès l'entrée de `01_local_masses_and_ring3_scores.sql:33`. |
| **Axe $A_3$ (`pole_stratum_slug`)** | `pole_stratum_slug`, `input_quota_groups_pipe` | Agrège les tuples diffus et leurs locomotives discrètes en `6` centroïdes fonctionnels `NMS_POLE`. | Toute entité `entity_role = 'ADDRESS'` (`BOSA`) ou non snappée (`h3_res12 = 0`) est exclue des masses pyramidales. |
| **Axe $A_4$ (`calc_rule_enum`)** | Scores `r3_score_loco` & `elected_nms_poles_res11` | Alimente directement les ratios inter-échelles `PYRAMID_GRAVITY_SCALE_RATIO` (`gravity_scale_ratio_n1_n2`, `gravity_scale_ratio_n2_n3`), les ratios de coupure `POLE_BARRIER_RATIO` (`barrier_ratio_n1_retail_walk`, `barrier_ratio_n2_quarter_walk`), `gravity_food_walk` et les `15` temps de parcours `tt1_nms_*` en étape `38`. | Dans `magnet_pyramid_scores_res12.parquet` (`19` cols), le score `aff` n'est exporté que pour les 3 strates commerciales/urbaines (`n1_retail`, `n2_commercial`, `n3_core`) et omis (`0` col) sur `n1_transit`, `n2_healthcare`, `n2_leisure` où la gamme de prix socio-économique n'a pas de sens métier. |
| **Modalité $M_1$ (`routing_mode`)** | `walk_s_m`, `bike_s_m`, `tc_s_m`, `auto_s_m` | Fixe les budgets cinématiques par niveau d'échelle spatiale. | **Extinction modale par échelle** : `tc_s_m = 0:0` et `auto_s_m = 0:0` sur les 2 strates de proximité `LEVEL_1_RES11_RING3` (on ne prend ni le train ni l'autoroute pour rejoindre l'épicerie de son îlot) ; `walk_s_m = 0:0` sur `LEVEL_3_RES9_RING3` (`nms_n3_urban_core_hub`). |
| **Modalité $M_2$ (`Rang K-NN`)** | `knn_quota` (`1`), `knn_safety_margin` (`0` ou `1`) | Fixe la fenêtre K-NN à $1+1=2$ pôles candidats (ou $1+0=1$ pour `nms_n1_transit_hub_surface`) et retient le pôle n°1 post-Valhalla (`tt1_nms_*`). | Aucun KPI `tt2_nms_*` ni `disp_ratio_nms_*` n'est émis sur les pôles NMS (`knn_quota = 1` partout). |
| **Modalité $M_3$ (`Horizon Spatial`)** | `ring_k = 3`, `nms_k = 3` | Sépare le rayon d'intégration de masse (`ring_k = 3`) du rayon d'exclusion spatiale entre deux pôles élus (`nms_k = 3`). | Deux cellules situées à distance de grille H3 $d \le 3$ au sein d'une même strate ne peuvent **jamais** être élues simultanément (`is_max_loco = FALSE` sur la cellule dominée). |
| **Modalité $M_4$ (`Pondération`)** | `ring_weights_pipe` (`1.00\|0.70\|0.40\|0.20`) | Pondère simultanément les masses `raw`, `aff` et `loco` par décroissance radiale, puis exporte `entity_count_in_ring3` comme `entity_weight` des pôles élus. | Au-delà de $d > 3$ (`ring_k = 3`), le poids radial est strictement nul ($w_d = 0$). |
| **Modalité $M_5$ (`Urbain/Rural`)** | `tau_med_urban`, `tau_abs_floor`, `rel_res8_ratio` (`2.0`), `rural_max_origins_res8` (`60`) | Implémente la bascule automatique entre `URBAN_ABS` et `RURAL_REL_RES8`. | Toute cellule ayant `r3_score_loco < tau_abs_floor` (ex. commerce ou arrêt isolé) est systématiquement rejetée (`is_elected = FALSE`), quel que soit son ratio relatif rural. |
| **Modalité $M_6$ (`Typage Physique`)** | `contract_ref` (`elected_nms_poles_res11`) | Matérialise `magnet_pyramid_scores_res12.parquet` (`DOUBLE`) et `elected_nms_poles_res11.parquet` (`25` cols typées). | Si l'entrée est vide (`0` aimant), `_create_all_empty_outputs()` génère deux tables vides strictement conformes au contrat YAML (`[GLOBAL-ARC-14]`). |

---

## 4. Décodage de 2 Lignes Représentatives (Cas Nominaux)

### 4.1. Cas Nominal 1 — Polarité Commerciale de Proximité Quotidienne `Res 11` (`nms_n1_retail_daily`, ligne 25)

```csv
nms_n1_retail_daily,STRATUM_1_PROXIMITY_R11,LEVEL_1_RES11_RING3,11,3,3,1.00|0.70|0.40|0.20,2.0,10.0,18.0,3.0,2.0,60,nms_n1_retail_daily|supermarket_anchor|pharmacy,900:1200,600:2500,0:0,0:0,1,1,true,elected_nms_poles_res11,core/logic_build_pyramid_poles_nms.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..2]` | `pole_stratum_slug` .. `level_id` | `nms_n1_retail_daily, STRATUM_1_PROXIMITY_R11, LEVEL_1_RES11_RING3` | Grappe commerciale alimentaire/quotidienne de proximité immédiate (Niveau 1). |
| `col[3..6]` | `h3_res`, `ring_k`, `nms_k`, `ring_weights_pipe` | `11, 3, 3, 1.00\|0.70\|0.40\|0.20` | Convolution sur $37$ hexagones `Res 11` ($\sim 8\text{ ha}$) avec poids radiaux $1.00, 0.70, 0.40, 0.20$ et exclusion NMS à rayon $k=3$. |
| `col[7..10]` | `tau_low`, `tau_med_urban`, `tau_high`, `tau_abs_floor` | `2.0, 10.0, 18.0, 3.0` | Élection urbaine dès `r3_score_loco >= 10.0` (`URBAN_ABS`) ; plancher rural incompressible à `3.0` (soit au moins $3$ commerces ou $1$ supermarché locomotive + $2$ commerces proches). |
| `col[11..12]` | `rel_res8_ratio`, `rural_max_origins_res8` | `2.0, 60` | En bloc rural (`<= 60` ancres `origins_res11` et `max_loco_res8 < 10.0`), élit le maximum local si son score domine d'au moins $2.0\times$ la moyenne du bloc `h3_res8`. |
| `col[13]` | `input_quota_groups_pipe` | `nms_n1_retail_daily\|supermarket_anchor\|pharmacy` | Agrège les `31` tuples diffus de `nms_n1_retail_daily` (boulangeries, boucheries, épiceries, cafés, supérettes) **plus** les `2` tuples `supermarket_anchor` et les `3` tuples `pharmacy`. |
| `col[14..17]` | `walk_s_m` .. `auto_s_m` | `900:1200, 600:2500, 0:0, 0:0` | Routé uniquement en modes doux (`pedestrian` $15\text{ min} / 1\,200\text{ m}$ et `bicycle` $10\text{ min} / 2\,500\text{ m}$ ; `tc` et `auto` éteints à `0:0`). |
| `col[18..19]` | `knn_quota`, `knn_safety_margin` | `1, 1` | Interroge $1+1=2$ pôles `nms_n1_retail_daily` candidats par bloc `h3_res8` dans Valhalla et retient le plus rapide. |
| `col[20..22]` | `enabled`, `contract_ref`, `code_entrypoint` | `true, elected_nms_poles_res11, core/logic_build_pyramid_poles_nms.py` | Strate active exportée dans `elected_nms_poles_res11.parquet`. |

- **Trace SQL et GeoParquet de bout en bout** :
  1. **Étape `25` (`magnet_pyramid_scores_res12.parquet` & `elected_nms_poles_res11.parquet`)** : projette sur chaque aimant `h3_res12` (via `p11 = h3_to_parent_macro(h3_res12, 11)`) les 3 colonnes `score_n1_retail_raw`, `score_n1_retail_aff`, `score_n1_retail_loco`, et élit les pôles `pole_id = 'nms_n1_retail_daily__' || lower(printf('%015x', cell_h3))`.
  2. **Chaîne `ISO 31 -> INFRA 50 (h3_res6_v3) -> ISO 37 (0 HTTP)`** : chaque pôle élu est injecté dans `targets_0d_point_res11.parquet` avec `entity_weight = GREATEST(1, entity_count_in_ring3)`, routé en `pedestrian` et `bicycle` dans `edges_res11_cache` (`INFRA 50`), et rétro-propagé à `0` HTTP dans `res12_tt_edges.parquet` (`ISO 37`).
  3. **Étape `38` (`res12_tt_matrix.parquet`)** : alimente `tt1_nms_n1_retail_walk_s`, `tt1_nms_n1_retail_bike_s`, le ratio d'enclavement `barrier_ratio_n1_retail_walk`, l'indice gravitaire de Hansen `gravity_food_walk` (pondéré par `entity_weight`) et le numérateur de `gravity_scale_ratio_n1_n2`.
  4. **Étape `52` (`wide_feature_*_res12.parquet`)** : émet les 5 colonnes d'isochrones `nms_n1_retail_daily_5m/10m/15m_walk_count` et `5m/10m_bike_count` (projetant `SUM(entity_weight)`), et sert de point d'attache (`r11_pole_map`) aux `31` tuples diffus de `nms_n1_retail_daily` pour alimenter `macro_cat_grocery` et `macro_cat_restaurant_all`.

### 4.2. Cas Nominal 2 — Polarité Commerciale de Quartier `Res 10` Multimodale (`nms_n2_quarter_commercial`, ligne 27)

```csv
nms_n2_quarter_commercial,STRATUM_2_QUARTER_R10,LEVEL_2_RES10_RING3,10,3,3,1.00|0.70|0.40|0.20,5.0,18.0,35.0,5.0,2.0,60,nms_n2_quarter_commercial|supermarket_anchor,900:1200,900:3500,1200:5000,600:5000,1,1,true,elected_nms_poles_res11,core/logic_build_pyramid_poles_nms.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..3]` | `pole_stratum_slug` .. `h3_res` | `nms_n2_quarter_commercial, STRATUM_2_QUARTER_R10, LEVEL_2_RES10_RING3, 10` | Polarité commerciale et Horeca de quartier évaluée au grain `h3_res = 10` (disque `Ring-3` de $37$ cellules `Res 10` $\approx 55{,}7\text{ ha}$). |
| `col[7..10]` | `tau_low` .. `tau_abs_floor` | `5.0, 18.0, 35.0, 5.0` | Exige un score gravitaire `r3_score_loco >= 18.0` en ville (`URBAN_ABS`) ou un plancher `>= 5.0` avec dominance $\ge 2.0\times$ en bloc rural (`RURAL_REL_RES8`). |
| `col[13]` | `input_quota_groups_pipe` | `nms_n2_quarter_commercial\|supermarket_anchor` | Combine les `57` tuples actifs de commerces spécialisés, banques, services et restaurants de `nms_n2_quarter_commercial` avec les locomotives `supermarket_anchor`. |
| `col[14..17]` | `walk_s_m` .. `auto_s_m` | `900:1200, 900:3500, 1200:5000, 600:5000` | **Ouverture multimodale complète des 4 modes** : marche ($15\text{ min} / 1{,}2\text{ km}$), vélo ($15\text{ min} / 3{,}5\text{ km}$), transport public ($20\text{ min} / 5\text{ km}$) et auto ($10\text{ min} / 5\text{ km}$). |
| `col[18..22]` | `knn_quota` .. `code_entrypoint` | `1, 1, true, elected_nms_poles_res11, core/logic_build_pyramid_poles_nms.py` | Fenêtre K-NN $1+1=2$ candidats ; exporté dans `elected_nms_poles_res11.parquet`. |

- **Trace SQL et GeoParquet de bout en bout** :
  - **Étape `25`** : exporte `score_n2_commercial_raw`, `score_n2_commercial_aff`, `score_n2_commercial_loco` dans `magnet_pyramid_scores_res12.parquet` (par jointure `p10 = h3_to_parent_macro(h3_res12, 10)`).
  - **Étape `38`** : génère les 4 KPIs modaux `tt1_nms_n2_quarter_walk_s`, `tt1_nms_n2_quarter_bike_s`, `tt1_nms_n2_quarter_tc_s`, `tt1_nms_n2_quarter_auto_s`, le ratio d'enclavement `barrier_ratio_n2_quarter_walk`, et intervient simultanément au dénominateur de `gravity_scale_ratio_n1_n2` et au numérateur de `gravity_scale_ratio_n2_n3`.
  - **Étape `52`** : émet ses isochrones individuels sur les 4 modes (`5:400|10:800|15:1200` en `walk`, `5:1500|10:3500` en `bike`, `15:5000` en `tc`, `5:2500|10:5000` en `auto`) et ancre la couture diffuse des `174` tuples de `nms_n2_quarter_commercial` vers `macro_cat_quarter_commercial` et `macro_cat_restaurant_all`.

---

## 5. Décodage de 2 Lignes Ésotériques (Cas Limites / Exceptions Métier)

### 5.1. Cas Limite 1 — L'Unique Strate Pyramidale sans Marge de Sécurité K-NN (`knn_safety_margin = 0`) et au Plancher Minimal `tau_abs_floor = 2.5` (`nms_n1_transit_hub_surface`, ligne 26)

```csv
nms_n1_transit_hub_surface,STRATUM_1_PROXIMITY_R11,LEVEL_1_RES11_RING3,11,3,3,1.00|0.70|0.40|0.20,1.5,7.5,12.0,2.5,2.0,60,nms_n1_transit_hub_surface|stop_bus_any|stop_tram_any,900:1200,600:2500,0:0,0:0,1,0,true,elected_nms_poles_res11,core/logic_build_pyramid_poles_nms.py
```

- **Justification architecturale des deux particularités de `nms_n1_transit_hub_surface`** :
  1. **Pourquoi `knn_safety_margin = 0` (`1 + 0 = 1`, unique strate du CSV à marge nulle)** :
     - Un commerce ou un équipement de santé peut se trouver au cœur d'un îlot piétonnier, d'une galerie ou derrière une voie ferrée, justifiant `knn_safety_margin = 1` ($1+1=2$ candidats routés dans Valhalla) au cas où le pôle le plus proche à vol d'oiseau subirait un détour routier.
     - À l'inverse, un pôle d'arrêts de transport de surface (`stop_bus_any`, `stop_tram_any`) est **par construction implanté directement sur les axes du réseau routier circulable (`origins_res11`)** ! Son centroïde `Res 11` coïncide avec la chaussée routable sans obstacle d'îlot intérieur, et les arrêts individuels de bus (`stop_bus_any`) et de tram (`stop_tram_any`) sont déjà routés avec `knn_quota = 2` en `STRATUM_0_DISCRETE_POLE`. Poser `knn_safety_margin = 0` économise ainsi $50\%$ des requêtes Valhalla sur cette strate sans aucune perte de précision.
  2. **Pourquoi `tau_abs_floor = 2.5` et `tau_med_urban = 7.5`** :
     - Chaque poteau d'arrêt de bus ou de tram possède un poids unitaire $w_{\text{loco}} = 1.0$. Si `tau_abs_floor` valait $1.0$ ou $2.0$, un simple arrêt de bus isolé (ou une paire d'arrêts face-à-face $1.0 + 1.0 = 2.0$) au bord d'une route de campagne serait élu comme « pôle multimodal de surface » sous le régime `RURAL_REL_RES8` !
     - Le plancher strict `tau_abs_floor = 2.5` garantit mathématiquement qu'un arrêt simple ($1.0$) ou un simple couple d'arrêts opposés ($2.0$) ne franchit jamais le seuil, tandis qu'un véritable carrefour de correspondance villageois réunissant au moins 3 quais/arrêts proches (ex. $1.0 + 1.0 + 0.7 = 2.7 \ge 2.5$) ou un nœud urbain dense ($\ge 7.5$) est élu.

### 5.2. Cas Limite 2 — Agrégateur Universel par Joker `input_quota_groups_pipe = *` à `h3_res = 9`, `walk_s_m = 0:0` et `tau_high = 150.0` (`nms_n3_urban_core_hub`, ligne 30)

```csv
nms_n3_urban_core_hub,STRATUM_3_CATCHMENT_R9,LEVEL_3_RES9_RING3,9,3,3,1.00|0.70|0.40|0.20,20.0,60.0,150.0,25.0,2.0,60,*,0:0,1200:5000,1800:10000,900:10000,1,1,true,elected_nms_poles_res11,core/logic_build_pyramid_poles_nms.py
```

- **Justification architecturale des trois singularités de `nms_n3_urban_core_hub`** :
  1. **Le joker universel `input_quota_groups_pipe = *` (`01_local_masses_and_ring3_scores.sql:102`)** :
     - Si `nms_n3_urban_core_hub` n'agrégeait que les `22` tuples portant `quota_group_slug = nms_n3_urban_core_hub` dans `routing_tuples_cfg.csv` (dont un seul, `lu_recreation__stadium`, est à `enabled = true`), aucun centre-ville ne pourrait atteindre `tau_med_urban = 60.0` !
     - Un cœur d'agglomération métropolitain (`LEVEL_3_RES9_RING3`, disque de $37$ hexagones `Res 9` $\approx 3{,}9\text{ km}^2$) émerge de la **coalescence spatiale de toutes les fonctions urbaines confondues** (commerces quotidiens `N1`, artères commerciales `N2`, restaurants, cliniques, écoles, universités, gares, mairies, musées). La clause SQL `TRIM(ps.input_quota_groups_pipe) = '*'` somme donc la masse `w_loco` de l'intégralité des tuples actifs non-adresses sur la grille `Res 9`, exigeant une masse critique de `60.0` en régime urbain (`150.0` pour un hypercentre majeur `tau_high`) ou un plancher incompressible de `25.0` avec dominance $\ge 2.0\times$ en chef-lieu rural.
  2. **L'extinction piétonne directe `walk_s_m = 0:0` couplée aux budgets régionaux `bike = 1200:5000`, `tc = 1800:10000`, `auto = 900:10000`** :
     - À l'échelle d'un bassin d'emploi `Res 9`, l'accessibilité se mesure en vélo ($20\text{ min} / 5\text{ km}$), en transport en commun ($30\text{ min} / 10\text{ km}$) et en voiture ($15\text{ min} / 10\text{ km}$), alimentant en étape `38` les KPIs `tt1_nms_n3_urban_core_bike_s`, `tt1_nms_n3_urban_core_tc_s`, `tt1_nms_n3_urban_core_auto_s` et les deux ratios de compétitivité modale `modal_tc_vs_auto_n3_urban_core` et `modal_bike_vs_auto_n3_urban_core`.
  3. **Rôle d'ancre souveraine en `INFRA 50/55` (`infra_build_routing_pillars` & `infra_build_transit_probes`)** :
     - Le pôle `nms_n3_urban_core_hub` élu présentant le score `r3_score_loco` maximal sur le TOI est automatiquement résolu comme point de convergence central des sondes multimodales `/route` (`transit_probes_res9_cache`, consommées à `0` HTTP en `ISO 37/38/52`), supprimant toute dépendance à des coordonnées GPS figées en dur lors du passage de Bruxelles à Namur, Arlon, Leuven ou la Belgique entière.
