# docs/guides/pipeline_iso/scoring_ring3_et_election_nms.md

# Étape `25` (`build_pyramid_poles_nms`) : Concentration de POIs Non Plafonnée (`raw`, `aff`, `loco`), Algorithme `NMS (k = 3)`, Double Seuil Adaptatif `URBAN_ABS` vs `RURAL_REL_RES8` & Rattachement `origins_res11` (`h3_res7`)

Ce guide détaille l'architecture mathématique, algorithmique et SQL de l'étape `25` (**`build_pyramid_poles_nms`**) au sein de la topologie **`4` DAGs / `29` étapes** (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS` ; baseline commerciale certifiée **`benelux_fr_de`** `14.97M` / `14 968 592` cellules `H3 Res 12`, double sentinelle canonique `TEST_ONLY` **`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t` ; les tableaux Bruxelles `266,702` aimants ci-dessous servent de référence historique d'étalonnage `TEST_ONLY`). Elle est gouvernée par `config/csv/pyramid_strata_nms_cfg.csv`, `core/logic_build_pyramid_poles_nms.py` et les deux micro-SQL `core/sql/build_pyramid_poles_nms/01_local_masses_and_ring3_scores.sql` (`97 L`) et `core/sql/build_pyramid_poles_nms/02_nms_election_and_origin_attach.sql` (`85 L`) (`[REG-VAL-08]`, `[REG-SUPER-02]`, `[GLOBAL-ARC-10]`, `[GLOBAL-ARC-14]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Séparation Architecturale Fondamentale : Concentration Gravitaire Non Plafonnée (`ISO 25`) vs Quotas K-NN de Routage (`INFRA 50` & `ISO 37/38`)

Une erreur classique des moteurs géospatiaux consiste à plafonner arbitrairement le nombre de commerces pris en compte lors de la détection des centralités, ou à l'inverse à router individuellement chaque commerce dans le graphe routier. Le moteur **GEO-ETL** applique une **séparation stricte entre la détection gravitaire (`ISO 25`) et le routage réseau (`INFRA 50`, consommé à `0` HTTP en `ISO 37/38/52`)** :

1. **En `ISO 25` (`build_pyramid_poles_nms`) — Zéro plafond de comptage sur la concentration de POIs** :
   - La CTE `tmp_pyramid_cell_masses` (`01_local_masses_and_ring3_scores.sql`, `97 L`) somme **100 % des entités physiques non-adresses** (`WHERE entity_role <> 'ADDRESS' AND h3_res12 > 0`, dédupliquées par `GROUP BY entity_id, tuple_slug`) présentes sur chaque cellule `Res 11`, `Res 10` ou `Res 9`, puis `tmp_pyramid_ring3_scores` (`02_nms_election_and_origin_attach.sql:4-9`) convolue ces masses sur l'intégralité des $37$ hexagones du disque `Ring-3` sans aucun écrêtage.
   - **Preuve chiffrée sur Bruxelles (`25_build_pyramid_poles_nms/reports/01_report_pyramid_ring3_and_nms_poles.txt`, Table 1)** :
     - Sur un pôle commercial de quartier `N2_QUARTER_COMMERCIAL` (`Res 10`), le score `Ring-3` cumulé atteint **`328.20` en schéma `raw`** (**`333.33` en schéma `loco`**) ;
     - Sur l'ensemble des trois strates de niveau 2 (`N2_ALL`), le maximum atteint **`396.20` en `raw`** (**`402.07` en `loco`**) ;
     - Sur un cœur métropolitain `N3_URBAN_CORE_HUB` (`Res 9`), le disque `Ring-3` cumule jusqu'à **`1,773.50` en `raw`** (**`1,791.62` en `aff`** et **`1,810.44` en `loco`**, avec une médiane bruxelloise à `94.05` et une moyenne à `187.73`).
2. **En `INFRA 50` & `ISO 37/38/52` — Routage parcimonieux vers les sommets NMS élus + Propagation de la masse réelle `entity_count_in_ring3`** :
   - Une fois les **`316` sommets spatiaux** élus par suppression des non-maxima locaux `NMS (k=3)` à Bruxelles, `INFRA 50` (`infra_build_routing_pillars`) n'interroge Valhalla que vers `knn_quota = 1` (+ `knn_safety_margin`) pôle par strate et par bloc `h3_res8` (partitions `h3_res6_v3` consommées à `0` HTTP en `ISO 37`) ;
   - Toutefois, chaque pôle élu dans `elected_nms_poles_res11.parquet` (`25` colonnes) transporte son compte exact d'entités physiques `entity_count_in_ring3` (`INTEGER`), qui est injecté comme poids gravitaire `entity_weight` dans le modèle de Hansen (`gravity_food_walk` en `ISO 38`) et dans le décompte d'entités atteignables des colonnes `nms_n1_*` / `nms_n2_*` / `nms_n3_*` en `ISO 52`.

---

## 2. Mécanique Exacte des 3 Schémas de Pondération (`raw`, `aff`, `loco`) & Rôle des Locomotives et du Discount (`[REG-SUPER-02]`)

### 2.1. Formules Mathématiques et Résolution Lexical-Brand (`01_local_masses_and_ring3_scores.sql`, `97 L`)
Lors de l'initialisation de `BuildPyramidPolesNmsProcessor` (`core/logic_build_pyramid_poles_nms.py:91-95`), le score de référence neutre `score_neutral = 50.0` est extrait dynamiquement de la ligne `*` de `config/csv/brands_affluence_cfg.csv`. Pour chaque entité non-adresse présente dans `super_magnet_features`, la CTE `brand_matches` teste les motifs RegExp UTF-8 à frontières de mots `(^|[^a-zA-Z0-9À-ÿ])(pattern)($|[^a-zA-Z0-9À-ÿ])` de `brands_affluence_cfg.csv` en respectant le garde-fou `requires_brand_or_exact` (`[REG-SUPER-02]`), et sélectionne le motif de `affluence_score` maximal (`entity_best`). Chaque entité $e$ reçoit alors **trois poids parallèles** :

$$w_{\text{raw}}(e) = 1.0, \qquad w_{\text{aff}}(e) = \text{ROUND}\!\left(\frac{\text{COALESCE}(\text{matched\_score},\; 50.0)}{50.0},\; 4\right) \in [0.40, 1.70], \qquad w_{\text{loco}}(e) = \text{ROUND}\big(\text{COALESCE}(\text{matched\_gw},\; 1.0),\; 4\big) \in [0.20, 1.70]$$

| Catégorie d'Enseigne (`brands_affluence_cfg.csv`) | Exemples en Belgique (`BE`) | `affluence_score` $\to$ $w_{\text{aff}}(e)$ | `gravity_weight` $\to$ $w_{\text{loco}}(e)$ | Effet sur la Socio-Économie (Étape `21` `aff`) vs Élection de Pôle NMS (Étape `25` `loco`) |
| :--- | :--- | :---: | :---: | :--- |
| **Luxe & Gastronomie Premium (`TIER_1_LUXURY`)** | `Delvaux`, `Natan`, `Rob`, `Delitraiteur`, `Färm`, `Bio-Planet`, `Apple` | $80..85 \to \mathbf{1.60..1.70}$ | $\mathbf{1.20..1.35}$ | Fort indice de pouvoir d'achat (`aff`), et contribution positive modérée à la centralité commerciale (`loco`). |
| **Grandes Locomotives Généralistes (`TIER_2/3`)** | `Delhaize`, `Carrefour`, `IKEA`, `Decathlon`, `Fnac`, `Grand Optical`, `Brico` | $50..65 \to \mathbf{1.00..1.30}$ | $\mathbf{1.25..1.70}$ | Poids de locomotive commerciale majeur ($w_{\text{loco}}$ jusqu'à $1.70$) ancrant les pôles de quartier `N2` et cœurs `N3`. |
| **Locomotives Discount (`TIER_4_DISCOUNT` Locomotives)** | **`Colruyt`, `Aldi`, `Lidl`, `Action`, `Kruidvat`, `Zeeman`, `Wibra`, `Primark`** | $20..25 \to \mathbf{0.40..0.50}$ | $\mathbf{1.25..1.40}$ | **Dissociation clé `[REG-SUPER-02]`** : abaisse l'indice d'affluence socio-économique en étape `21` ($w_{\text{aff}} = 0.40$), mais **amplifie la masse gravitaire en étape `25` ($w_{\text{loco}} = 1.40$)** car un supermarché Colruyt, Aldi ou Lidl est une locomotive génératrice de flux quotidiens ! |
| **Nuisances Commerciales (`TIER_4_DISCOUNT` Paris/Prêts)** | **`Ladbrokes`, `Circus`, `Golden Palace`, `Unibet`, `Bingoal`, `Cash Converters`** | $15..20 \to \mathbf{0.30..0.40}$ | $\mathbf{0.20..0.50}$ | Pénalise à la fois le standing socio-économique ($w_{\text{aff}}$) et la masse gravitaire ($w_{\text{loco}} = 0.20$), empêchant une concentration d'agences de paris de créer un faux pôle commercial. |

### 2.2. Démonstration Chiffrée sur Bruxelles : Impact Décisif du Schéma `loco` (`Table 2` du Rapport de l'Étape `25`)
La Table 2 du rapport `25_build_pyramid_poles_nms/reports/01_report_pyramid_ring3_and_nms_poles.txt` compare sur les `266,702` aimants de Bruxelles le nombre de pôles élus selon les trois schémas `raw`, `aff` et `loco` :

| Strate Pyramidale (`pole_stratum_slug`) | Résolution & Seuil `tau_med_urban` | Pôles Élus en `raw` (`urban` + `rural`) | Pôles Élus en `aff` (`urban` + `rural`) | Pôles Élus en **`loco` (SSOT Actif)** (`urban` + `rural`) | Stabilité Spatiale `loco vs raw` & Analyse Urbaine |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`nms_n1_retail_daily`** | `Res 11` ($\tau = 8.0$) | `16` (`15 + 1`) | `21` (`19 + 2`) | **`23` (`21 + 2`)** | **`+43.7%` de pôles quotidiens élus en `loco` vs `raw`** (`65.2%` de stabilité) : le poids locomotive $w_{\text{loco}} = 1.40$ des enseignes discount (`Colruyt`, `Aldi`, `Lidl`, `Action`) fait émerger **7 centralités quotidiennes supplémentaires** dans les quartiers populaires qui restaient sous le seuil $\tau = 8.0$ en comptage brut `raw` ! |
| **`nms_n1_transit_hub_surface`** | `Res 11` ($\tau = 5.0$) | `33` (`22 + 11`) | `33` (`22 + 11`) | **`33` (`22 + 11`)** | **`100.0%` de stabilité** : les arrêts STIB/De Lijn/TEC n'ont pas d'enseigne commerciale ($w_{\text{raw}} = w_{\text{aff}} = w_{\text{loco}} = 1.0$). |
| **`nms_n2_quarter_commercial`** | `Res 10` ($\tau = 45.0$) | `91` (`86 + 5`) | `93` (`87 + 6`) | **`94` (`89 + 5`)** | **`+3` pôles de quartier supplémentaires en `loco`** (`86.2%` de stabilité) grâce aux locomotives commerciales et alimentaires. |
| **`nms_n2_health_care_local`** | `Res 10` ($\tau = 16.0$) | `95` (`89 + 6`) | `94` (`88 + 6`) | **`96` (`90 + 6`)** | **`97.9%` de stabilité** (`+1` pôle médical de quartier élu en `loco` grâce aux chaînes de pharmacies/opticiens). |
| **`nms_n2_leisure_green_culture`** | `Res 10` ($\tau = 18.0$) | `43` (`38 + 5`) | `41` (`36 + 5`) | **`41` (`36 + 5`)** | **`90.2%` de stabilité** : le schéma `loco` ($w_{\text{loco}} = 0.20$ sur les salles de paris/jeux) élimine `2` faux pôles de loisirs dominés par des agences de paris sportifs ! |
| **`nms_n3_urban_core_hub`** | `Res 9` ($\tau = 380.0$) | `30` (`30 + 0`) | `30` (`30 + 0`) | **`29` (`29 + 0`)** | **`100.0%` de stabilité structurelle** sur les `29` cœurs métropolitains majeurs de Bruxelles. |
| **TOTAL BRUXELLES** | **`Res 11 / 10 / 9`** | **`308`** | **`312`** | **`316` (`287` `URBAN_ABS` + `29` `RURAL_REL_RES8`)** | Sélection officielle persistée dans `elected_nms_poles_res11.parquet` (filtrée sur `WHERE scheme = 'loco'`). |

---

## 3. Expansion PyArrow à Deux Passes (`seed_arrow` $\to$ `r3_arrow`) & Convolution Radiale `Ring-3`

### 3.1. Pourquoi Deux Appels Successifs à `expand_h3_grid_rings_to_flat_arrow_table` Sont Nécessaires (`core/logic_build_pyramid_poles_nms.py:110-122`)
Un hexagone $c$ qui ne contient lui-même aucun POI (`local_mass = 0`, par exemple le centre géométrique d'un carrefour ou d'une place entourée de façades commerciales sur ses anneaux $d=1, 2, 3$) peut parfaitement recueillir le score `Ring-3` maximal de son voisinage ! Si la convolution n'était évaluée que sur les cellules $c$ possédant `local_mass > 0`, ces centres de places seraient ignorés et la grille de voisinage `NMS (k=3)` comporterait des trous.

`BuildPyramidPolesNmsProcessor._build_pyramid_poles_nms()` exécute donc **deux passes PyArrow plates** :
1. **Passe 1 — Dilatation des graines (`seed_arrow`, lignes 110-118)** :
   - Extrait les cellules uniques `mass_cells` ayant `mass_raw > 0` dans `tmp_pyramid_cell_masses` ;
   - Appelle `seed_arrow = expand_h3_grid_rings_to_flat_arrow_table(mass_cells, 3, include_center=True)` pour obtenir toutes les cellules situées à distance $d \le 3$ d'au moins un POI, et les filtre contre les cellules actives du TOI (`tmp_pyramid_active_magnets`) pour former l'ensemble complet des candidats `cand_cells` ;
2. **Passe 2 — Table de convolution et de voisinage NMS (`r3_arrow`, lignes 120-122)** :
   - Appelle `r3_arrow = expand_h3_grid_rings_to_flat_arrow_table(cand_cells, 3, include_center=True)` et l'enregistre sous `tmp_ring3_expansion_arrow` ;
   - Cette table unique alimente à la fois la convolution radiale `tmp_pyramid_ring3_scores` ($d \in \{0, 1, 2, 3\}$) et la vue des paires de compétition NMS `tmp_nms_k3_pairs` (`WHERE ring_dist >= 1`, soit les $36$ voisins $d \in \{1, 2, 3\}$ de chaque candidat).

### 3.2. Équation de Convolution Radiale `Ring-3` et Table `magnet_pyramid_scores_res12.parquet` (`19` Colonnes)
Avec le vecteur de décroissance radiale `ring_weights_pipe = 1.00|0.70|0.40|0.20` (`config/csv/pyramid_strata_nms_cfg.csv`), le score `Ring-3` d'une cellule candidate $c$ pour la strate $s$ et le schéma $m \in \{\texttt{raw}, \texttt{aff}, \texttt{loco}\}$ est calculé en SQL pur (`02_nms_election_and_origin_attach.sql:4-9`) :

$$S_{s, m}^{\text{Ring-3}}(c) = \text{ROUND}\!\left(\sum_{d=0}^{3} w_d \cdot \sum_{v \in \text{Ring}_d(c)} M_{s, m}(v),\; 4\right), \qquad (w_0, w_1, w_2, w_3) = (1.00,\; 0.70,\; 0.40,\; 0.20)$$

Le script `02_nms_election_and_origin_attach.sql` (lignes 25-30) projette ensuite ces scores sur chaque aimant `h3_res12` (via ses parents `h3_res11`, `h3_res10`, `h3_res9`) pour matérialiser **`magnet_pyramid_scores_res12.parquet`** (`19` colonnes triées par `ORDER BY am.h3_res12 ASC` `[GLOBAL-ARC-50]`) :
- **`5` colonnes d'index H3** : `h3_res12`, `h3_res11`, `h3_res10`, `h3_res9`, `h3_res8` (`BIGINT`) ;
- **`12` scores `Ring-3`** : `score_n1_retail_raw`, `score_n1_retail_aff`, `score_n1_retail_loco`, `score_n1_transit_loco`, `score_n2_commercial_raw`, `score_n2_commercial_aff`, `score_n2_commercial_loco`, `score_n2_health_loco`, `score_n2_leisure_loco`, `score_n3_core_raw`, `score_n3_core_aff`, `score_n3_core_loco` (`DOUBLE`) ;
- **`2` ratios gravitaires inter-échelles** : `gravity_scale_ratio_n1_n2` et `gravity_scale_ratio_n2_n3` (`DOUBLE`).

---

## 4. Suppression des Non-Maxima Locaux `NMS (k = 3)` & Double Seuil Adaptatif `URBAN_ABS` vs `RURAL_REL_RES8`

### 4.1. Ordre Total Déterministe à 3 Niveaux sur les Plateaux d'Ex-Æquo (`02_nms_election_and_origin_attach.sql:38-45`)
Dans la CTE `nbr_cmp`, un candidat $s$ est dominé par un voisin $n \in \text{Disk}_3(s) \setminus \{s\}$ si et seulement si $n$ le surpasse selon l'ordre lexicographique strict à 3 niveaux :

$$\text{Dominated}(s) \iff \exists\, n \in \text{Disk}_3(s) \setminus \{s\} \text{ tel que } \Big(S^{\text{Ring-3}}(n) > S^{\text{Ring-3}}(s)\Big) \;\lor\; \Big(S^{\text{Ring-3}}(n) = S^{\text{Ring-3}}(s) \land M_{\text{local}}(n) > M_{\text{local}}(s)\Big) \;\lor\; \Big(S^{\text{Ring-3}}(n) = S^{\text{Ring-3}}(s) \land M_{\text{local}}(n) = M_{\text{local}}(s) \land \text{cell\_h3}(n) < \text{cell\_h3}(s)\Big)$$

Un candidat $s$ est un **maximum local strict (`is_max_loco = TRUE`)** lorsque `NOT c.dom_loco` (et $S^{\text{Ring-3}}(s) > 0$). L'inclusion de la masse locale $M_{\text{local}}$ au niveau 2 puis de l'identifiant `cell_h3 ASC` au niveau 3 garantit mathématiquement qu'un plateau de score `Ring-3` égal élit toujours **exactement un seul sommet vainqueur** (celui qui porte physiquement le plus de commerces en son centre, ou à défaut le plus petit index H3).

### 4.2. Double Seuil Adaptatif Belge `URBAN_ABS` vs `RURAL_REL_RES8` (`02_nms_election_and_origin_attach.sql:46-65`)
Pour couvrir sans angle mort à la fois les hypercentres denses (Bruxelles, Anvers, Gand, Liège) et les communes périurbaines ou rurales (Uccle-Sud, Brabant, Ardenne, Westhoek), chaque bloc `block_res8` est qualifié par son nombre d'ancres routières `n_orig_r11 = COUNT(DISTINCT origin_res11)` et ses statistiques de bloc (`orig_r8`) :
1. **Normalisation de `mean_loco_res8` par la surface habitée (lignes 47-49)** :
   $$\mu_{\text{res8}}(b_8, s) = \frac{\sum_{c \in b_8} S_s^{\text{Ring-3}}(c)}{\max\!\big(1,\; \text{COUNT}(c),\; N_{\text{orig}}(b_8, \text{h3\_res})\big)}$$
   Diviser la somme des scores par $\max(\text{COUNT}(c), N_{\text{orig}}(b_8, \text{h3\_res}))$ empêche un village ne possédant qu'une seule cellule commerciale active ($\text{COUNT}(c) = 1$) au milieu de 40 cellules résidentielles d'avoir une moyenne artificiellement égale à son propre maximum ($\mu = S_{\max}$), ce qui aurait bloqué le test relatif $S \ge 2.0 \cdot \mu$.
2. **Condition de bascule `is_rural_block` et élection (lignes 50-65)** :
   - Un bloc `block_res8` bascule en régime rural si `n_orig_r11 <= rural_max_origins_res8` (`60`) **et** qu'aucune cellule du bloc n'atteint le seuil urbain `tau_med_urban` (`max_score_res8 < tau_med_urban`) ;
   - **Régime `URBAN_ABS`** : `is_max_loco = TRUE AND r3_score_loco >= tau_med_urban` (`287` pôles élus sur la référence historique `TEST_ONLY` Bruxelles en schéma `loco`) ;
   - **Régime `RURAL_REL_RES8`** : `is_max_loco = TRUE AND is_rural_block = TRUE AND r3_score_loco >= tau_abs_floor AND (r3_score_loco / GREATEST(rel_res8_mean_floor, mean_loco_res8)) >= rel_res8_ratio` (`29` pôles élus dans les franges boisées/périurbaines de Bruxelles : Forêt de Soignes, Uccle, Watermael-Boitsfort, Neerpede).

---

## 5. Rattachement Déterministe `origins_res11` par Hash Join `h3_res7` & Zéro Orphelin (`02_nms_election_and_origin_attach.sql:58-85`)

Un pôle NMS élu à `Res 10` (`N2`) ou `Res 9` (`N3`) a pour centroïde géométrique le centre de l'hexagone `Res 10` ou `Res 9`, qui peut tomber au milieu d'un pâté de maisons ou d'un parc. Pour qu'il soit routable par Valhalla sans échec de snapping routier, la requête de création de **`elected_nms_poles_res11.parquet`** (`25` colonnes, lignes 58-85) reprojette les coordonnées métriques **`EPSG:3035`** (`ST_Transform(..., 'OGC:CRS84', '{metric_crs}', true)` avec `always_xy = true` `[GLOBAL-ARC-10]`) et rattache chaque pôle élu à la meilleure ancre routière **`target_res11 = o.origin_res11`** issue de `ov_origins_res11.parquet` :

```sql
FROM elected e
LEFT JOIN anchors o
  ON h3_to_parent_macro(o.origin_res11, 7) = h3_to_parent_macro(e.cell_h3, 7)
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY e.pole_stratum_slug, e.cell_h3
    ORDER BY
        COALESCE(o.is_toi_origin, 0) DESC,
        CASE WHEN (e.h3_res = 11 AND o.origin_res11 = e.cell_h3) OR (e.h3_res < 11 AND h3_to_parent_macro(o.origin_res11, e.h3_res) = e.cell_h3) THEN 0 ELSE 1 END ASC,
        CASE WHEN (e.h3_res = 11 AND o.origin_res11 = e.cell_h3) OR (e.h3_res < 11 AND h3_to_parent_macro(o.origin_res11, e.h3_res) = e.cell_h3) THEN COALESCE(o.n_child_res12, 1) ELSE 0 END DESC,
        COALESCE(o.is_true_intersection, FALSE) DESC,
        ((e.cx_3035 - o.x_3035)*(e.cx_3035 - o.x_3035) + (e.cy_3035 - o.y_3035)*(e.cy_3035 - o.y_3035)) ASC,
        o.origin_res11 ASC
) = 1
ORDER BY target_res11 ASC, pole_stratum_slug ASC, pole_id ASC;
```

- **Analyse des 5 critères de classement et de la Table 3 de Bruxelles (`AUDIT_ORIGIN_RES11_ANCHOR_ATTACHMENT`)** :
  1. **Appartenance géométrique directe (`CASE ... THEN 0 ELSE 1 END ASC`)** : privilégie une ancre `origin_res11` située physiquement à l'intérieur de l'hexagone élu `e.cell_h3` ;
  2. **Densité routière interne (`n_child_res12 DESC`)** : à l'intérieur d'un pôle `Res 10` ou `Res 9`, choisit la cellule `Res 11` concentrant le plus d'aimants routiers `Res 12` ;
  3. **Carrefour réel (`is_true_intersection DESC`)** : favorise un nœud d'intersection routière (degré $\ge 3$) ;
  4. **Proximité métrique (`d_tgt_offset_m ASC` en `EPSG:3035`)** : minimise le décalage euclidien au centroïde du pôle ;
  5. **Bris d'égalité déterministe (`o.origin_res11 ASC`)**.
- **Résultat sur Bruxelles (Table 3)** : **`316 / 316` pôles rattachés (`100.00%`, `orphan_cnt = 0`)**, avec `26/26` et `33/33` correspondances au centre exact (`ring_dist_r11 = 0`, `max_ring_dist_r11 = 0`) sur les deux strates `Res 11` (`N1`), une distance maximale de `max_ring_dist_r11 = 1` anneau `Res 11` sur les trois strates `Res 10` (`N2`), et `max_ring_dist_r11 = 4` anneaux `Res 11` (soit $\le 180\text{ m}$, toujours à l'intérieur du disque d'un hexagone parent `Res 9` !) sur `nms_n3_urban_core_hub`.
