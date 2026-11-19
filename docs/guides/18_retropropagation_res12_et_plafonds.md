# docs/guides/18_retropropagation_res12_et_plafonds.md
# VERSION ID: 01

# Guide 18 — Étape `37` (`backprop_tt_edges_res12`) : Rétro-Propagation Vectorisée `Res 11 / Res 9 -> Res 12`, Pénalité `ONEWAY`, Synthèse `transit` & Re-Classement K-NN par `(origin_res12, mode, quota_group_slug)`

Ce guide documente la mécanique mathématique et SQL de l'étape `37` (**`backprop_tt_edges_res12`**), exécutée par `BackpropTtEdgesRes12Processor` (`core/logic_backprop_tt_edges_res12.py`) et les deux micro-SQL `core/sql/backprop_tt_edges_res12/01_prepare_backprop_targets.sql` et `02_backprop_res12_edges.sql` (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Fusion Vectorisée des Arêtes Locales `Res 11` et Macro `Res 9` (`core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql:5-25`)

### 1.1. Construction du Graphe Unifié `tmp_bp_res11_edges`
À l'issue des étapes `35` et `36`, le moteur dispose de deux graphes d'arêtes complémentaires :
1. **`sparse_edges_res11.parquet` (Étape `35`)** : `10,820,563` arêtes locales $(o_{11}, t_{11}, m)$ routées au grain `Res 11` ;
2. **`macro_edges_res9.parquet` (Étape `36`)** : `302,785` arêtes régionales $(p_9, t_{11}, m)$ routées depuis l'ancre représentative de chaque cellule parente `parent_res9`.

La table temporaire **`tmp_bp_res11_edges`** (`02_backprop_res12_edges.sql:5-25`) projette chaque arête régionale de `parent_res9` sur toutes ses ancres enfants `o.origin_res11` (`JOIN tmp_bp_origins_r11 o ON o.parent_res9 = m.parent_res9`), l'unit par `UNION ALL` avec `sparse_edges_res11`, et déduplique chaque triplet `(origin_res11, target_res11, mode)` en conservant le chemin le plus rapide (`MIN(travel_time_sec)`, `MIN(network_dist_m)`).

### 1.2. Projection Déterministe des Cibles `target_res11 -> target_res12` (`01_prepare_backprop_targets.sql:33-83`)
Pour que le graphe final `res12_tt_edges.parquet` soit intégralement indexé au grain atomique `Res 12` (`origin_res12 -> target_res12`), la table `tmp_bp_enriched_targets` (`01_prepare_backprop_targets.sql:37`) résout l'identifiant `target_res12` de chaque cible unifiée des étapes `31..34` :

```sql
COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12
```

La table `tmp_bp_target_nodes` (lignes 49-65) agrège ensuite par `(target_res11, target_res12)` le décalage minimal `min_d_tgt_offset_m = MIN(d_tgt_offset_m)` et les plafonds cinématiques maximaux `walk_max_s`, `bike_max_s`, `tc_max_s` et `auto_max_s` des tuples portés par ce nœud cible.

---

## 2. Équations Cinématiques de Rétro-Propagation `Res 11 -> Res 12` & Pénalité Directionnelle `ONEWAY` (`02_backprop_res12_edges.sql:28-43`)

Chaque aimant habitable `origin_res12` ($o_{12}$) est relié à son ancre parente `origin_res11` ($o_{11}$) par la table `origin_res12_to_res11_map.parquet` (étape `30`), qui fournit sa distance de décalage `d_orig_offset_m` et le sens de circulation `flow_direction` de son tronçon routier.

Avec les paramètres physiques de `config/ini/backprop_tt_edges_res12.ini` :
- Facteur de détour en sens unique : `oneway_detour_factor = 1.35` ;
- Vitesses d'approche locale : `offset_walk_speed_mps = 1.33` ($4{,}79\text{ km/h}$), `offset_bike_speed_mps = 4.50` ($16{,}20\text{ km/h}$), `offset_auto_speed_mps = 9.70` ($34{,}92\text{ km/h}$).

Pour chacun des trois modes routiers physiques $m \in \{\texttt{pedestrian}, \texttt{bicycle}, \texttt{auto}\}$, la CTE **`base_res12`** (`02_backprop_res12_edges.sql:28-43`) calcule l'allongement métrique local $\Delta d_{\text{local}}(o_{12}, t_{12}, m)$, le temps rétro-propagé $tt_{12}(o_{12}, t_{12}, m)$ et la distance réseau $d_{\text{net}, 12}(o_{12}, t_{12}, m)$ :

$$\alpha_{\text{oneway}}(o_{12}, m) = \begin{cases} 1.35 & \text{si } m \in \{\texttt{auto}, \texttt{bicycle}\} \text{ et } \texttt{flow\_direction}(o_{12}) \in \{\texttt{ONEWAY\_FWD}, \texttt{ONEWAY\_REV}\} \\ 1.00 & \text{si } m = \texttt{pedestrian} \text{ ou } \texttt{flow\_direction}(o_{12}) \notin \{\texttt{ONEWAY\_FWD}, \texttt{ONEWAY\_REV}\} \end{cases}$$

$$\Delta d_{\text{local}}(o_{12}, t_{12}, m) = d_{\text{orig\_offset\_m}}(o_{12}) \cdot \alpha_{\text{oneway}}(o_{12}, m) + \min\_d_{\text{tgt\_offset\_m}}(t_{11}, t_{12})$$

$$tt_{12}(o_{12}, t_{12}, m) = \min\!\left(32000,\; \max\!\left(0,\; tt_{11}(o_{11}, t_{11}, m) + \text{ROUND}\!\left(\frac{\Delta d_{\text{local}}(o_{12}, t_{12}, m)}{v_m}\right)\right)\right)$$

$$d_{\text{net}, 12}(o_{12}, t_{12}, m) = \max\!\Big(0,\; d_{\text{net}, 11}(o_{11}, t_{11}, m) + \text{ROUND}\big(\Delta d_{\text{local}}(o_{12}, t_{12}, m)\big)\Big)$$

- **Asymétrie physique Piéton vs Véhicule sur voie `ONEWAY`** :
  - Un piéton (`e.mode = 'pedestrian'`) emprunte le trottoir dans les deux sens ($\alpha_{\text{oneway}} = 1.00$) ;
  - En revanche, une voiture ou un cycliste soumis au sens unique ($\alpha_{\text{oneway}} = 1.35$) subit la pénalité de détour d'îlot sur son segment d'approche local.

---

## 3. Synthèse Vectorisée du Mode `transit` & Rôle Critique de `walk_max_s` vs `tc_max_s` (`01_prepare_backprop_targets.sql:85-95` & `02_backprop_res12_edges.sql:44-63`)

### 3.1. Le Chaînage Cinématique `Étape 35` $\to$ `Étape 37` entre `walk_max_s` et `tc_max_s`
L'endpoint matriciel `/sources_to_targets` de Valhalla supporte nativement `auto`, `bicycle` et `pedestrian`, mais pas le calcul matriciel multimodal GTFS massif ($N \times M$). Le moteur **GEO-ETL** synthétise donc le mode `transit` en SQL vectorisé à l'étape `37` grâce à un mécanisme précis de relais avec l'étape `35` :
1. **En étape `35` (`route_valhalla_sparse_res11`)** : toute cible ayant `tc_max_s > 0` (même si son budget piéton `walk_max_s` vaut `0`, comme `nms_n3_urban_core_hub`, `poi_government_office__town_hall` ou `poi_education__secondary_school`) est routée en mode `pedestrian` avec un plafond d'acceptation élargi à **`GREATEST(u.walk_max_s, u.tc_max_s)`** (`02_finalize_sparse_edges.sql:40, 70`). Cela garantit que la distance réseau exacte `network_dist_m` et le temps de marche directe sont disponibles dans `sparse_edges_res11.parquet` ;
2. **En étape `37` (`backprop_tt_edges_res12`)** :
   - La CTE **`base_res12`** (`02_backprop_res12_edges.sql:41-42`) applique le filtre strict **`WHERE (e.mode = 'pedestrian' AND t.walk_max_s > 0) OR (e.mode = 'bicycle' AND t.bike_max_s > 0) OR (e.mode = 'auto' AND t.auto_max_s > 0)`** : ainsi, une cible dont `walk_max_s = 0` et `tc_max_s = 1800` voit son arête `pedestrian` temporaire **automatiquement éteinte** dans `base_res12` !
   - Simultanément, la CTE **`transit_synth`** (lignes 44-63) consomme cette arête `e.mode = 'pedestrian'` pour toutes les cibles où **`t.tc_max_s > 0`** afin de générer l'arête `mode = 'transit'`.

### 3.2. Formule Exacte de Synthèse Multimodale `transit_synth`
La table préparatoire **`tmp_bp_origin_stop_access`** (`01_prepare_backprop_targets.sql:85-95`) pré-calcule pour chaque `origin_res11` le temps de marche minimal vers un arrêt de mode lourd en site propre (`min_tram_rail_walk_s` vers `stop_stib__stop_tram`, `stop_stib__stop_metro`, `stop_sncb__stop_rail`) et vers un arrêt de bus (`min_bus_walk_s` vers `stop_*__stop_bus`).

Avec `transit_wait_penalty_sec = 180 s` ($3\text{ min}$), `transit_tram_rail_speed_mps = 6.5 m/s` ($23{,}4\text{ km/h}$) et `transit_bus_speed_mps = 4.8 m/s` ($17{,}3\text{ km/h}$), le temps `transit` entre $o_{12}$ et $t_{12}$ est évalué par :

$$tt_{\text{walk}, 12}(o_{12}, t_{12}) = tt_{11}(o_{11}, t_{11}, \texttt{walk}) + \text{ROUND}\!\left(\frac{d_{\text{orig\_offset\_m}}(o_{12}) + \min\_d_{\text{tgt\_offset\_m}}(t_{11}, t_{12})}{1.33}\right)$$

$$tt_{\text{transit}}(o_{12}, t_{12}) = \min\!\left(32000,\; tt_{\text{walk}, 12}(o_{12}, t_{12}),\; tt_{\text{walk\_tram/rail}}(o_{12}) + 180 + \text{ROUND}\!\left(\frac{d_{\text{net}, 12}}{6.5}\right),\; tt_{\text{walk\_bus}}(o_{12}) + 180 + \text{ROUND}\!\left(\frac{d_{\text{net}, 12}}{4.8}\right)\right)$$

Prendre la borne inférieure avec $tt_{\text{walk}, 12}(o_{12}, t_{12})$ garantit l'invariant ergonomique fondamental du transport urbain : sur un trajet très court ($< 300\text{ m}$), où attendre un bus pendant $180\text{ s}$ serait plus long que de marcher directement jusqu'à la cible, le citoyen marche directement ($tt_{\text{transit}} \le tt_{\text{walk}}$).

---

## 4. Re-Classement K-NN Post-Rétropropagation par `(origin_res12, mode, quota_group_slug)` & Plafond `max_edge_tt_sec = 1800 s` (`[REG-VAL-07]`)

### 4.1. Pourquoi le Re-Classement K-NN au Grain `origin_res12` Est Indispensable (`02_backprop_res12_edges.sql:69-90`)
Deux aimants enfants $o_{12}^{(A)}$ et $o_{12}^{(B)}$ appartenant au même hexagone parent $o_{11}$ (ou à la même cellule `parent_res9` pour les arêtes macro) possèdent des décalages $d_{\text{orig\_offset\_m}}$ et des pénalités `ONEWAY` différents, et les cibles candidates possèdent des décalages de façade $d_{\text{tgt\_offset\_m}}$ différents. L'ordre des temps de parcours $tt_{12}$ vers les cibles d'un même `quota_group_slug` peut donc s'inverser au grain `Res 12` !

La CTE **`ranked_res12`** (`02_backprop_res12_edges.sql:69-83`) joint la table des quotas par groupe `tmp_bp_tuple_quotas` et recalcule le rang K-NN exact au grain de chaque aimant `origin_res12` :

```sql
ranked_res12 AS (
    SELECT
        a.origin_res12, a.target_res12, a.mode, a.travel_time_sec, a.network_dist_m,
        q.tuple_knn_quota,
        CASE
            WHEN a.mode = 'pedestrian' THEN q.walk_max_s
            WHEN a.mode = 'bicycle' THEN q.bike_max_s
            WHEN a.mode = 'transit' THEN q.tc_max_s
            ELSE q.auto_max_s
        END AS tuple_mode_max_s,
        ROW_NUMBER() OVER (
            PARTITION BY a.origin_res12, a.mode, q.quota_group_slug
            ORDER BY a.travel_time_sec ASC, a.network_dist_m ASC, a.target_res12 ASC
        )::INTEGER AS slug_rk
    FROM all_res12 a
    JOIN tmp_bp_tuple_quotas q
      ON a.target_res11 = q.target_res11 AND a.target_res12 = q.target_res12
    WHERE a.travel_time_sec <= {max_edge_tt_sec}
)
SELECT
    origin_res12, target_res12, mode,
    MIN(travel_time_sec)::SMALLINT AS travel_time_sec,
    MIN(network_dist_m)::INTEGER AS network_dist_m
FROM ranked_res12
WHERE travel_time_sec <= tuple_mode_max_s OR slug_rk <= tuple_knn_quota
GROUP BY origin_res12, target_res12, mode
ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC;
```

### 4.2. Métriques Réelles sur Bruxelles (`37_backprop_tt_edges_res12/reports/01_report_backprop_res12_and_modes.txt`)

| Mode (`res12_tt_edges.parquet`) | `Edges_Res11` (Amont `35+36`) | `Edges_Res12` (Sortie `37`) | `Amp_Factor_x` | `Uniq_Origins_Res12` | `Uniq_Targets_Res12` | `P10_TT_s` | `P50_TT_s` | `P90_TT_s` | `Max_TT_s` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`auto`** | `5,437,732` | **`15,863,449`** | **`2.92x`** | `266,526` | `11,179` | `70.0 s` | **`206.0 s`** | `486.0 s` | `1,535 s` |
| **`bicycle`** | `4,034,266` | **`10,737,388`** | **`2.66x`** | `266,702` | `7,219` | `124.0 s` | **`367.0 s`** | `954.0 s` | `1,800 s` |
| **`pedestrian`** | `4,060,010` | **`7,062,216`** | **`1.74x`** | `266,454` | `9,724` | `243.0 s` | **`642.0 s`** | `1,377.0 s` | `1,800 s` |
| **`transit`** | `4,060,010` | **`9,212,401`** | **`2.27x`** | `266,394` | `6,686` | `314.0 s` | **`681.0 s`** | `1,327.0 s` | `1,800 s` |
| **TOTAL (`5` colonnes)** | — | **`42,875,454` arêtes** | — | **`266,702`** | **`11,179`** | — | — | — | **`1,800 s`** |

- **Sonde d'unicité `PROBE_DUPLICATE_RES12_EDGES` (`Table 2`)** : **`duplicate_edges = 0 / total_edges = 42,875,454`** (`0.00%` de doublons sur la clé primaire composite `(origin_res12, target_res12, mode)`, statut **`OK`**).
