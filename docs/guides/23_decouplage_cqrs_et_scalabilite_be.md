# docs/guides/23_decouplage_cqrs_et_scalabilite_be.md

# Guide 23 — Frontière Architecturale CQRS `[GLOBAL-ARC-34]` avec `geo-etl-qa` (FastAPI, DuckDB, MapLibre GL JS), Contrat de Schéma Consolidé Post-`OM-C3` & Dimensionnement Flandre (`BE-VLG`) / Wallonie (`BE-WAL`) / Belgique (`BE`)

Ce guide appartient à la collection des **`26` guides techniques et métier (`01..26`)** et documente la frontière de découplage **CQRS (*Command Query Responsibility Segregation*, `[GLOBAL-ARC-34]`)** entre le moteur batch **`geo-etl`** (`v1.62`) et l'application d'exploration visuelle **`geo-etl-qa`**, le contrat de schéma GeoParquet consolidé post-`OM-C3` (`Delta Contrat CQRS -> geo-etl-qa`), et le dimensionnement du passage à l'échelle de Bruxelles vers la Flandre (`BE-VLG`), la Wallonie (`BE-WAL`) et la Belgique entière (`toi_belgium`) avec le Scénario C Hybride (`valhalla_cache` + `valhalla_isochrones_res9.parquet`) (`[GLOBAL-ARC-34]`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`, `[GLOBAL-ARC-50]`, `[GLOBAL-CFG-2]`, `[TOOL-DEVEX-02]`, `[TOOL-DEVEX-05]`, `[REG-VAL-08]`, `[REG-VAL-11]`, `[REG-VAL-12]`).

---

## 1. Frontière Architecturale CQRS (`[GLOBAL-ARC-34]`) : `geo-etl` (*Command / OLAP Compute*) vs `geo-etl-qa` (*Query / Web-Mapping & Visual QA*)

### 1.1. Pourquoi `geo-etl` Est un Pur Moteur Batch *Zero-Server*
Conformément à la spécification **`[GLOBAL-ARC-34]`** (`docs/v1.62/yaml/specs/global_arc/GLOBAL_ARC_34.yaml`), le dépôt **`geo-etl`** est strictement dédié au calcul OLAP massif (*Command side*) :
- Il ne contient aucun serveur web applicatif, aucune base relationnelle transactionnelle PostgreSQL/PostGIS, ni aucun bundle JavaScript front-end ;
- Son unique responsabilité est de transformer les sources brutes (Overture Maps + GTFS multi-opérateurs + graphe routier Valhalla) en une **Time Capsule immuable et auto-contenue** sous `data/runs/iso/ISO_<timestamp>_<release>_<dataset>_<toi>/` (`[GLOBAL-ARC-4]`), accompagnée en interne de deux briques légères de requêtage et de débogage CLI :
  1. **`WideTableQueryEngine` (`core/logic_wide_query.py`)** : moteur analytique DuckDB/PyArrow en lecture seule exposant les primitives `query_by_isochrone()` et `query_by_polygon()` ;
  2. **`tools/qa_viewer.py` (`make view h3="<cell_id>"`, `[TOOL-DEVEX-02]`)** : utilitaire CLI en ligne de commande qui convertit à la volée une liste d'identifiants H3 en polygone GeoJSON (`h3_to_geojson`) pour inspection rapide sur `geojson.io`.

### 1.2. Architecture de l'Application Aval `geo-etl-qa` (FastAPI + DuckDB Read-Only + MapLibre GL JS / Deck.gl)
Le dépôt compagnon **`geo-etl-qa`** (*Query side*) monte directement le répertoire `data/runs/iso/ISO_*/` en **lecture seule** (`read_only = True`) sans aucune étape d'import ETL supplémentaire :
1. **Zéro base de données intermédiaire grâce au *Zone Map Data Skipping* $O(\log N)$ (`[GLOBAL-ARC-50]`)** :
   - Tous les fichiers GeoParquet produits par `geo-etl` étant physiquement triés par index spatial H3 (`ORDER BY h3_res12 ASC`, `ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`, `ORDER BY target_res11 ASC`) et découpés en `ROW_GROUP_SIZE = 100000` (`[GLOBAL-ARC-43]`), le serveur **FastAPI** de `geo-etl-qa` interroge directement les fichiers `.parquet` via une connexion **DuckDB in-memory** ;
   - Les *Zone Maps* (`min`/`max` int64 par Row Group) permettent d'extraire le profil complet d'un aimant `h3_res12` (`63` variables DaaS + `75` KPIs de centralité + `474` drapeaux booléens + `477` comptages d'isochrones) ou ses arêtes de routage en quelques millisecondes.
2. **Deux patrons de requêtes analytiques Zero-Copy (`core/logic_wide_query.py` : `query_by_isochrone()`, `query_by_polygon()`)** :
   - **Requête par isochrone dynamique (`query_by_isochrone`)** :
     ```sql
     SELECT w.*
     FROM {wide_table_expr} w
     JOIN (
         SELECT DISTINCT target_res12
         FROM {tt_edges_expr}
         WHERE origin_res12 = {origin_int}
           AND mode = '{mode}'
           AND travel_time_sec <= {max_sec}
     ) e ON w.h3_res12 = e.target_res12
     {where_sql}
     ORDER BY w.h3_res12 ASC
     ```
     Retourne instantanément sous forme de `pyarrow.Table` Zero-Copy tous les hexagones cibles atteignables en $C$ minutes selon le mode choisi et filtrés par une combinaison arbitraire de colonnes booléennes (`boolean_filters` validés contre l'expression régulière anti-injection `_SAFE_COL_RE = r"^[a-zA-Z_][a-zA-Z0-9_]*$"`).
   - **Requête par polygone ou BBOX (`query_by_polygon`)** : convertit une emprise WKT ou une BBOX `[min_lon, min_lat, max_lon, max_lat]` en liste d'index H3 via `_h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText(?)), 12)` et filtre `WHERE w.h3_res12 IN (...) ORDER BY w.h3_res12 ASC` pour alimenter les calques vectoriels `H3HexagonLayer` de **MapLibre GL JS / Deck.gl**.

---

## 2. Contrat de Schéma Consolidé Post-`OM-C3` (`Delta Contrat CQRS -> geo-etl-qa`)

La table ci-dessous constitue le référentiel de transfert (**Handoff Contract CQRS**) entre `geo-etl` (`v1.62`) et `geo-etl-qa`, récapitulant l'ensemble des livrables GeoParquet d'une Time Capsule `data/runs/iso/ISO_*/`, leur contrat YAML SSOT, leur nombre exact de colonnes, leur clé de tri Z-Order et leur volumétrie réelle sur le jalon Bruxelles post-`OM-C3` (`ISO_20261122T180658_2026-10-21.0_brussels_brussels`, `160.26 s` à chaud) :

| Étape DAG (`<idx:02d>_<dag_id>`) | Fichier GeoParquet Exposé à `geo-etl-qa` | Contrat YAML (`config/contracts/`) | Nb Cols | Clé Primaire / Tri Spatial Z-Order (`[GLOBAL-ARC-50]`) | Lignes Réelles Bruxelles (`ISO_20261122T180658`) |
| :--- | :--- | :--- | :---: | :--- | :---: |
| **`00_ingest_overture_transit`** | `01_addresses_address` .. `10_divisions_division_area.parquet` | `ingest_overture_transit/01..10_*.yaml` | `8` | `entity_id` (`OGC:CRS84`, `misc` `STRUCT`) | `10` thèmes/types bruts normalisés |
| **`10_build_entity_store`** | `<theme>_<type>.parquet` (`8` schémas actifs) | `contract_build_entity_store.yaml` | `9` | `entity_id` (`EPSG:3035`, `h3_index_res7..12`) | `8` tables maîtresses indexées H3 |
| **`11_build_entity_clipped_store`** | `<theme>_<type>.parquet` (`8` schémas actifs) | `contract_build_entity_clipped_store.yaml` | `10` | `(entity_id, h3_cell)` à `active_h3_resolution = 9` | Fragments physiques découpés sur `Res 9` |
| **`12_filter_entity_store`** | `<theme>_<type>.parquet` (`8` schémas actifs) | `contract_build_entity_store.yaml` | `9` | `entity_id` (dédupliqué `H3 Res 15` anti-stacking) | Entités qualifiées (`conf >= 0.70 / 0.50`) |
| **`30_overture_build_division_store`** (`OVERTURE`) | `derived/divisions/division_L1..L5.parquet`, `country_envelopes.parquet` | `contract_overture_build_division_store.yaml` | **`16`** / **`4`** | `division_id` / `country_iso2` (`MULTIPOLYGON` `EPSG:3035`) | `5` niveaux administratifs (`L1..L5`) + enveloppes pays |
| **`30_overture_build_division_store`** (`OVERTURE`) | **`derived/divisions/division_h3_res9_bridge.parquet`** | `contract_overture_build_division_store.yaml` | **`15`** | **`ORDER BY h3_cell ASC, hierarchy_level ASC, division_id ASC`** | Pont `1NF` plat `H3 Res 9 <-> L1..L5` |
| **`18_build_road_magnets_res12`** | **`road_topology_res12.parquet`** | `contract_build_road_magnets_res12.yaml` | **`18`** | `(h3_res12, road_id)` (`1:N` segments routiers) | **`330,743`** liens topologiques |
| **`18_build_road_magnets_res12`** | **`road_magnets_res12.parquet`** | `contract_build_road_magnets_res12.yaml` | **`22`** | **`ORDER BY h3_res12 ASC`** (`1:1` aimant routier) | **`266,702`** aimants habitables |
| **`18_build_road_magnets_res12`** | **`division_lookup.parquet`** | `contract_build_road_magnets_res12.yaml` | **`17`** | **`ORDER BY h3_res12 ASC`** (`1:1` lignée `L1..L5` 0D PIP) | **`266,702`** aimants rattachés `L1..L5` |
| **`18_build_road_magnets_res12`** | **`highway_access_targets.parquet`** | `contract_build_road_magnets_res12.yaml` | **`9`** | `target_id` (candidats bruts bretelles & artères) | **`14,748`** cibles routières brutes |
| **`19_snap_facade_entities_res12`** | **`super_magnet_features.parquet`** | `contract_snap_facade_entities_res12.yaml` | **`26`** | `(h3_res12, entity_role, entity_id)` (`1:M`, `0` si non-snappé) | Liens façade-aimant multi-rôles |
| **`19_snap_facade_entities_res12`** | **`magnet_bosa_stats_res12.parquet`** | `contract_snap_facade_entities_res12.yaml` | **`26`** | **`ORDER BY h3_res12 ASC`** (`1:1` statistiques BOSA & 3D) | **`266,702`** aimants |
| **`19_snap_facade_entities_res12`** | **`building_3d_bosa_res12.parquet`** | `contract_snap_facade_entities_res12.yaml` | **`31`** | `building_id` (`1:1` par bâtiment, verrou BOSA & étages 3D) | Emprises bâties 3D réconciliées |
| **`20_compute_local_nuisances_res12`** | **`magnet_nuisances_res12.parquet`** | `contract_compute_local_nuisances_res12.yaml` | **`14`** | **`ORDER BY h3_res12 ASC`** (`1:1` `10` distances halo `Res 8`) | **`266,702`** aimants |
| **`21_build_daas_index_res12`** | **`super_magnet_index.parquet`** | `contract_build_daas_index_res12.yaml` | **`63`** | **`ORDER BY h3_res12 ASC`** (`1:1` référentiel DaaS `63` cols) | **`266,702`** aimants |
| **`25_build_pyramid_poles_nms`** | **`magnet_pyramid_scores_res12.parquet`** | `contract_build_pyramid_poles_nms.yaml` | **`19`** | **`ORDER BY h3_res12 ASC`** (`1:1` scores `Ring-3` `raw/aff/loco`) | **`266,702`** aimants |
| **`25_build_pyramid_poles_nms`** | **`elected_nms_poles_res11.parquet`** | `contract_build_pyramid_poles_nms.yaml` | **`25`** | **`ORDER BY target_res11 ASC, pole_stratum_slug ASC, pole_cell_h3 ASC`** | **`316`** pôles NMS élus (`100%` rattachés) |
| **`30_prep_origins_res11`** | **`origins_res11.parquet`** | `contract_prep_origins_res11.yaml` | **`13`** | **`ORDER BY origin_res11 ASC`** (`1:1` ancre routière `Res 11`) | **`92,193`** ancres (`2.89x` compression) |
| **`30_prep_origins_res11`** | **`origin_res12_to_res11_map.parquet`** | `contract_prep_origins_res11.yaml` | **`8`** | **`ORDER BY h3_res12 ASC`** (`1:1` offset euclidien `d_orig_offset_m`) | **`266,702`** aimants (`Max = 54.14 m`) |
| **`31_prep_targets_0d_point`** | **`targets_0d_point_res11.parquet`** | `contract_prep_targets_0d_point.yaml` | **`17`** | **`ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC`** | **`7,836`** entités (`6,564` ancres `Res 11`) |
| **`32_prep_targets_1d_line`** | **`targets_1d_line_res11.parquet`** | `contract_prep_targets_1d_line.yaml` | **`17`** | **`ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC`** | **`5,367`** ancres `1D` (`0` fuite viaduc) |
| **`33_prep_targets_2d_single_street`** | **`targets_2d_single_street.parquet`** | `contract_prep_targets_2d_single_street.yaml` | **`27`** | **`ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC, anchor_res11 ASC`** | **`1,660`** entrées (`1,551` polygones) |
| **`34_prep_targets_2d_multi_street`** | **`targets_2d_multi_street.parquet`** | `contract_prep_targets_2d_multi_street.yaml` | **`27`** | **`ORDER BY target_node_id ASC, tuple_slug ASC, entity_id ASC, anchor_res11 ASC`** | **`4,856`** entrées (`1,359` polygones) |
| **`35_route_valhalla_sparse_res11`** | **`sparse_edges_res11.parquet`** | `contract_route_valhalla_sparse_res11.yaml` | **`6`** | **`ORDER BY origin_res11 ASC, target_res11 ASC, mode ASC`** | **`8,905,909`** arêtes locales (`3` modes, `32.07 MB`) |
| **`36_probe_regional_macro_routes`** | **`macro_edges_res9.parquet`** | `contract_probe_regional_macro_routes.yaml` | **`9`** | **`ORDER BY parent_res9 ASC, macro_cat ASC, target_res11 ASC, mode ASC`** | **`205,699`** arêtes régionales (`7` `macro_cat`) |
| **`36_probe_regional_macro_routes`** | **`transit_hub_probes_res9.parquet`** | `contract_probe_regional_macro_routes.yaml` | **`5`** | **`ORDER BY parent_res9 ASC`** (`1:1` par parent `Res 9`) | **`4,904`** parents `Res 9` sondés `/route` |
| **`37_backprop_tt_edges_res12`** | **`res12_tt_edges.parquet`** | `contract_backprop_tt_edges_res12.yaml` | **`5`** | **`ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`** | **`33,700,994`** arêtes `Res 12` (`4` modes, `111.19 MB`) |
| **`38_compute_tt_matrix_res12`** | **`res12_tt_matrix.parquet`** | `contract_compute_tt_matrix_res12.yaml` | **`75`** | **`ORDER BY h3_res12 ASC`** (`1:1` `75` KPIs de centralité) | **`266,702`** aimants (`0` violation d'ordre) |
| **`52_build_wide_feature_table_res12`** | **`wide_feature_bool_res12.parquet`** | `contract_build_wide_feature_table_res12.yaml` | **`474`** *(BRU)* | **`ORDER BY h3_res12 ASC`** (`K = ∞` via `valhalla_isochrones_res9`) | **`266,702`** aimants (`DEAD_ZERO_COL = 0`) |
| **`52_build_wide_feature_table_res12`** | **`wide_feature_count_res12.parquet`** | `contract_build_wide_feature_table_res12.yaml` | **`477`** *(BRU)* | **`ORDER BY h3_res12 ASC`** (`K = ∞` + vrai `transit` GTFS) | **`266,702`** aimants (`0` viol. monotonie, `4.53 MB` tot.) |

---

## 3. Scalabilité Régionale et Nationale : Dimensionnement Flandre (`BE-VLG`), Wallonie (`BE-WAL`) et Belgique Entière (`toi_belgium`)

### 3.1. Les 4 Invariants de Passage à l'Échelle Nationale Belge (`Lots 9A..9E`)
Le passage du TOI métropolitain `toi_brussels` (`[4.22, 50.70, 4.52, 50.93]`) aux TOIs provinciaux (`toi_leuven`, `toi_hainaut`, `toi_namur`, `toi_arlon`) et national (`toi_belgium = [2.40, 49.40, 6.55, 51.55]`, $30\,689\text{ km}^2$) dans `config/csv/perimeters_toi_cfg.csv` repose sur quatre garde-fous structurels :
1. **Garde-fou d'inclusion spatiale BBOX (`[GLOBAL-CFG-2]` / `[TOOL-DEVEX-05]`)** : lors de `make iso-activate`, `ToggleCliActionsMixin._resolve_and_validate_dataset_bounds()` (`tools/mixins/toggle_aliases/mixin_cli_actions.py`) vérifie mathématiquement que la BBOX du `dataset` couvre 100 % de la BBOX du `toi` ($\text{BBOX}_{\text{toi}} \subseteq \text{BBOX}_{\text{dataset}}$), levant immédiatement une `ValueError` taguée `[GLOBAL-CFG-2] [TOOL-DEVEX-05]` en cas de débordement ;
2. **Règles administratives et linguistiques régionalisées (`BE-BRU`, `BE-VLG`, `BE-WAL`)** :
   - `config/csv/division_levels_cfg.csv` réconcilie sans trou le niveau `L5_neighborhood` sur les 3 régions belges : quartiers Monitoring en Région bruxelloise (`BE-BRU`), *deelgemeenten* en Flandre (`BE-VLG`, avec repli tampon `point_fallback_buffer_m = 200.0 m`) et sections / anciennes communes d'avant la fusion de 1977 en Wallonie (`BE-WAL`, `point_fallback_buffer_m = 250.0 m`) ;
   - Normalisation lexicale bilingue FR/NL (`street_prefixes_fr_nl`, `street_suffixes_nl`) et dictionnaire d'enseignes pan-belge (`brands_affluence_cfg.csv` incluant `Albert Heijn`, `Jumbo`, `Kruidvat`, `Colruyt`, `Delhaize`, `Cora`, `Intermarché`).
3. **Adaptation automatique Urbain/Rural de la pyramide NMS (`URBAN_ABS` vs `RURAL_REL_RES8`, `[REG-VAL-08]`)** :
   - En Flandre rurale (Westhoek, Limbourg) et en Wallonie rurale (Ardenne, Famenne, Condroz, Botte du Hainaut), la densité de voirie par bloc `h3_res8` passe sous `rural_max_origins_res8 = 60` (`is_rural_block = TRUE`) ;
   - Le régime relatif `RURAL_REL_RES8` ($\ge 2.0\times$ la moyenne du bloc normalisée par l'habitat + plancher `tau_abs_floor`) élit automatiquement la place du village, la gare locale ou le bourg commercial sans exiger le seuil absolu bruxellois `tau_med_urban`.
4. **Complexité linéaire $O(N_{\text{blocks}})$ et Scénario C Hybride (`valhalla_cache` + `valhalla_isochrones_res9.parquet`)** :
   - Grâce à la mutualisation K-NN par `(block_res8, quota_group_slug)` ($\le 50$ ancres cibles par bloc `h3_res8`), au cache incrémental Parquet (`[REG-VAL-11]`) et aux isochrones offline `Res 9` (`[REG-VAL-12]`), le temps d'exécution chaud de Bruxelles tombe à **`~160 s`** (et `~15–20 min` projeté sur la Belgique entière après pré-calcul offline `make infra-activate stages="40" toi=belgium && make infra`).

### 3.2. Table de Dimensionnement Extrapolée : Bruxelles (`BE-BRU`) $\to$ Flandre (`BE-VLG`) $\to$ Wallonie (`BE-WAL`) $\to$ Belgique Entière (`BE`)

| Métrique Physique / Volumétrie Pipeline | **Bruxelles (`toi_brussels`)** *(Mesure Réelle `ISO_20261122T180658`)* | **Flandre (`BE-VLG`)** *(Extrapolation Calibrée)* | **Wallonie (`BE-WAL`)** *(Extrapolation Calibrée)* | **Belgique Entière (`toi_belgium`)** *(Extrapolation Nationale `BE`)* | Loi d'Échelle & Mécanisme de Confinement sur `tuxedo2` (`very_aggressive`) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Aimants Habités `h3_res12` (`1:1`)** | **`266,702`** | $\sim 1\,350\,000$ | $\sim 850\,000$ | **$\sim 2\,450\,000$** | Linéaire en longueur de voirie habitable ($\sim 9{,}2\times$ le halo bruxellois). |
| **Ancres Routières `origins_res11` (Étape `30`)** | **`92,193`** (`2.89x`) | $\sim 465\,000$ (`2.9x`) | $\sim 300\,000$ (`2.8x`) | **$\sim 850\,000$** (`2.88x`) | Compression topologique `Res 12 -> Res 11` réduisant de $\sim 8{,}3\times$ l'espace matriciel. |
| **Blocs Actifs `h3_res8` (Étape `35`)** | **`859`** | $\sim 18\,500$ | $\sim 22\,000$ | **$\sim 41\,000$** | Les blocs ruraux contiennent peu d'origines (`10..30` `origin_res11` vs `107` à Bruxelles). |
| **Parents Régionalisés `parent_res9` (Étape `36`)** | **`4,904`** (`54.4x`) | $\sim 75\,000$ | $\sim 90\,000$ | **$\sim 170\,000$** | `1` seule ancre `origin_res11` routée par parent `Res 9` vers les `7` `macro_cat`. |
| **Cibles Mutualisées par Bloc `Res 8` (`Max = 50`)** | **`47.09` ancres/bloc** | $\sim 44$ ancres/bloc | $\sim 40$ ancres/bloc | **$\sim 42$ ancres/bloc** | **Invariant $O(1)$** : plafonné à $40 (+10) = 50$ ancres par `quota_group_slug` (`[REG-VAL-07]`). |
| **Isochrones Offline `valhalla_isochrones_res9`** | **`10.40 M` lignes (`7.57 MB`)** | $\sim 650\text{ MB}$ | $\sim 600\text{ MB}$ | **$\sim 1.31\text{ GB}$** (`~1 h 47 min` offline) | Pré-calcul unique par `graph_hash` (`make infra-activate stages="40" toi=belgium && make infra`, `[REG-VAL-12]`). |
| **Arêtes Rétro-Propagées `res12_tt_edges` (`37`)** | **`33,700,994`** (`111.19 MB`) | $\sim 170\text{ M}$ ($\sim 560\text{ MB}$) | $\sim 108\text{ M}$ ($\sim 355\text{ MB}$) | **$\sim 310\text{ M}$** ($\sim 1{,}0\text{ GB}$) | Stockage Parquet ZSTD (`5` cols numériques triées par `origin_res12 ASC`). |
| **Matrice de Centralité `res12_tt_matrix` (`38`)** | **`266,702 × 75`** ($\sim 38\text{ MB}$) | $\sim 1{,}35\text{ M} \times 75$ ($\sim 190\text{ MB}$) | $\sim 850\text{ k} \times 75$ ($\sim 120\text{ MB}$) | **$\sim 2{,}45\text{ M} \times 75$** ($\sim 350\text{ MB}$) | Pivot SQL *Zero-HTTP* en une passe `GROUP BY origin_res12`. |
| **Tables Larges `wide_feature_bool/count` (`52`)** | **`266,702 × 474/477`** (`3.75 s`) | $\sim 1{,}35\text{ M} \times 475$ | $\sim 850\text{ k} \times 475$ | **$\sim 2{,}45\text{ M} \times 475$** | Primaire `valhalla_isochrones_res9` (`K = ∞`), repli Z-Order `z_order_window_size = 25,000`. |
| **Durée Run Chaud `0-100` (Scénario C Hybride)** | **`~160 s`** (`160.26 s`) | `~8–10 min` | `~6–8 min` | **`~15–20 min`** | `0` requête HTTP sur `valhalla_cache` chaud (`[REG-VAL-11]`) + masque `Res 9` (`[REG-VAL-12]`). |
| **Empreinte RAM Master / Workers (`tuxedo2`)** | **Bornée (`< 18 GB` pic)** | Bornée (`< 36 GB` pic) | Bornée (`< 30 GB` pic) | **Bornée (`< 48 GB / 96 GB`)** | Profil `very_aggressive` : `30` workers `spawn` $\times$ `3 GB`, `ROW_GROUP_SIZE = 100000` + `VIEW` Zero-RAM. |
