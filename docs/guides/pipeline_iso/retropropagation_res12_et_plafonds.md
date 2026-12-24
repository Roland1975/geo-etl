# docs/guides/pipeline_iso/retropropagation_res12_et_plafonds.md

# Étape `37` (`backprop_tt_edges_res12`) : Rétro-Propagation Vectorisée `Res 11 / Res 9 -> Res 12`, Pénalité `ONEWAY` Exclusivement `auto`, Synthèse `transit` & Re-Classement K-NN

Ce guide documente la mécanique mathématique et SQL de l'étape `37` (**`backprop_tt_edges_res12`**) au sein de la topologie **`4` DAGs / `29` étapes** (`OVERTURE`, `INFRA`, `ISO`, `EXPORTS`), exécutée à **`0` appel HTTP Valhalla** par `BackpropTtEdgesRes12Processor` (`core/logic_backprop_tt_edges_res12.py`) et les deux micro-SQL `core/sql/backprop_tt_edges_res12/01_prepare_backprop_targets.sql` et `02_backprop_res12_edges.sql` (`[REG-VAL-05]`, `[REG-VAL-06]`, `[REG-VAL-07]`, `[REG-VAL-08]`, `[REG-VAL-10]`, `[REG-VAL-12]`, `[GLOBAL-ARC-10]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`). La baseline commerciale certifiée est **`benelux_fr_de`** (`14.97M` / `14 968 592` cellules `H3 Res 12`, `2 682` tuiles `H3 Res 6`), validée en développement sur la double sentinelle canonique **`TEST_ONLY`** (**`brussels_ring2_res6`** `82t` + **`westhoek_rural_ring1_res6`** `60t`, ex. `ISO_20261223T225512` : `402 572` Res 12, **`44 963 987` arêtes `ISO 37`** en **`164.236 MB`**) ; le jalon Bruxelles `ISO_20261122T180658` ci-dessous sert de référence historique d'étalonnage **`TEST_ONLY`**.

---

## 1. Fusion Vectorisée des Arêtes Locales `Res 11` et Macro `Res 9` (`core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql`)

### 1.1. Construction du Graphe Unifié `tmp_bp_res11_edges` (`0` HTTP depuis `INFRA 50` `h3_res6_v3`)
En `ISO 37` (`backprop_tt_edges_res12`, `0` appel HTTP Valhalla), le moteur lit directement les partitions `h3_res6_v3` pré-compilées par **`INFRA 50` (`infra_build_routing_pillars`)** via `resolve_infra_v3_table_expr()` :
1. **`edges_res11_cache` (`INFRA 50`)** : arêtes locales $(o_{11}, t_{11}, m)$ routées au grain `Res 11` (référence historique Bruxelles : `8,905,909` arêtes post-`OM-C3`) ;
2. **`macro_edges_res9_cache` (`INFRA 50`)** : arêtes régionales $(p_9, t_{11}, m)$ routées depuis l'ancre représentative de chaque cellule parente `parent_res9` (référence historique Bruxelles : `205,699` arêtes).

La table temporaire **`tmp_bp_res11_edges`** (`02_backprop_res12_edges.sql`) projette chaque arête régionale de `parent_res9` sur toutes ses ancres enfants `o.origin_res11` (`JOIN tmp_bp_origins_r11 o ON o.parent_res9 = m.parent_res9`), l'unit par `UNION ALL` avec `edges_res11_cache`, et déduplique chaque triplet `(origin_res11, target_res11, mode)` en conservant le chemin le plus rapide (`MIN(travel_time_sec)`, `MIN(network_dist_m)`).

### 1.2. Offset Euclidien Pur en `OVERTURE 58` (`overture_build_habitable_origins`) & Projection des Cibles `target_res11 -> target_res12`
En amont, **`OVERTURE 58` (`overture_build_habitable_origins`, `core/sql/overture_build_habitable_origins/01_ov_habitable_origins.sql`)** calcule **`d_orig_offset_m`** dans **`derived/routing/ov_origin_res12_to_res11_map.parquet`** en **distance euclidienne pure (`1.0x`)** en projection métrique **`EPSG:3035`** (depuis **`OGC:CRS84`** avec `always_xy = true` `[GLOBAL-ARC-10]`), **sans pré-appliquer la pénalité `ONEWAY`** :
- Métriques de référence historiques sur Bruxelles : **`Median = 14.43 m`**, **`P90 = 21.19 m`**, **`Max = 54.14 m <= 80.0 m`** (**`0` alerte `PROBE_OFFSET_OVER_80M`**).

Pour que le graphe final `res12_tt_edges.parquet` soit intégralement indexé au grain atomique `Res 12` (`origin_res12 -> target_res12`), `tmp_bp_enriched_targets` (`01_prepare_backprop_targets.sql`) résout l'identifiant `target_res12` de chaque cible unifiée (`ISO 31` + `OVERTURE 60`) :

```sql
COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12
```

La table `tmp_bp_target_nodes` agrège ensuite par `(target_res11, target_res12)` le décalage minimal `min_d_tgt_offset_m = MIN(d_tgt_offset_m)` et les plafonds cinématiques maximaux `walk_max_s`, `bike_max_s`, `tc_max_s` et `auto_max_s` des tuples portés par ce nœud cible.

---

## 2. Équations Cinématiques de Rétro-Propagation `Res 11 -> Res 12` & Pénalité Directionnelle `ONEWAY` (`02_backprop_res12_edges.sql:32-38`)

Chaque aimant habitable `origin_res12` ($o_{12}$) est relié à son ancre parente `origin_res11` ($o_{11}$) par **`derived/routing/ov_origin_res12_to_res11_map.parquet`** (`OVERTURE 58`, coordonnées **`EPSG:3035`** / **`OGC:CRS84`**), qui fournit sa distance euclidienne pure `om.d_orig_offset_m` et le sens de circulation `om.flow_direction` de son tronçon routier.

Avec les paramètres physiques de `config/ini/iso_backprop_tt_edges_res12.ini` :
- Facteur de détour en sens unique : `oneway_detour_factor = 1.35` ;
- Vitesses d'approche locale : `offset_walk_speed_mps = 1.33` ($4{,}79\text{ km/h}$), `offset_bike_speed_mps = 4.50` ($16{,}20\text{ km/h}$), `offset_auto_speed_mps = 9.70` ($34{,}92\text{ km/h}$).

Pour chacun des trois modes routiers physiques $m \in \{\texttt{pedestrian}, \texttt{bicycle}, \texttt{auto}\}$, la CTE **`base_res12`** (`02_backprop_res12_edges.sql:32-38`) applique la pénalité `ONEWAY` **exclusivement à `e.mode = 'auto'`** (prédicat SQL exact : `e.mode = 'auto' AND COALESCE(om.flow_direction, 'TWOWAY') IN ('ONEWAY_FWD', 'ONEWAY_REV')`) et **uniquement sur `om.d_orig_offset_m`** (`1.0x` sur `pedestrian`, `bicycle`, `transit` ainsi que sur `t.min_tgt_offset_m`) :

$$\alpha_{\text{oneway}}(o_{12}, m) = \begin{cases} 1.35 & \text{si } m = \texttt{auto} \text{ et } \texttt{flow\_direction}(o_{12}) \in \{\texttt{ONEWAY\_FWD}, \texttt{ONEWAY\_REV}\} \\ 1.00 & \text{si } m \in \{\texttt{pedestrian}, \texttt{bicycle}, \texttt{transit}\} \text{ ou } \texttt{flow\_direction}(o_{12}) \notin \{\texttt{ONEWAY\_FWD}, \texttt{ONEWAY\_REV}\} \end{cases}$$

$$\Delta d_{\text{local}}(o_{12}, t_{12}, m) = d_{\text{orig\_offset\_m}}(o_{12}) \cdot \alpha_{\text{oneway}}(o_{12}, m) + \min\_d_{\text{tgt\_offset\_m}}(t_{11}, t_{12})$$

$$tt_{12}(o_{12}, t_{12}, m) = \min\!\left(32000,\; \max\!\left(0,\; tt_{11}(o_{11}, t_{11}, m) + \text{ROUND}\!\left(\frac{\Delta d_{\text{local}}(o_{12}, t_{12}, m)}{v_m}\right)\right)\right)$$

$$d_{\text{net}, 12}(o_{12}, t_{12}, m) = \max\!\Big(0,\; d_{\text{net}, 11}(o_{11}, t_{11}, m) + \text{ROUND}\big(\Delta d_{\text{local}}(o_{12}, t_{12}, m)\big)\Big)$$

- **Justification physique belge (SUL — Sens Unique Limité)** :
  - Un piéton (`pedestrian`) emprunte le trottoir dans les deux sens ($\alpha_{\text{oneway}} = 1.00$) ;
  - En Belgique (et massivement en Région bruxelloise), les voiries résidentielles à sens unique sont très majoritairement en **Sens Unique Limité (SUL)** autorisant les cyclistes à contresens : `bicycle` conserve donc $\alpha_{\text{oneway}} = 1.00$ sur le micro-offset d'approche locale ;
  - Seule l'automobile (`e.mode = 'auto'`) subit la pénalité de détour d'îlot $\alpha_{\text{oneway}} = 1.35$ sur `om.d_orig_offset_m`.

---

## 3. Synthèse Vectorisée du Mode `transit` Isolée (`enable_transit_synthesis = True`, Dédiée à Stage 38) & Rôle de `walk_max_s` vs `tc_max_s` (`[REG-VAL-05]`, `[REG-VAL-10]`)

### 3.1. Le Chaînage Cinématique `INFRA 50 (h3_res6_v3)` $\to$ `ISO 37 (0 HTTP)` et la Bascule `enable_transit_synthesis`
Dans Valhalla `3.5.1`, `service_limits.multimodal.max_matrix_location_pairs = 0` interdit le calcul matriciel multimodal massif via `/sources_to_targets` (`[REG-VAL-10]`). En `ISO 52`, le moteur consomme nativement la pyramide `transit_isochrones` (`INFRA 45`), tandis que la CTE `transit_synth` de `ISO 37` est isolée derrière la bascule INI **`backprop_tt_edges_res12.enable_transit_synthesis = True`** (`WHERE {enable_transit_synthesis_sql} AND ...` dans `02_backprop_res12_edges.sql`) afin de rester dédiée aux `75` KPIs continus de **`ISO 38`** (`tt1_*_transit_s`, `modal_tc_vs_auto_*`), à `WideTableQueryEngine` et au repli automatique de `ISO 52` :
1. **En `INFRA 50` (`infra_build_routing_pillars`, cache `h3_res6_v3` lu en `ISO 37`)** : toute cible ayant `tc_max_s > 0` (même si son budget piéton `walk_max_s` vaut `0`, comme `nms_n3_urban_core_hub`, `poi_government_office__town_hall` ou `poi_education__secondary_school`) est routée en mode `pedestrian` avec un plafond d'acceptation élargi à **`GREATEST(u.walk_max_s, u.tc_max_s)`** (`edges_res11_cache`). Cela garantit que la distance réseau exacte `network_dist_m` et le temps de marche directe sont disponibles en `ISO 37` à `0` HTTP ;
2. **En étape `37` (`backprop_tt_edges_res12`)** :
   - La CTE **`base_res12`** applique le filtre strict **`WHERE (e.mode = 'pedestrian' AND t.walk_max_s > 0) OR (e.mode = 'bicycle' AND t.bike_max_s > 0) OR (e.mode = 'auto' AND t.auto_max_s > 0)`** : une cible dont `walk_max_s = 0` et `tc_max_s = 1800` voit son arête `pedestrian` temporaire **automatiquement éteinte** dans `base_res12` ;
   - Simultanément, la CTE **`transit_synth`** consomme cette arête `e.mode = 'pedestrian'` pour toutes les cibles où **`t.tc_max_s > 0`** afin de générer l'arête `mode = 'transit'`.

### 3.2. Formule Exacte de Synthèse Multimodale `transit_synth`
La table préparatoire **`tmp_bp_origin_stop_access`** (`01_prepare_backprop_targets.sql`) pré-calcule pour chaque `origin_res11` le temps de marche minimal vers un arrêt de mode lourd en site propre (`min_tram_rail_walk_s` vers `stop_stib__stop_tram`, `stop_stib__stop_metro`, `stop_sncb__stop_rail`) et vers un arrêt de bus (`min_bus_walk_s` vers `stop_*__stop_bus`).

Avec `transit_wait_penalty_sec = 180 s` ($3\text{ min}$), `transit_tram_rail_speed_mps = 6.5 m/s` ($23{,}4\text{ km/h}$) et `transit_bus_speed_mps = 4.8 m/s` ($17{,}3\text{ km/h}$), le temps `transit` entre $o_{12}$ et $t_{12}$ est évalué par :

$$tt_{\text{walk}, 12}(o_{12}, t_{12}) = tt_{11}(o_{11}, t_{11}, \texttt{walk}) + \text{ROUND}\!\left(\frac{d_{\text{orig\_offset\_m}}(o_{12}) + \min\_d_{\text{tgt\_offset\_m}}(t_{11}, t_{12})}{1.33}\right)$$

$$tt_{\text{transit}}(o_{12}, t_{12}) = \min\!\left(32000,\; tt_{\text{walk}, 12}(o_{12}, t_{12}),\; tt_{\text{walk\_tram/rail}}(o_{12}) + 180 + \text{ROUND}\!\left(\frac{d_{\text{net}, 12}}{6.5}\right),\; tt_{\text{walk\_bus}}(o_{12}) + 180 + \text{ROUND}\!\left(\frac{d_{\text{net}, 12}}{4.8}\right)\right)$$

Prendre la borne inférieure avec $tt_{\text{walk}, 12}(o_{12}, t_{12})$ garantit l'invariant ergonomique fondamental du transport urbain ($tt_{\text{transit}} \le tt_{\text{walk}}$ sur les trajets très courts $< 300\text{ m}$). La bascule `enable_transit_synthesis = False` permet de désactiver cette synthèse en test ou lorsque seule la chaîne routière pure (`pedestrian`, `bicycle`, `auto`) est requise.

---

## 4. Re-Classement K-NN Post-Rétropropagation par `(origin_res12, mode, quota_group_slug)` & Plafond `max_edge_tt_sec = 1800 s` (`[REG-VAL-07]`)

### 4.1. Pourquoi le Re-Classement K-NN au Grain `origin_res12` Est Indispensable (`02_backprop_res12_edges.sql`)
Deux aimants enfants $o_{12}^{(A)}$ et $o_{12}^{(B)}$ appartenant au même hexagone parent $o_{11}$ (ou à la même cellule `parent_res9` pour les arêtes macro) possèdent des décalages $d_{\text{orig\_offset\_m}}$ et des pénalités `ONEWAY` (en mode `auto`) différents, et les cibles candidates possèdent des décalages de façade $d_{\text{tgt\_offset\_m}}$ différents. L'ordre des temps de parcours $tt_{12}$ vers les cibles d'un même `quota_group_slug` peut donc s'inverser au grain `Res 12`.

La CTE **`ranked_res12`** (`02_backprop_res12_edges.sql`) joint la table des quotas par groupe `tmp_bp_tuple_quotas` et recalcule le rang K-NN exact au grain de chaque aimant `origin_res12` :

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

### 4.2. Métriques de Référence Historique `TEST_ONLY` sur Bruxelles (`37_backprop_tt_edges_res12/reports/01_report_backprop_res12_and_modes.txt`)

| Mode (`res12_tt_edges.parquet`) | `Edges_Res12` (Sortie `37` Post-`OM-C3`) | `Edges_Res12` (Référence Lot 12) | Delta `OM-C3` |
| :--- | :---: | :---: | :---: |
| **`auto`** | **`10,893,368`** | `12,306,529` | `-1,413,161` (`-11.5%`) |
| **`bicycle`** | **`8,986,919`** | `9,864,646` | `-877,727` (`-8.9%`) |
| **`pedestrian`** | **`6,436,581`** | `6,869,991` | `-433,410` (`-6.3%`) |
| **`transit`** | **`7,384,126`** | `8,232,869` | `-848,743` (`-10.3%`) |
| **TOTAL (`5` colonnes)** | **`33,700,994` arêtes** | **`37,274,035` arêtes** | **`-3,573,041` (`-9.6%`)** |

- **Empreinte disque & performance** : `res12_tt_edges.parquet` = **`33,700,994` arêtes**, **`105.38 MB` pages** / **`111.19 MB` disque** (`ZSTD`, vs `117.88 MB` en Lot 12 et `124.73 MB` en Lot 11), durée totale Stage `37` : **`7.94 s`** (vs `8.91 s` en Lot 12).
- **Sonde d'unicité `PROBE_DUPLICATE_RES12_EDGES` (`Table 2`)** : **`duplicate_edges = 0 / 33,700,994`** (`0.00%` de doublons sur la clé primaire composite `(origin_res12, target_res12, mode)`, statut **`OK`**).
