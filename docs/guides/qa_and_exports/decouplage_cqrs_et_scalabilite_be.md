# docs/guides/qa_and_exports/decouplage_cqrs_et_scalabilite_be.md

# Frontière Architecturale CQRS `[GLOBAL-ARC-34]` avec `geo-etl-qa` (FastAPI, DuckDB, MapLibre GL JS), Contrat de Schéma Consolidé `4`-DAG & Dimensionnement Flandre (`BE-VLG`) / Wallonie (`BE-WAL`) / Belgique (`BE`)

Ce guide appartient à la collection des **`29` guides techniques et métier (`docs/guides/{infra,theory,ssot_csv,pipeline_iso,qa_and_exports,devex_batch}/*.md`)** et documente la frontière de découplage **CQRS (*Command Query Responsibility Segregation*, `[GLOBAL-ARC-34]`)** entre le moteur batch **`geo-etl`** et l'application d'exploration visuelle **`geo-etl-qa`**, le contrat de schéma GeoParquet consolidé Multi-DAG (`4` DAGs / `29` étapes : `OVERTURE v3`, `INFRA v3`, `ISO v3`, `EXPORTS`), et le dimensionnement du passage à l'échelle de Bruxelles vers la Flandre (`BE-VLG`), la Wallonie (`BE-WAL`), la Belgique entière (`belgium`) et le corridor transfrontalier certifié **`benelux_fr_de`** (`[GLOBAL-ARC-34]`, `[GLOBAL-ARC-42]`, `[GLOBAL-ARC-43]`, `[GLOBAL-ARC-44]`, `[GLOBAL-ARC-48]`, `[GLOBAL-ARC-50]`, `[GLOBAL-CFG-2]`, `[REG-EXP-01]`, `[REG-EXP-04]`, `[TOOL-DEVEX-02]`, `[TOOL-DEVEX-05]`, `[REG-VAL-08]`, `[REG-VAL-11]`, `[REG-VAL-12]`).

---

## 1. Frontière Architecturale CQRS (`[GLOBAL-ARC-34]`) : `geo-etl` (*Command / OLAP Compute*) vs `geo-etl-qa` (*Query / Web-Mapping & Visual QA*)

### 1.1. Pourquoi `geo-etl` Est un Pur Moteur Batch *Zero-Server*
Conformément à la spécification **`[GLOBAL-ARC-34]`** (`docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_34.yaml`), le dépôt **`geo-etl`** est strictement dédié au calcul OLAP massif (*Command side*) :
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

## 2. Contrat de Schéma Consolidé `4`-DAG (`OVERTURE v3` / `INFRA v3` / `ISO v3` / `EXPORTS` -> `geo-etl-qa` & Datarade)

La table ci-dessous constitue le référentiel de transfert (**Handoff Contract CQRS**) entre `geo-etl`, `geo-etl-qa` et la distribution commerciale, aligné sur les **`4` DAGs / `29` étapes** (`OVERTURE` `9` + `INFRA` `9` + `ISO` `7` + `EXPORTS` `4`) : artefacts pré-calculés **`OVERTURE v3`** (`derived/{divisions,profiles,morphology,routing}/`, étapes `30/40/48/50/58/60`), artefacts **`INFRA v3`** (`h3_res6_v3`, étapes `10/40/45/50/55`), les **`7` étapes `ISO`** (`15, 21, 25, 31, 37, 38, 52` -> `10` fichiers Parquet dans `data/runs/iso/ISO_*/`, `0` appel HTTP Valhalla) et les **`4` étapes `EXPORTS`** (`10, 20, 30, 40` -> `data/runs/exports/EXP_*/`, détaillées dans `docs/guides/qa_and_exports/dag_exports_et_catalogue_datarade.md`).

> **Gouvernance `COMMERCIAL` vs `TEST_ONLY` (`[REG-EXP-01]` / `[REG-EXP-04]`)** : seule la baseline corridor certifiée **`benelux_fr_de`** (`14.97M` / `14 968 592` cellules H3 Res 12, `1 752 567 105` lignes, `9 189.057 MB`, `1 940.6 s`) est éligible au mode **`COMMERCIAL`** ; les emprises réduites (`brussels`, `uccle_churchill`) ainsi que la double sentinelle canonique **`brussels_ring2_res6`** (`82t`) + **`westhoek_rural_ring1_res6`** (`60t`) sont strictement réservées à la validation technique **`TEST_ONLY`** et interdites de certification commerciale.

| DAG & Étape (`<idx:02d>_<dag_id>`) | Fichier(s) Parquet Exposés (`data/in/overture/`, `data/infra/`, `data/runs/{iso,exports}/`) | Contrat YAML (`config/contracts/`) | Nb Cols | Clé Primaire / Tri Spatial Z-Order (`[GLOBAL-ARC-50]`) |
| :--- | :--- | :--- | :---: | :--- |
| **`OVERTURE 00..20`** | `raw_<theme>_<type>.parquet` (`10` schémas actifs Bronze) | `config/contracts/ingest_overture_transit/01..10_*.yaml` | `8` | `entity_id` (`OGC:CRS84`, validation `LIMIT 0`) |
| **`OVERTURE 30`** (`overture_build_division_store`) | `derived/divisions/division_L1..L5.parquet`, `country_envelopes.parquet`, `division_h3_res9_bridge.parquet` | `config/contracts/contract_overture_build_division_store.yaml` | `16` / `4` / `15` | `ORDER BY h3_cell ASC, hierarchy_level ASC, division_id ASC` (bridge `1NF`) |
| **`OVERTURE 40`** (`overture_profile_territory_rules`) | `derived/profiles/{address_profile_by_cell,address_unmatched_residuals,building_3d_calibration,poi_brand_catalog_full,poi_brand_chains,places_quality_calibration}.parquet` | `config/contracts/contract_overture_profile_territory_rules.yaml` | `16` / `7` / `12` / `13` / `9` / `11` | Z-Order `h3_cell` / profils streaming `<= 4GB` + `4` CSV dérivés |
| **`OVERTURE 48`** (`overture_build_road_network`) | `derived/morphology/{ov_road_topology_res12,ov_road_magnets_res12,ov_division_lookup,ov_highway_access_targets}.parquet` | `config/contracts/contract_overture_build_morphology_store.yaml` | `18` / `22` / `38` / `9` | `ORDER BY h3_res12 ASC` (`ov_road_magnets_res12`, `ov_division_lookup`) |
| **`OVERTURE 50`** (`overture_build_morphology_store`) | `derived/morphology/{ov_building_3d_bosa_res12,ov_super_magnet_features,ov_magnet_bosa_stats_res12,ov_magnet_nuisances_res12,ov_road_canopy_res9}.parquet` | `config/contracts/contract_overture_build_morphology_store.yaml` | `31` / `28` / `22` / `11` / `7` | `ORDER BY h3_res12 ASC` / `COALESCE(h3_res12, 0), entity_role, entity_id` |
| **`OVERTURE 58`** (`overture_build_habitable_origins`) | `derived/routing/{ov_origins_res11,ov_origin_res12_to_res11_map}.parquet` | `config/contracts/contract_overture_build_routing_targets.yaml` | `16` / `11` | `ORDER BY origin_res11 ASC` / `ORDER BY h3_res12 ASC` |
| **`OVERTURE 60`** (`overture_build_routing_targets`) | `derived/routing/{targets_0d_overture_res11,ov_targets_1d_line_res11,ov_targets_2d_single_street,ov_targets_2d_multi_street,ov_elected_nms_poles_res11,overture_n3_cell_masses_res9}.parquet` | `config/contracts/contract_overture_build_routing_targets.yaml` | `17` / `17` / `28` / `28` / `25` / `7` | `ORDER BY target_res11 ASC` / `ORDER BY target_node_id ASC` |
| **`INFRA 10`** (`infra_build_transit_baseline`) | `data/infra/transit_baseline/<gtfs_hash>/transit_{stop,route}_baseline.parquet` | `config/contracts/contract_infra_build_transit_baseline.yaml` | `8` / `8` | `GEOMETRY` `OGC:CRS84`, ZSTD `ROW_GROUP_SIZE=100000` |
| **`INFRA 40 / 45`** (`infra_build_{,transit_}isochrones*`) | `h3_res6_v3/{shared_isochrones,transit_isochrones}/*.parquet` | `config/contracts/contract_valhalla_isochrones_res9.yaml` | `5` / `6` | `ORDER BY mode ASC, origin_h3 ASC, target_cell ASC` |
| **`INFRA 50 / 55`** (`infra_build_routing_pillars`, `infra_build_transit_probes`) | `h3_res6_v3/{edges_res11_cache,macro_edges_res9_cache,transit_probes_res9_cache}/*.parquet` + `targets_0d_transit_res11`, `elected_nms_poles_infra_res11` | `config/contracts/contract_valhalla_cache.yaml`, `config/contracts/contract_infra_build_routing_pillars.yaml` | `5` / `5` / `6` / `17` / `25` | `ORDER BY origin_res11 ASC` / `ORDER BY parent_res9 ASC` |
| **`ISO 15`** (`15_enrich_gtfs_layer_res12`) | **`gtfs_magnet_features.parquet`**, **`gtfs_magnet_nuisances_res12.parquet`** (`2` Parquets) | `config/contracts/contract_enrich_gtfs_layer_res12.yaml` | **`26`** / **`11`** | `ORDER BY COALESCE(h3_res12, 0), entity_role, entity_id` / `ORDER BY h3_res12 ASC` |
| **`ISO 21`** (`21_build_daas_index_res12`) | **`super_magnet_index.parquet`** (`1` Parquet, `WKB` `EPSG:3035` + `'geo'`) | `config/contracts/contract_build_daas_index_res12.yaml` | **`63`** | **`ORDER BY h3_res12 ASC`** (`1:1` référentiel DaaS `63` cols) |
| **`ISO 25`** (`25_build_pyramid_poles_nms`) | **`magnet_pyramid_scores_res12.parquet`**, **`elected_nms_poles_res11.parquet`** (`2` Parquets) | `config/contracts/contract_build_pyramid_poles_nms.yaml` | **`19`** / **`25`** | **`ORDER BY h3_res12 ASC`** / **`ORDER BY target_res11 ASC, pole_stratum_slug ASC, pole_cell_h3 ASC`** |
| **`ISO 31`** (`31_prep_targets_0d_point`) | **`targets_0d_point_res11.parquet`** (`1` Parquet) | `config/contracts/contract_prep_targets_0d_point.yaml` | **`17`** | **`ORDER BY target_res11 ASC, tuple_slug ASC, entity_id ASC`** |
| **`ISO 37`** (`37_backprop_tt_edges_res12`) | **`res12_tt_edges.parquet`** (`1` Parquet, `0` HTTP) | `config/contracts/contract_backprop_tt_edges_res12.yaml` | **`5`** | **`ORDER BY origin_res12 ASC, target_res12 ASC, mode ASC`** |
| **`ISO 38`** (`38_compute_tt_matrix_res12`) | **`res12_tt_matrix.parquet`** (`1` Parquet, `0` HTTP) | `config/contracts/contract_compute_tt_matrix_res12.yaml` | **`75`** | **`ORDER BY h3_res12 ASC`** (`1:1` `75` KPIs de centralité) |
| **`ISO 52`** (`52_build_wide_feature_table_res12`) | **`wide_feature_bool_res12.parquet`**, **`wide_feature_count_res12.parquet`** (`2` Parquets, `0` HTTP) | `config/contracts/contract_build_wide_feature_table_res12.yaml` | **`578` / `581`** *(corridor)* | **`ORDER BY h3_res12 ASC`** (pyramide `h3_res6_v3`, `DEAD_ZERO_COL = 0`) |
| **`EXPORTS 10..20`** (`exp_build_canonical_packs`, `exp_build_rollups_and_gis`) | `10` packs canoniques Res 12 / `poles_hierarchy_ref` (`0` WKB) + `4` roll-ups Res 9/8 scalaires & GeoParquet `1.1.0` (`OGC:CRS84`) / GPKG / CSV.gz | `config/contracts/contract_exp_commercial_packs.yaml` | **`7`..`61`** / **`30`..`31`** | `ORDER BY h3_res12 ASC` / `pole_id ASC` / `h3_res{9,8} ASC` (Z-Order, chunking `2.5M` > `500 MB`) |
| **`EXPORTS 30..40`** (`exp_assemble_portal_kits_and_map`, `exp_validate_sandbox_and_publish`) | Kit plat Datarade `01..06`, portail HTML `5` niv., `50` SQL DuckDB, `15` SVGs + `42` mini-cartes -> `56 PNGs` & certification `geo-sandbox` 5 portes | `docs/guides/qa_and_exports/dag_exports_et_catalogue_datarade.md` | *Kit B2B* | Hardlinks zéro-copie, `artifact_role`, `sandbox_validation_report.json` (`CERTIFIED_COMMERCIAL` vs `BLOCKED_TEST_ONLY`) |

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

| Métrique Physique / Volumétrie Pipeline | **Bruxelles (`toi_brussels`)** *(Mesure Réelle `ISO_20261122T180658`, `TEST_ONLY`)* | **Flandre (`BE-VLG`)** *(Extrapolation Calibrée)* | **Wallonie (`BE-WAL`)** *(Extrapolation Calibrée)* | **Belgique Entière (`toi_belgium`)** *(Extrapolation Nationale `BE`)* | Loi d'Échelle & Mécanisme de Confinement sur `tuxedo2` (`4` profils `*_aggressive` par DAG) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Aimants Habités `h3_res12` (`1:1`)** | **`266,702`** | $\sim 1\,350\,000$ | $\sim 850\,000$ | **$\sim 2\,450\,000$** | Linéaire en longueur de voirie habitable ($\sim 9{,}2\times$ le halo bruxellois). |
| **Ancres Routières `ov_origins_res11` (`OVERTURE 58`)** | **`92,193`** (`2.89x`) | $\sim 465\,000$ (`2.9x`) | $\sim 300\,000$ (`2.8x`) | **$\sim 850\,000$** (`2.88x`) | Compression topologique `Res 12 -> Res 11` réduisant de $\sim 8{,}3\times$ l'espace matriciel. |
| **Blocs Actifs `h3_res8` (`INFRA 50`)** | **`859`** | $\sim 18\,500$ | $\sim 22\,000$ | **$\sim 41\,000$** | Les blocs ruraux contiennent peu d'origines (`10..30` `origin_res11` vs `107` à Bruxelles). |
| **Parents Régionalisés `parent_res9` (`INFRA 50/55`)** | **`4,904`** (`54.4x`) | $\sim 75\,000$ | $\sim 90\,000$ | **$\sim 170\,000$** | `1` seule ancre `origin_res11` routée par parent `Res 9` vers les `7` `macro_cat`. |
| **Cibles Mutualisées par Bloc `Res 8` (`Max = 50`)** | **`47.09` ancres/bloc** | $\sim 44$ ancres/bloc | $\sim 40$ ancres/bloc | **$\sim 42$ ancres/bloc** | **Invariant $O(1)$** : plafonné à $40 (+10) = 50$ ancres par `quota_group_slug` (`[REG-VAL-07]`). |
| **Isochrones Offline `valhalla_isochrones_res9`** | **`10.40 M` lignes (`7.57 MB`)** | $\sim 650\text{ MB}$ | $\sim 600\text{ MB}$ | **$\sim 1.31\text{ GB}$** (`~1 h 47 min` offline) | Pré-calcul unique par `graph_hash` (`make infra-activate stages="40" toi=belgium && make infra`, `[REG-VAL-12]`). |
| **Arêtes Rétro-Propagées `res12_tt_edges` (`37`)** | **`33,700,994`** (`111.19 MB`) | $\sim 170\text{ M}$ ($\sim 560\text{ MB}$) | $\sim 108\text{ M}$ ($\sim 355\text{ MB}$) | **$\sim 310\text{ M}$** ($\sim 1{,}0\text{ GB}$) | Stockage Parquet ZSTD (`5` cols numériques triées par `origin_res12 ASC`). |
| **Matrice de Centralité `res12_tt_matrix` (`38`)** | **`266,702 × 75`** ($\sim 38\text{ MB}$) | $\sim 1{,}35\text{ M} \times 75$ ($\sim 190\text{ MB}$) | $\sim 850\text{ k} \times 75$ ($\sim 120\text{ MB}$) | **$\sim 2{,}45\text{ M} \times 75$** ($\sim 350\text{ MB}$) | Pivot SQL *Zero-HTTP* en une passe `GROUP BY origin_res12`. |
| **Tables Larges `wide_feature_bool/count` (`52`)** | **`266,702 × 474/477`** (`3.75 s`) | $\sim 1{,}35\text{ M} \times 475$ | $\sim 850\text{ k} \times 475$ | **$\sim 2{,}45\text{ M} \times 475$** | Primaire `valhalla_isochrones_res9` (`K = ∞`), repli Z-Order `z_order_window_size = 25,000`. |
| **Durée Run Chaud `0-100` (Scénario C Hybride)** | **`~160 s`** (`160.26 s`) | `~8–10 min` | `~6–8 min` | **`~15–20 min`** | `0` requête HTTP sur `valhalla_cache` chaud (`[REG-VAL-11]`) + masque `Res 9` (`[REG-VAL-12]`). |
| **Empreinte RAM Master / Workers (`tuxedo2`)** | **Bornée (`< 18 GB` pic)** | Bornée (`< 36 GB` pic) | Bornée (`< 30 GB` pic) | **Bornée (`< 48 GB / 96 GB`)** | `4` profils dédiés `config/ini/global_dags.ini` : `overture_aggressive = 96GB` (`28c/16io`), `infra_aggressive = 44GB` (`16c/32io`), `iso_aggressive = 56GB` (`24c/16io`), `exports_aggressive = 44GB` (`16c/16io`) + `ROW_GROUP_SIZE = 100000` & `VIEW` Zero-RAM. |
