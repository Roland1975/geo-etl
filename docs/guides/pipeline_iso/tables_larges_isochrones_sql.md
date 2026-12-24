# docs/guides/pipeline_iso/tables_larges_isochrones_sql.md

# Étape `52` (`build_wide_feature_table_res12`) : Pyramide Isochrone `h3_res6_v3` (`K = ∞`, Vrai `transit` GTFS), Décalage Radial Signé `EPSG:3035`, Pré-Agrégation Single/Multi & `5` Sondes Angles Morts HTML/SVG

Ce guide documente l'architecture de l'étape finale `52` (**`build_wide_feature_table_res12`**) au sein de la topologie **`4` DAGs / `29` étapes** (`OVERTURE` `9` [`00..60`] + `INFRA` `9` [`00..55`] + `ISO` `7` [`15, 21, 25, 31, 37, 38, 52`, **`0` HTTP Valhalla**] + `EXPORTS` `4` [`10..40`]). Elle est gouvernée par `config/csv/wide_isochrone_tuples_cfg.csv`, `config/csv/macro_feature_groups_cfg.csv`, `config/ini/iso_build_wide_feature_table_res12.ini` (`use_isochrones_res9_mask = True`), `core/logic_build_wide_feature_table_res12.py`, `core/mixins/build_wide_feature_table_res12/` (`WideRes12RadialOffsetMixin`, `WideRes12BlindSpotsMixin`, `WideRes12SvgReportMixin`, `WideRes12MatrixMixin`, `WideRes12TuplesMixin`), `core/utils/execution/exec_valhalla_isochrone_mask.py`, `core/utils/execution/exec_wide12_radial_borders.py` et les cinq micro-SQL `core/sql/build_wide_feature_table_res12/01..05_*.sql` (`[REG-WIDE-01]`, `[REG-WIDE-02]`, `[REG-VAL-08]`, `[REG-VAL-10]`, `[REG-VAL-12]`, `[GLOBAL-ARC-10]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`, `[GLOBAL-ARC-51]`).

- **Baseline corridor commerciale certifiée (`benelux_fr_de`, `COMMERCIAL`)** : **`14 968 592`** cellules `H3 Res 12` (`14.97M`), **`2 682`** tuiles `H3 Res 6`, **`578` / `581` colonnes** (`wide_feature_bool_res12` / `wide_feature_count_res12`), **`1 752 567 105` lignes** sur la capsule `ISO 15..52`, **`9 189.057 MB`** ZSTD en **`1 940.6 s`** ;
- **Double sentinelle canonique (`TEST_ONLY`, `[OPS-SENTINEL-ISO]`)** : **`brussels_ring2_res6`** (`82` tuiles `H3 Res 6`) + **`westhoek_rural_ring1_res6`** (`60` tuiles `H3 Res 6`, ex. `ISO_20261223T225512` : `402 572` Res 12) ; les métriques Bruxelles (`266,702` aimants) citées ci-dessous constituent une référence historique d'étalonnage `TEST_ONLY`.

---

## 1. Architecture Pyramide `h3_res6_v3` Offline (`K = ∞`) & Repli Sûr (`[REG-WIDE-01]`, `[REG-VAL-12]`)

### 1.1. Pourquoi la Bascule sur la Pyramide Isochrone `h3_res6_v3` Élimine la Censure K-NN et les Inversions Modales
Dans l'architecture antérieure (reconstruction depuis `res12_tt_edges.parquet`), les comptages d'isochrones de Stage 52 subissaient trois biais structurels :
1. **Censure K-NN sur les équipements denses** : comme `INFRA 50` (`infra_build_routing_pillars`) ne route que $K + M$ cibles par bloc `h3_res8`, les comptages plafonnaient artificiellement (ex. `poi_hospital__hospital` figé à `max = 5`, `macro_cat_public_transit` plafonné à `46` sur `4,829` arrêts) ;
2. **Inversions modales (`a15 < w15`)** : sur des tuples denses comme `poi_food_and_beverage_store__grocery_store` (`max(a15) = 6 < max(w15) = 8`) ou `macro_cat_grocery`, la combinaison des quotas K-NN et de la couture diffuse `r11_pole_map` produisait moins d'entités atteintes en `15 min auto` qu'en `15 min pedestrian` ;
3. **Mode `transit` synthétique** : `res12_tt_edges.parquet` reposait sur la synthèse SQL `transit_synth` (vitesse moyenne fixe) et non sur les horaires GTFS réels de Valhalla `3.5.1`.

Orchestré de manière incrémentale en layout **`h3_res6_v3`** par **`INFRA 40`** (`core/logic_infra_build_isochrones_res9.py` -> `shared_isochrones`, **`9` paliers OSM** découplés du GTFS) et **`INFRA 45`** (`core/logic_infra_build_transit_isochrones.py` -> `transit_isochrones`, **`2` paliers GTFS**), le générateur offline `tools/build_valhalla_isochrones.py` pré-calcule une seule fois par tuile `h3_res6` la pyramide **`valhalla_isochrones_pyramid`** (**`6` colonnes scalaires `1NF`** : `origin_h3`, `origin_res`, `target_h3`, `target_res`, `mode`, `min_contour_min`, triée `ORDER BY mode ASC, origin_res ASC, origin_h3 ASC, target_h3 ASC`) couvrant **`11` paliers `Res 10..7`** déclarés dans `config/csv/valhalla_routing_profiles_cfg.csv` et stockée sous :
- **`data/infra/valhalla_cache/{osm_bundle_id}__{osm_graph_hash}/shared_isochrones/`** (`INFRA 40`, `9` paliers OSM `pedestrian`, `bicycle`, `auto` en `Res 10..7`, lus avec `hive_partitioning=false`) ;
- **`data/infra/valhalla_cache/{osm_bundle_id}__{osm_graph_hash}/profiles/{profile_id}__{gtfs_bundle_hash}/transit_isochrones/`** (`INFRA 45`, `2` paliers `transit` GTFS Niveau 3 `STIB`/`TEC`/`De Lijn`/`SNCB` + opérateurs transfrontaliers, lus avec `hive_partitioning=false`).

### 1.2. Pré-Agrégation Single/Multi Multi-Résolutions (`04_prepare_res9_targets.sql`) & Agrégation au Grain `origin_h3` (`05_res9_isochrone_reachability.sql`)
Pour évaluer le catalogue complet **sans censure K-NN (`K = ∞`)** et **sans jamais joindre les `14 968 592` aimants `Res 12` de `benelux_fr_de` (ou `266,702` sur la référence historique `TEST_ONLY` Bruxelles) en SQL**, Stage 52 décompose le calcul en deux étapes vectorielles :
1. **Catalogue complet scindé en tables compactes multi-résolutions `target_res ∈ {10, 9, 8}` (`04_prepare_res9_targets.sql`)** :
   - Préserve intégralement l'hygiène souveraine `ISO 31` (hôpitaux, mairies, supermarchés qualifiés), projette directement les entités diffuses `STRATUM_1..3` sur leur cellule cible physique (`target_res ∈ {10, 9, 8}`, suppression de la distorsion `r11_pole_map`) et exclut strictement `is_nms_pole` de `macro_links` ;
   - **Mono-cellules (`tmp_wide12_res9_single_agg` / `tmp_wide12_tgt_single_r{10,9,8}`)** : pré-agrège les entités mono-cellules (~96 % du catalogue) par simple `SUM(entity_weight)` ;
   - **Multi-cellules (`tmp_wide12_res9_multi_ent`)** : isole les entités multi-cellules (grands parcs 2D, campus, axes autoroutiers 1D) dédupliquées exactement par `MIN(min_contour_min)` par `(o_idx, slug_idx, entity_idx)` (**`DISTINCT_ENTITY_ID`**).
2. **Agrégation SQL par palier `(mode, origin_res, target_res)` puis projection NumPy (`05_res9_isochrone_reachability.sql` & `core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py`)** :
   - L'agrégation SQL opère au grain `origin_h3` (`Res 10..7`) par lots disjoints `tier_origin_batch_size = 100000` (`0 CROSS_PRODUCT`, `0 UNNEST` `[GLOBAL-ARC-45]`) ;
   - Les rares cellules de bordure absentes du masque reçoivent une auto-réflexivité via `tmp_wide12_iso_uncovered_origins` ;
   - La matrice compacte `orig_mat` `(num_orig, num_slugs)` est projetée sur les aimants `Res 12` en une seule opération NumPy `orig_mat[inv_by_res[o_res], j] + border_deltas` ;
   - **Pushdown `touched_h3_res6` & Contrat Fail-Fast ensembliste (`[GLOBAL-ARC-14] [REG-VAL-12]`)** : `resolve_isochrones_res9_mask_info()` (`core/utils/execution/exec_valhalla_isochrone_mask.py`) ne charge que les partitions `touched_h3_res6` couvrant les origines du run (`read_parquet([...], hive_partitioning=false)`), en cohérence avec le preflight ensembliste exact de `core/utils/dag/infra_preflight_guard.py`. Tant que `use_isochrones_res9_mask = True`, toute partition manquante, mode actif absent ou couverture insuffisante interrompt l'exécution en *Fail-Fast* (repli sur `_compute_mode_profile_matrices()` / `03_window_reachability.sql` exclusivement sur opt-out INI explicite `use_isochrones_res9_mask = False`).

---

## 2. Distinction Stricte entre Présence Locale (`has_<slug>` / `<slug>_local_count`) et Accessibilité Isochrone (`is_<slug>_<c>m_<mode>` / `<slug>_<c>m_<mode>_count`)

1. **Matrice Locale (`tmp_wide12_local_entities`, `02_reachable_counts.sql`)** :
   - Recense exclusivement les entités physiquement snappées sur l'aimant `h3_res12` (`super_magnet_features` avec `h3_res12 > 0` `[REG-WIDE-02]` + segment routier `road_<class>__<subclass>`), en préservant l'hygiène souveraine de l'étape `ISO 31`.
2. **Matrice Isochrone (`04_prepare_res9_targets.sql` + `05_res9_isochrone_reachability.sql`)** :
   - **Tuples individuels discrets (`STRATUM_0_DISCRETE_POLE`)** : comptage exact `K = ∞` de toutes les entités distinctes atteintes dans la pyramide `h3_res6_v3` ;
   - **Pôles pyramidaux (`NMS_POLE`)** : pôles élus atteints pondérés par `entity_weight = GREATEST(1, entity_count_in_ring3)` ;
   - **Groupes consolidés (`9` `macro_cat_*`)** : exclusion stricte `AND NOT de.is_nms_pole` + cumul réel non plafonné (`entity_weight = 1`) de toutes les entités physiques distinctes (`STRATUM_0..3`).

---

## 3. Garanties QA : Monotonie Mathématique, `DEAD_ZERO_COL = 0` (`[REG-WIDE-02]`) & Élimination des Inversions Modales

1. **Monotonie mathématique (`monotonicity_violations = 0`)** : les projections cumulatives `FILTER (WHERE min_c <= c_min)` complétées par l'enveloppe monotone inter-paliers `np.maximum` garantissent par construction `count_5m <= count_10m <= count_15m <= count_20m <= count_30m` sur 100 % des aimants ;
2. **Élimination des colonnes mortes (`DEAD_ZERO_COL = 0 (none)`)** : `01_selected_tuples_and_spine.sql` filtre `COALESCE(h3_res12, 0) > 0`, `s.local_cnt > 0`, `footprint_pct >= eff_min_pct` et éteint les modes hors périmètre (`NONE`) ;
3. **Cohérence modale (`benelux_fr_de` & double sentinelle `TEST_ONLY`)** : la pyramide `h3_res6_v3` supprime intégralement les inversions `a15 < w15` et les plafonnements K-NN artificiels sur `poi_food_and_beverage_store__grocery_store`, `poi_pharmacy_and_drug_store__pharmacy`, `poi_hospital__hospital`, `macro_cat_public_transit`, `macro_cat_grocery` et `macro_cat_education`, tout en injectant les temps de parcours `transit` GTFS natifs.

---

## 4. Décalage Radial Signé Borné (`WideRes12RadialOffsetMixin`) & Streaming Frontière $O(1)$ RAM (`exec_wide12_radial_borders.py`) (`[REG-WIDE-01]`, `[REG-VAL-12]`)

Implémentée dans **`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_radial_offset.py`** (`WideRes12RadialOffsetMixin`) et son helper **`core/utils/execution/exec_wide12_radial_borders.py`**, la correction radiale signée élimine l'effet d'escalier aux coutures entre hexagones parents `origin_h3` sans jamais exploser la RAM :

1. **Pyramide `h3_res6_v3` & Coordonnées `EPSG:3035`** :
   - Consomme `valhalla_isochrones_pyramid` (`11` paliers `Res 10..7` sur `shared_isochrones` + `transit_isochrones`, `4` modes : `pedestrian`, `bicycle`, `transit`, `auto`) et matérialise sur `tmp_wide12_spine` les coordonnées métriques scalaires **`EPSG:3035`** (`x_3035`, `y_3035` via `ST_Transform(..., 'OGC:CRS84', '{metric_crs}', true)` `[GLOBAL-ARC-10]`).
2. **Interpolation Continue par `6` Secteurs Azimutaux (`05_res9_isochrone_reachability.sql`)** :
   - Découpe le voisinage de chaque origine en `6` secteurs hexagonaux `sector = FLOOR((ATAN2(dy, dx) + PI()) / (PI() / 3.0)) % 6` et effectue une interpolation encadrée dans $[t_{k-1}, t_k]$ avec seuil $\varepsilon_\lambda = 0.01$ lorsque $t_{k-1} > 0$, garantissant la **parité exacte à offset nul** avec le masque discret Valhalla et l'auto-réflexivité de la cellule d'origine (*self-cell*).
3. **Décomposition 3-Voies & Streaming Frontière $O(1)$ RAM (`core/utils/execution/exec_wide12_radial_borders.py`)** :
   - Partitionne chaque paire `(origin_h3, target)` en trois zones disjointes :
     - **Cœur certain** ($t_{\text{hat}} \le c_{\text{sec}} - \delta_{\max}$) : compté directement dans la matrice compacte `orig_mat` ;
     - **Anneau frontière streamé** ($|t_{\text{hat}} - c_{\text{sec}}| \le \delta_{\max}$) : produit en streaming $O(1)$ RAM via `export_tier_border_parquets()`, `finalize_tier_border_parquets()`, `query_tier_border_window_deltas()` et `compute_effective_radial_delta_max()` vers des Parquets ZSTD temporaires **`border_single_t{i}.parquet`** / **`border_multi_t{i}.parquet`** triés `origin_h3 ASC`. L'exécution est bornée par **`tier_origin_batch_size = 100000`** modulé par le diviseur de résolution **`{10: 1, 9: 1, 8: 6, 7: 10}`**, consommée par tranches **`border_window_size = 500000`** (distinct de `z_order_window_size = 25000` réservé au repli `res12_tt_edges`) avec **`persist_intermediate_borders = False`** en production (`0` surcoût disque résiduel) ;
     - **Extérieur certain** ($t_{\text{hat}} > c_{\text{sec}} + \delta_{\max}$) : élagué avant matérialisation.
4. **Correction Radiale Signée Bornée & Enveloppe Monotone `np.maximum`** :
   - Active exclusivement pour **`origin_res >= radial_offset_min_origin_res = 8`** (`Res 7` macro désactivé -> zéro bande frontière), plafonnée à **`radial_offset_max_delta_sec = 90.0 s`** (`max_delta = 90s`, clamp symétrique $dt \in [-\delta_{\max}, +\delta_{\max}]$) ;
   - Le décalage signé projette le vecteur d'excentrement $-\Delta\mathbf{p}\cdot\hat{\mathbf{u}} / v_{\text{eff}}$ avec clamp géométrique $r_{\text{res}} / 1.5\,r_{\text{res}}$ et pénalité directionnelle `oneway_detour_factor = 1.35` appliquée exclusivement en mode `auto` ;
   - En sortie de tranche (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py`), l'enveloppe monotone inter-paliers **`np.maximum`** (`R10 -> R9 -> R8 -> R7`) verrouille `0` violation de monotonie aux coutures entre résolutions.

---

## 5. Sondes Angles Morts (`WideRes12BlindSpotsMixin`) & Rapport Autonome HTML/SVG (`WideRes12SvgReportMixin`) (`[REG-WIDE-02]`)

### 5.1. Les `5` Sondes Angles Morts Non-Bloquantes (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_blind_spots.py`)
Exécutée inline en Stage 52 lorsque **`run_blind_spots_inline = True`** ou en différé via **`make capsule-audit`**, `WideRes12BlindSpotsMixin` exécute **`5` sondes DuckDB** non-bloquantes sur `wide_feature_{bool,count}_res12` et persiste **`reports/audit_wide_blind_spots.parquet`** (`6` colonnes : `probe_id`, `status`, `metric_key`, `metric_value`, `detail`, `recommended_action`) :
1. **`PROBE_SPATIAL_ORPHANS`** : contrôle la couverture spatiale sur grille métrique `1 km` **`EPSG:3035`** (`[GLOBAL-ARC-51]`), extrait les coordonnées de centroïdes via `ST_XMin`/`ST_YMin` sur `MULTIPOINT` (`[GLOBAL-ARC-10]`) et filtre l'éligibilité modale sur `walk_s_m`/`tc_s_m != '0:0'` afin d'exclure les cibles `auto`-only ;
2. **`PROBE_TERRITORY_STARVATION`** : résout les zones administratives et linguistiques en cascade `ov_division_lookup -> division_h3_res9_bridge -> UNKNOWN` par lots de **`200` colonnes**, applique le seuil statistique **`LOW_N < 100` cellules `h3_res12`** (micro-zones conservées en matrice mais exclues du déclenchement `WARN`), compare à la **médiane inter-zones dès `>= 3` zones** et alerte sur écart **`>= 25 pp`** ou **`UNKNOWN >= 1.0%`** ;
3. **`PROBE_MONOTONICITY_AND_BOOL_COUNT`** : évalue par lots de **`100` expressions SIMD** la monotonie croissante des comptages et booléens entre horizons ainsi que la parité stricte booléen/comptage (`(count > 0) == bool`) ;
4. **`PROBE_DEAD_HORIZON_PLATEAUS`** : inspecte les paires d'horizons adjacentes, les extrêmes et `15m -> 60m` pour détecter tout plateau figé **`>= 98%`** ;
5. **`PROBE_DEAD_TARGETS`** : exécute une anti-jointure scopée **`TOI + halo k=1`** via `tmp_bs_scope_r6` (PyArrow Zero-Copy, `0 UNNEST`) contre `res12_tt_edges`, en distinguant **`actionable_dead_total`** des bretelles non co-localisées **`structural_motorway_dead`** (garde **`>= 5.0%`**).

### 5.2. Génération Atomique du Rapport HTML/SVG Dark-Mode (`core/mixins/build_wide_feature_table_res12/mixin_wide_res12_svg_report.py`)
`WideRes12SvgReportMixin` rend et publie atomiquement (`os.replace`) **`reports/02_report_wide_feature_blind_spots.html`** (`0` URL externe, thème dark-mode autonome) articulé autour de **`3` panneaux SVG** et d'un mappage automatique vers les CSV SSOT :
1. **`#svg-probe-summary`** : tableau de bord synthétique des statuts (`OK` / `WARN`) et métriques clés des `5` sondes ;
2. **`#svg-language-heatmap`** : matrice thermique territoriale jusqu'à **`16` zones** avec étiquetage explicite **`[LOW_N]`** sur les micro-zones `< 100` cellules ;
3. **`#svg-spatial-map`** : carte vectorielle **`EPSG:3035`** superposant les contours administratifs du TOI avec les foyers *Spatial Orphans* et *Dead Targets*.
