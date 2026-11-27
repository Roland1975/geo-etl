# docs/guides/21_tables_larges_isochrones_sql.md

# Guide 21 — Étape `52` (`build_wide_feature_table_res12`) : Scénario C Hybride sur Masque Isochrone `Res 9` (`K = ∞`, Zéro Censure K-NN & Vrai `transit` GTFS), Pré-Agrégation Single/Multi-Cellules & `DEAD_ZERO_COL = 0`

Ce guide documente l'architecture **Scénario C Hybride (`OM-C3`)** de l'étape finale `52` (**`build_wide_feature_table_res12`**), gouvernée par `config/csv/wide_isochrone_tuples_cfg.csv`, `config/ini/iso_build_wide_feature_table_res12.ini` (`use_isochrones_res9_mask = True`), `core/logic_build_wide_feature_table_res12.py`, `core/mixins/build_wide_feature_table_res12/`, `core/utils/execution/exec_valhalla_isochrone_mask.py` et les cinq micro-SQL `core/sql/build_wide_feature_table_res12/01..05_*.sql` (`[REG-WIDE-01]`, `[REG-WIDE-02]`, `[REG-VAL-08]`, `[REG-VAL-10]`, `[REG-VAL-12]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-45]`, `[GLOBAL-ARC-49]`, `[GLOBAL-ARC-50]`).

---

## 1. Architecture Scénario C Hybride : Masque Isochrone Offline `H3 Res 9` (`K = ∞`) & Repli Sûr (`[REG-WIDE-01]`, `[REG-VAL-12]`)

### 1.1. Pourquoi la Bascule sur `valhalla_isochrones_res9.parquet` Élimine la Censure K-NN et les Inversions Modales
Dans l'architecture antérieure (reconstruction depuis `res12_tt_edges.parquet`), les comptages d'isochrones de Stage 52 subissaient trois biais structurels :
1. **Censure K-NN sur les équipements denses** : comme Stage 35 ne routait que $K + M$ cibles par bloc `h3_res8`, les comptages plafonnaient artificiellement (ex. `poi_hospital__hospital` figé à `max = 5`, `macro_cat_public_transit` plafonné à `46` sur `4,829` arrêts) ;
2. **Inversions modales (`a15 < w15`)** : sur des tuples denses comme `poi_food_and_beverage_store__grocery_store` (`max(a15) = 6 < max(w15) = 8`) ou `macro_cat_grocery`, la combinaison des quotas K-NN et de la couture diffuse `r11_pole_map` produisait moins d'entités atteintes en `15 min auto` qu'en `15 min pedestrian` ;
3. **Mode `transit` synthétique** : `res12_tt_edges.parquet` reposait sur la synthèse SQL `transit_synth` (vitesse moyenne fixe) et non sur les horaires GTFS réels de Valhalla `3.5.1`.

Depuis `OM-C2`/`OM-C3` (et orchestré de manière incrémentale par `INFRA 40` `infra_build_isochrones_res9` en `cache_layout = "h3_res6_v1"` depuis `v1.62`), le générateur offline `core/logic_infra_build_isochrones_res9.py` / `tools/build_valhalla_isochrones.py` pré-calcule une seule fois par `(tiles_hash, profile_id, h3_res6)` le masque plat ZSTD partitionné **`data/infra/valhalla_cache/<tiles_hash>/profiles/<profile_id>/valhalla_isochrones_res9/h3_res6=<hex>.parquet`** (lu avec `hive_partitioning=false` pour préserver les 5 colonnes strictes du contrat, `10,400,288` lignes sur `28` tuiles H3 Res 6 pour Bruxelles en `weekday_peak_0800`) :
- **`pedestrian`** (`origin_res = 9`, contours `[5, 10, 15]`) ;
- **`bicycle`** (`origin_res = 9`, contours `[5, 10, 15, 20]`) ;
- **`transit`** (`origin_res = 9`, contours `[15, 30, 45]` — vrais horaires GTFS Niveau 3 `STIB`/`TEC`/`De Lijn`/`SNCB`, ratio `transit/pedestrian = 14.19x`) ;
- **`auto`** (`origin_res = 8`, contours `[5, 10, 15]`).

### 1.2. Pré-Agrégation Single/Multi `target_res9` (`04_prepare_res9_targets.sql`) & Agrégation au Grain `origin_h3` (`05_res9_isochrone_reachability.sql`)
Pour évaluer le catalogue complet **sans censure K-NN (`K = ∞`)** et **sans jamais joindre les `266,702` aimants `Res 12` en SQL**, Stage 52 décompose le calcul en deux étapes vectorielles :
1. **Catalogue complet scindé en 2 tables compactes (`04_prepare_res9_targets.sql`)** :
   - Préserve intégralement l'hygiène souveraine Stage 31 (hôpitaux, mairies, supermarchés qualifiés), projette directement les entités diffuses `STRATUM_1..3` sur leur `h3_res9` physique (suppression de la distorsion `r11_pole_map`) et exclut strictement `is_nms_pole` de `macro_links` ;
   - **`tmp_wide12_res9_single_agg(target_res9, slug_idx, cnt_weight)`** : pré-agrège les entités mono-cellules (`n_r9 = 1`, ~96 % du catalogue) par simple `SUM(entity_weight)` ;
   - **`tmp_wide12_res9_multi_ent(target_res9, slug_idx, entity_idx, entity_weight)`** : isole les entités multi-cellules `target_res9` (`n_r9 > 1` : grands parcs 2D, campus, axes autoroutiers 1D) dédupliquées exactement par `MIN(min_contour_min)` par `(o_idx, slug_idx, entity_idx)` (**`DISTINCT_ENTITY_ID`**).
2. **Agrégation SQL au grain `origin_h3` puis projection NumPy (`05_res9_isochrone_reachability.sql` & `mixin_wide_res12_matrix.py`)** :
   - L'agrégation SQL ne traite que **`859` origines `Res 8`** en `auto` et **`4,904` origines `Res 9`** en `pedestrian`/`bicycle`/`transit` (`0 CROSS_PRODUCT`, `0 UNNEST`) ;
   - Les rares cellules de bordure absentes du masque reçoivent une auto-réflexivité via `tmp_wide12_iso_uncovered_origins` ;
   - La matrice compacte `orig_mat` `(num_orig, num_slugs)` est projetée sur les `266,702` aimants `Res 12` en une seule opération NumPy `orig_mat[spine_o_idx, j]` ;
   - **Pushdown `touched_h3_res6` & Contrat Fail-Fast ensembliste (`[GLOBAL-ARC-14] [REG-VAL-12]`)** : `resolve_isochrones_res9_mask_info()` ne charge que les partitions `touched_h3_res6` couvrant les origines du run (`read_parquet([...], hive_partitioning=false)`), en cohérence avec le preflight ensembliste exact `required_h3_res6 = p6(r8) U p6(r9)` de `infra_preflight_guard.py`. Tant que `use_isochrones_res9_mask = True`, toute partition manquante, mode actif absent ou couverture `< 50 %` des origines du TOI interrompt l'exécution en *Fail-Fast* (repli sur `_compute_mode_profile_matrices()` / `03_window_reachability.sql` exclusivement sur opt-out INI explicite `use_isochrones_res9_mask = False`).

---

## 2. Distinction Stricte entre Présence Locale (`has_<slug>` / `<slug>_local_count`) et Accessibilité Isochrone (`is_<slug>_<c>m_<mode>` / `<slug>_<c>m_<mode>_count`)

1. **Matrice Locale (`tmp_wide12_local_entities`, `02_reachable_counts.sql`)** :
   - Recense exclusivement les entités physiquement snappées sur l'aimant `h3_res12` (`super_magnet_features` avec `h3_res12 > 0` `[REG-WIDE-02]` + segment routier `road_<class>__<subclass>`), en préservant l'hygiène souveraine de l'étape `31`.
2. **Matrice Isochrone (`04_prepare_res9_targets.sql` + `05_res9_isochrone_reachability.sql`)** :
   - **Tuples individuels discrets (`STRATUM_0_DISCRETE_POLE`)** : comptage exact `K = ∞` de toutes les entités distinctes atteintes dans le masque `Res 9` ;
   - **Pôles pyramidaux (`NMS_POLE`)** : pôles élus atteints pondérés par `entity_weight = GREATEST(1, entity_count_in_ring3)` ;
   - **Groupes consolidés (`9` `macro_cat_*`)** : exclusion stricte `AND NOT de.is_nms_pole` + cumul réel non plafonné (`entity_weight = 1`) de toutes les entités physiques distinctes (`STRATUM_0..3`).

---

## 3. Garanties QA : Monotonie Mathématique, `DEAD_ZERO_COL = 0` (`[REG-WIDE-02]`) & Élimination des Inversions Modales

1. **Monotonie mathématique (`monotonicity_violations = 0`)** : les projections cumulatives `FILTER (WHERE min_c <= c_min)` garantissent par construction `count_5m <= count_10m <= count_15m <= count_20m <= count_30m` sur 100 % des aimants ;
2. **Élimination des colonnes mortes (`DEAD_ZERO_COL = 0 (none)`)** : `01_selected_tuples_and_spine.sql` filtre `s.local_cnt > 0`, `footprint_pct >= eff_min_pct` et éteint les modes hors périmètre (`NONE`) ;
3. **Cohérence modale sur Bruxelles** : la bascule sur `valhalla_isochrones_res9.parquet` supprime intégralement les inversions `a15 < w15` et les plafonnements K-NN artificiels sur `poi_food_and_beverage_store__grocery_store`, `poi_pharmacy_and_drug_store__pharmacy`, `poi_hospital__hospital`, `macro_cat_public_transit`, `macro_cat_grocery` et `macro_cat_education`, tout en injectant les temps de parcours `transit` GTFS natifs.
