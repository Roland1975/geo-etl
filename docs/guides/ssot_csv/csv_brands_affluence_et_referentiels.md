# docs/guides/ssot_csv/csv_brands_affluence_et_referentiels.md

# Anatomie Exhaustive de `config/csv/brands_affluence_cfg.csv` (`269` Motifs, `12` Cols) & Inventaire des Référentiels CSV Auxiliaires

Ce guide documente le référentiel commercial et lexical multi-pays **`config/csv/brands_affluence_cfg.csv`** (**`269` motifs $\times$ `12` colonnes**, incluant `country_iso2`, `brand_kind` à `7` valeurs fermées et la colonne `fallback_category` gouvernée par `fk_traceability_cols` dans `config/audit_rules.yaml`) — qui gouverne en `OVERTURE 40` (`overture_profile_territory_rules`), `OVERTURE 50` (`overture_build_morphology_store`), `OVERTURE 60` (`overture_build_routing_targets`), `ISO 21` (`build_daas_index_res12`) et `ISO 25` (`build_pyramid_poles_nms`) le profilage des chaînes, le sauvetage sémantique des POIs sans catégorie, la double garde `brand_kind` Dual-Gate, le scoring socio-économique `affluence_brand_score` et le découplage entre standing de prix (`affluence_score`) et puissance d'attraction gravitaire (`gravity_weight`) — puis dresse l'inventaire anatomique des **`5` référentiels CSV auxiliaires** (`ingest_overture_transit_cfg.csv`, `filter_entity_store_cfg.csv`, `division_levels_cfg.csv`, `facade_snapping_cfg.csv`, `daas_variables_cfg.csv`) au sein des **`28` CSV SSOT** (`config/csv/*_cfg.csv`) du dépôt (`[REG-SUPER-01]`, `[REG-SUPER-02]`, `[REG-FLT-SEM-01]`, `[REG-PLC-QUAL-01]`, `[REG-VAL-08]`, `[GLOBAL-ARC-30]`).

---

## 1. Identité & Règles Métier de `brands_affluence_cfg.csv`

### 1.1. Fiche d'Identité SSOT
- **Chemin SSOT** : `config/csv/brands_affluence_cfg.csv`.
- **Dimensions physiques** : `296` lignes physiques = `1` ligne d'en-tête (`# config/csv/brands_affluence_cfg.csv`) + `25` lignes de dictionnaire documentaire `# [BUSINESS RULES & ENUMS DICTIONARY]` + `1` ligne d'en-tête CSV + **`269` lignes de données** $\times$ **`12` colonnes** (`col[0]` à `col[11]` : `brand_pattern, country_iso2, affluence_tier, affluence_score, gravity_weight, brand_kind, fallback_basic_category, fallback_category, requires_brand_or_exact, enabled, contract_ref, code_entrypoint`).
- **Clé primaire (`col[0]`)** : `brand_pattern` (`269` clés uniques en minuscules multi-pays `*:136`, `BE:48`, `DE:37`, `FR:18`, `NL:18`, `LU:12`, incluant la sentinelle `*` en L28 et `29` motifs courts à `requires_brand_or_exact = true`).
- **Clés `.ini` associées** :
  1. `overture_build_routing_targets.brands_affluence_cfg_csv` (`config/ini/overture_build_routing_targets.ini`) ;
  2. `build_daas_index_res12.brands_affluence_cfg_csv` (`config/ini/iso_build_daas_index_res12.ini`) ;
  3. `build_pyramid_poles_nms.brands_affluence_cfg_csv` (`config/ini/iso_build_pyramid_poles_nms.ini`).
- **Étapes Multi-DAG consommatrices (`OVERTURE 40/50/60`, `ISO 21/25`)** :
  1. **`OVERTURE 40` (`overture_profile_territory_rules`)** — `core/sql/overture_profile_territory_rules/03_poi_chains_and_quality.sql` : produit `poi_brand_catalog_full` (`13` cols, `0 HAVING`), `poi_brand_chains` (`9` cols) et `poi_brand_chains_review.csv` (`is_in_brands_cfg`) ;
  2. **`OVERTURE 50` (`overture_build_morphology_store`)** — `core/logic_overture_build_morphology_store.py` & `core/sql/overture_build_morphology_store/02a_ov_snapping_and_3d.sql` : sauvetage sémantique des POIs nommés (`has_name = true`) à catégorie nulle et snapping de façades (`ov_super_magnet_features`) ;
  3. **`ISO 21` (`build_daas_index_res12`)** — `DaasIndexVariablesMixin.get_brands_affluence_cfg()` (`core/mixins/build_daas_index_res12/mixin_daas_index_variables.py`) & `core/sql/build_daas_index_res12/02_socio_and_super_magnet_index.sql` : classification Dual-Gate `brand_kind` (`7` valeurs fermées dans `VALID_BRAND_KINDS` de `core/utils/execution/exec_overture_locks.py`), calcul d'`independent_poi_ratio`, `affluence_brand_score` (`H3_RES10_RING3`) et `local_gradient_k3` (`H3_RES9_RING3`) dans `super_magnet_index.parquet` ;
  4. **`ISO 25` (`build_pyramid_poles_nms`)** & **`OVERTURE 60` (`overture_build_routing_targets`)** — `core/sql/build_pyramid_poles_nms/01_local_masses_and_ring3_scores.sql` : pondération `w_aff`, `w_loco` (bonus locomotive `1.15` si `occ >= 20`, plafond `<= 0.20` non-commercial `UTILITY_BRAND_EXCL_RX`) pour l'élection NMS.
- **Gouvernance FK & Sentinelles (`[GLOBAL-ARC-30]`)** :
  - `fallback_category` (`col[7]`) est déclarée dans `csv_sovereignty.fk_traceability_cols` (`_FK_TRACEABILITY_COLS` dans `config/audit_rules.yaml`) et auditée par `mixin_csv_sovereignty_auditor.py` via la **FK composite `(fallback_basic_category, fallback_category) -> routing_tuples_cfg.(primary_cat, secondary_cat)`** (pour toute ligne hors `(NONE, NONE)`), plus symétrie stricte `(fallback_basic_category == 'NONE') == (fallback_category == 'NONE')` ;
  - Seules les `4` sentinelles canoniques **`NONE`**, **`*`**, **`INHERIT`** et **`ALL_DAY`** sont autorisées ; les sentinelles legacy (motifs angle-bracket de défaut, `DEFAULT`, OFF) sont strictement **interdites** par `mixin_csv_sovereignty_auditor.py`.

### 1.2. Théorie Approfondie du Découplage entre Standing Socio-Économique (`affluence_score`) et Locomotive Gravitaire (`gravity_weight`) (`[REG-SUPER-01]`, `[REG-SUPER-02]`)
Un modèle géomarketing naïf qui utiliserait un score unique pour mesurer simultanément le **standing socio-économique d'un quartier** et sa **centralité fonctionnelle de flux commercial** commettrait une erreur méthodologique majeure :
1. **Axe 1 — Le Standing Socio-Économique (`affluence_tier` $\in \{\texttt{premium}, \texttt{neutral}, \texttt{discount}\}$, `affluence_score` $\in \{85.0, 50.0, 20.0\}$)** :
   - Sur cet axe (qui pilote `affluence_brand_score` et `local_gradient_k3` dans `super_magnet_index.parquet`, ainsi que le poids $w_{\text{aff}} = \text{brand\_score} / 50.0 \in \{1.70, 1.00, 0.40\}$ dans `score_n1_retail_aff`, `score_n2_commercial_aff`, `score_n3_core_aff`), la présence d'enseignes hard-discount (`aldi`, `lidl`, `colruyt`, `action`, `zeeman`, `wibra`, `kruidvat`, `penny`, `netto`, `tedi`), de chaînes de fast-food (`mcdonald`, `quick`, `kfc`, `otacos`) ou de salles de paris (`ladbrokes`, `circus`) signale un positionnement prix populaire (`affluence_score = 20.0`, tirant la moyenne locale sous la référence neutre $50.0$).
   - À l'inverse, la concentration d'épiceries fines, chocolatiers, supermarchés bio et enseignes de mode ou banque privée (`delitraiteur`, `rob`, `marcolini`, `bio-planet`, `färm`, `delhaize`, `albert heijn`, `rewe`, `edeka`, `monoprix`, `zara`, `sandro`, `maje`, `aspria`, `degroof`) caractérise un tissu à haut pouvoir d'achat (`affluence_score = 85.0`, tirant la moyenne locale vers $85.0$ et $w_{\text{aff}}$ à $1.70$).
2. **Axe 2 — La Puissance de Locomotive Gravitaire (`gravity_weight` $= w_{\text{loco}} \in \{1.70, 1.40, 1.00, 0.20\}$)** :
   - En urbanisme commercial, **un supermarché Colruyt, Aldi, Lidl, E.Leclerc, Jumbo, DM ou Rossmann, une droguerie Kruidvat/Medi-Market, un magasin Action, H&M, C&A, Decathlon, Brico, Obi ou IKEA est une locomotive commerciale majeure** qui draine des milliers de visiteurs quotidiens et structure le pôle commercial de tout un quartier ou bourg rural !
   - C'est pourquoi `brands_affluence_cfg.csv` introduit la colonne dédiée **`gravity_weight` (`col[4]`)** couplée à **`brand_kind` (`col[5]`)**, et `02_nms_election_and_origin_attach.sql` exécute l'élection NMS exclusivement sur **`r3_score_loco`** (calculé à partir de $w_{\text{loco}} = \text{gravity\_weight}$).

#### Matrice Exhaustive des `8` Régimes Croisés (`affluence_tier` $\times$ `affluence_score` $\times$ `gravity_weight`) sur les `269` Lignes (`96 + 2 + 51 + 17 + 9 + 56 + 35 + 3 = 269`)

| Régime Croisé | `affluence_tier` | `affluence_score` ($w_{\text{aff}}$) | `gravity_weight` ($w_{\text{loco}}$) | Nb Lignes | Composition & Exemples Représentatifs Multi-Pays (`BE/FR/NL/LU/DE/*`) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **1. Locomotives & Enseignes `premium`** | `premium` | `85.0` ($1.70$) | **`1.70`** | **`96`** (`95` actifs + `1` inactif `farm`) | Gourmet & chocolatiers (`delitraiteur`, `rob`, `marcolini`, `neuhaus`, `godiva`), bio & supermarchés supérieurs (`färm`, `delhaize`, `albert heijn`, `monoprix`, `rewe`, `edeka`, `picard`, `farm` inactif), mode & beauté (`zara`, `sandro`, `maje`, `di`, `douglas`, `sephora`), fitness/cinémas (`aspria`, `basic-fit`, `kinepolis`, `ugc`), banques (`ing`, `bnp`, `kbc`, `belfius`, `bgl`, `spuerkeess`). |
| **2. Format Proximité `premium` (`NL`)** | `premium` | `85.0` ($1.70$) | **`1.40`** | **`2`** | `ah to go` (`NL`), `gall & gall` (`NL`) — formats compacts `premium` (`RETAIL_LOCOMOTIVE`) au rayonnement gravitaire intermédiaire (`1.40`). |
| **3. Locomotives Commerciales `discount`** | `discount` | `20.0` ($0.40$) | **`1.40`** | **`51`** | Hard-discount alimentaire (`aldi`, `lidl`, `colruyt`, `okay`, `penny`, `netto`, `dirk`), bazars & maison (`action`, `tedi`, `hema`, `casa`, `trafic`), drogueries (`kruidvat`, `medi-market`), mode mass-market (`zeeman`, `wibra`, `primark`, `kik`, `pepco`, `h&m`, `c&a`), DIY & sport (`decathlon`, `brico`, `hubo`, `gamma`, `praxis`, `obi`, `toom`, `ikea`). |
| **4. Chaînes de Flux Courant `discount`** | `discount` | `20.0` ($0.40$) | **`1.00`** | **`17`** | Fast-food (`mcdonald`, `burger king`, `quick`, `kfc`, `pizza hut`, `domino's`, `subway`, `otacos`, `o tacos`), boulangeries de chaîne (`panos`, `point chaud`, `paul`), services courants (`bpost`, etc.). |
| **5. Enseignes `discount` Réductrices de Polarité** | `discount` | `20.0` ($0.40$) | **`0.20`** | **`9`** | Transfert d'argent (`3` : `western union`, `ria money`, `moneygram`) et paris sportifs / salles de jeux (`6` `BETTING_GAMBLING` : `ladbrokes`, `circus`, `golden palace`, `magic dice`, `napoleon games`, `betfirst`). |
| **6. Locomotives Généralistes `neutral`** | `neutral` | `50.0` ($1.00$) | **`1.40`** | **`35`** | Grandes surfaces généralistes et drogueries multi-pays (`e.leclerc`, `leclerc`, `auchan`, `super u`, `cora`, `match`, `jumbo`, `plus`, `spar`, `dm`, `dm-drogerie`, `rossmann`, `müller`, `mueller`, `etos`, `globus`, `leroy merlin`, `darty`, `fischer`). |
| **7. Socle `neutral` & Radicaux Lexicaux Multi-Pays** | `neutral` | `50.0` ($1.00$) | **`1.00`** | **`56`** | Sentinelle `*` (`L28`, `SERVICE_UTILITY`), alimentaire générique/presse (`carrefour`, `supermarché`, `supermarkt`, `relay`), carburants (`totalenergies`, `q8`, `texaco`, `lukoil`, `dats 24`), télécom/services (`orange`, etc.) et radicaux lexicaux multilingues `FR/NL/DE` (`pharmacie`, `apotheek`, `apotheke`, `boulangerie`, `bakkerij`, `bäckerei`, `boucherie`, `slagerij`, `crèche`, `kinderopvang`, `dentiste`, `tandarts`, `kinésithérapeute`, `docteur`, `médecin`, `huisarts`). |
| **8. Bornes de Recharge `neutral` (`EV_CHARGING`)** | `neutral` | `50.0` ($1.00$) | **`0.20`** | **`3`** | `allego`, `charging station`, `fastned` (`EV_CHARGING`, `NON_COMMERCIAL_BRAND_KINDS`) : neutralisées gravitairement à `0.20` pour ne pas créer de faux pôles commerciaux sur une aire de recharge. |

### 1.3. Mécanisme de Sauvetage Sémantique Multi-Pays des POIs à Catégorie Nulle en `OVERTURE 50` (`[REG-FLT-SEM-01]`, `[REG-PLC-QUAL-01]`)
Dans `OvertureMorphologyStoreProcessor` (`core/logic_overture_build_morphology_store.py` & `core/sql/overture_build_morphology_store/02a_ov_snapping_and_3d.sql`), les POIs nommés sans catégorie primaire sont réconciliés par expression régulière UTF-8 à frontières de mots et chaînés avec le seuil de confiance abaissé **`low_min_confidence = 0.50`** (`low_conf_categories_pipe` dans `filter_entity_store_cfg.csv`, `[REG-PLC-QUAL-01]`) :
1. **Ciblage des POIs orphelins nommés (`null_pois`)** : sélectionne uniquement les entités où `(s.misc.basic_category IS NULL OR TRIM(CAST(s.misc.basic_category AS VARCHAR)) = '') AND COALESCE(s.has_name, FALSE)` ;
2. **Normalisation du libellé (`clean_label`)** : `LOWER(COALESCE(NULLIF(TRIM(s.misc.brand), ''), NULLIF(TRIM(s.misc.name_fr), ''), NULLIF(TRIM(s.misc.name_nl), ''), NULLIF(TRIM(s.misc.name), ''), ''))` ;
3. **Appariement RegExp UTF-8 à frontières de mots et résolution du motif le plus spécifique (`matched_b`)** :
   - Teste `regexp_matches(p.clean_label, '(^|[^a-z0-9à-ÿ])' || regexp_replace(b.pat, '([.+*?^$()\[\]{}|\\])', '\\\1', 'g') || '($|[^a-z0-9à-ÿ])')` sous la garde `AND (NOT b.req_exact OR p.has_explicit_brand OR p.clean_label = b.pat)` ;
   - En cas de matchs multiples (ex. « *Proxy Delhaize* » matchant à la fois `proxy delhaize` et `delhaize`, ou « *Carrefour Market* » matchant `carrefour market` [`premium`, $85.0$] et `carrefour` [`neutral`, $50.0$]), l'agrégat `FIRST(b.fb_bc ORDER BY length(b.pat) DESC, b.score DESC)` choisit déterministement le motif le plus long et le plus qualifié ;
4. **Réinjection dans `misc` et chaînage avec le seuil de confiance abaissé `0.50`** :
   - Les colonnes `misc.basic_category` et `misc.category` reçoivent `(m.fb_bc, m.fb_cat)` ;
   - Les POIs médicaux et de petite enfance sauvés par les radicaux multilingues (`docteur`, `médecin`, `huisarts` $\to$ `doctors_office` ; `dentiste`, `tandarts`, `cabinet dentaire` $\to$ `dental_clinic` ; `kinésithérapeute`, `kinesist` $\to$ `physical_medicine_and_rehabilitation` / `physical_therapy` ; `crèche`, `kinderopvang`, `garderie` $\to$ `child_care_and_day_care`) bénéficient immédiatement du seuil de confiance abaissé **`low_min_confidence = 0.50`** (`low_conf_categories_pipe` dans `filter_entity_store_cfg.csv`, `[REG-PLC-QUAL-01]`) au lieu du seuil standard `0.70`.

### 1.4. Gestion des `29` Marques Homonymes Courtes (`requires_brand_or_exact = true` `[REG-SUPER-02]`)
Vingt-neuf marques commerciales multi-pays portent des noms courts ou polysémiques qui apparaissent fréquemment comme mots entiers dans des raisons sociales sans rapport :
- **Les `29` motifs exacts (`col[8] = true`)** :
  - **`5` en `premium`** : `boss` (`*`), `boulanger` (`FR`), `di` (`BE`), `douglas` (`*`), `levi` (`*`) ;
  - **`14` en `discount`** : `action` (`*`), `c a` (`*`), `casa` (`*`), `circus` (`*`), `dirk` (`NL`), `gamma` (`*`), `kik` (`*`), `netto` (`*`), `obi` (`DE`), `paul` (`*`), `penny` (`DE`), `praxis` (`NL`), `tedi` (`DE`), `toom` (`DE`) ;
  - **`10` en `neutral`** : `cora` (`*`), `dm` (`DE`), `fischer` (`LU`), `globus` (`*`), `match` (`*`), `mueller` (`DE`), `müller` (`DE`), `orange` (`*`), `plus` (`NL`), `spar` (`*`).
- **Garde-fou SQL (`02_socio_and_super_magnet_index.sql` & `01_local_masses_and_ring3_scores.sql`)** :
  ```sql
  AND (NOT b.req_exact OR p.has_explicit_brand OR p.clean_label = b.pat OR p.primary_cat = b.fb_bc)
  ```
  Lorsqu'un motif porte `requires_brand_or_exact = true`, la présence du mot entre frontières UTF-8 ne suffit pas : le POI doit obligatoirement posséder soit un tag `misc.brand` Overture non vide (`has_explicit_brand = TRUE`), soit un libellé strictement égal au motif (`clean_label = b.pat`), soit une catégorie primaire déjà conforme à `fallback_basic_category` (`p.primary_cat = b.fb_bc`).

---

## 2. Dictionnaire Exhaustif des 12 Colonnes de `brands_affluence_cfg.csv` & Inventaire Structuré des `5` Référentiels Auxiliaires

### 2.1. Table Complète des 12 Colonnes (`col[0]` à `col[11]`) et Occurrences Exactes sur les `269` Lignes de `brands_affluence_cfg.csv`

| `col` | Nom de Colonne | Type Logique | Nb Valeurs Distinctes | Intégralité des Valeurs Distinctes & Occurrences Exactes (sur les `269` lignes) | Signification Métier & Consommation SQL |
| :---: | :--- | :---: | :---: | :--- | :--- |
| `col[0]` | `brand_pattern` | `VARCHAR` *(PK)* | `269` | `269` motifs uniques en minuscules (`*` + enseignes et radicaux lexicaux `BE/FR/NL/LU/DE`). | Motif recherché par RegExp UTF-8 à frontières de mots `(^\|[^a-z0-9à-ÿ])<pat>($\|[^a-z0-9à-ÿ])`. |
| `col[1]` | `country_iso2` | `VARCHAR` | `6` | `*` (`136`), `BE` (`48`), `DE` (`37`), `FR` (`18`), `NL` (`18`), `LU` (`12`). | Filtrage dynamique par `global.active_countries` (`load_cfg_csv_to_temp_table`, regex `^\*|[A-Z]{2}$`). |
| `col[2]` | `affluence_tier` | `VARCHAR` | `3` | `premium` (`98`), `neutral` (`94`), `discount` (`77`). | Gamme de positionnement socio-économique ; tout match en `premium` ou `discount` force `is_chain = TRUE` en `ISO 21`. |
| `col[3]` | `affluence_score` | `DOUBLE` | `3` | `85.0` (`98`), `50.0` (`94`), `20.0` (`77`). | Score de standing agrégé dans `affluence_brand_score` (`H3_RES10_RING3`) et normalisé en $w_{\text{aff}} = \text{score} / 50.0 \in \{1.70, 1.00, 0.40\}$ en `ISO 25`. |
| `col[4]` | `gravity_weight` | `DOUBLE` | `4` | `1.70` (`96`), `1.40` (`88`), `1.00` (`73`), `0.20` (`12` : `9` paris/transfert + `3` `EV_CHARGING`). | Poids de locomotive commerciale $w_{\text{loco}}$ gouvernant `r3_score_loco` et l'élection des pôles NMS en `ISO 25`. |
| `col[5]` | `brand_kind` | `VARCHAR` | `5` peuplées (`7` fermées) | Peuplées : `RETAIL_LOCOMOTIVE` (`171`), `SERVICE_UTILITY` (`54`), `HOSPITALITY_CHAIN` (`35`), `BETTING_GAMBLING` (`6`), `EV_CHARGING` (`3`). Enum fermé `VALID_BRAND_KINDS` (`core/utils/execution/exec_overture_locks.py`) : `+ PARCEL_LOCKER`, `+ ATM_KIOSK`. | Classification Dual-Gate séparant les locomotives commerciales des réseaux non-commerciaux (`NON_COMMERCIAL_BRAND_KINDS` `[TOOL-DEVEX-15]`). |
| `col[6]` | `fallback_basic_category` | `VARCHAR` | `26` | `food_and_beverage_store` (`75`), `fashion_and_apparel_store` (`33`), `bank_or_credit_union` (`18`), `hardware_home_and_garden_store` (`16`), `pharmacy_and_drug_store` (`14`), `casual_eatery` (`13`), `personal_care_and_beauty_store` (`11`), `fast_food_restaurant` (`10`), `electronics_store` (`9`), `discount_store` (`8`), `family_service` (`7`), `diagnostics_imaging_or_lab_service` (`7`), `gym` (`6`), `gas_station` (`6`), `bar` (`5`), `physical_medicine_and_rehabilitation` (`5`), `dental_clinic` (`4`), `coffee_shop` (`3`), `sporting_goods_store` (`3`), `shipping_or_delivery_service` (`3`), `financial_service` (`3`), `ev_charging_station` (`3`), `NONE` (`2` : `*`, `ladbrokes`), `movie_theater` (`2`), `convenience_store` (`2`), `restaurant` (`1`). | Catégorie Overture `dim1` (`misc.basic_category`) injectée lors du sauvetage en `OVERTURE 50` (`NONE` exclut le sauvetage) et vérifiée en FK contre `filter_entity_store_cfg.csv` + `routing_tuples_cfg.csv`. |
| `col[7]` | `fallback_category` | `VARCHAR` | `28` | `grocery_store` (`70`), `clothing_store` (`33`), `bank` (`18`), `hardware_store` (`16`), `pharmacy` (`14`), `bakery` (`13`), `cosmetics_and_fragrance_store` (`11`), `fast_food_restaurant` (`10`), `electronics_store` (`9`), `discount_store` (`8`), `child_care_and_day_care` (`7`), `doctors_office` (`7`), `gym` (`6`), `gas_station` (`6`), `bar` (`5`), `butcher_shop` (`5`), `physical_therapy` (`5`), `dental_clinic` (`4`), `coffee_shop` (`3`), `post_office` (`3`), `financial_service` (`3`), `ev_charging_station` (`3`), `NONE` (`2` : `*`, `ladbrokes`), `outdoor_store` (`2`), `movie_theater` (`2`), `convenience_store` (`2`), `sporting_goods_store` (`1`), `restaurant` (`1`). | Sous-catégorie Overture `dim2` (`misc.category`) gouvernée par `fk_traceability_cols` (`config/audit_rules.yaml`) et validée par la FK composite `(fallback_basic_category, fallback_category) -> routing_tuples_cfg.(primary_cat, secondary_cat)` formant `poi_<fb_bc>__<fb_cat>`. |
| `col[8]` | `requires_brand_or_exact` | `BOOLEAN` | `2` | `false` (`240`), `true` (`29`, listés intégralement en Section 1.4). | Active le verrou anti-homonymes courts exigeant `has_explicit_brand OR clean_label = pat OR primary_cat = fb_bc`. |
| `col[9]` | `enabled` | `BOOLEAN` | `2` | `true` (`268`), `false` (`1` : `farm`). | Active le motif dans les requêtes SQL de `OVERTURE 40/50/60`, `ISO 21` et `ISO 25`. |
| `col[10]` | `contract_ref` | `VARCHAR` | `1` | `super_magnet_index` (`269`). | Contrat YAML principal (`config/contracts/contract_build_daas_index_res12.yaml`). |
| `col[11]` | `code_entrypoint` | `VARCHAR` | `1` | `core/logic_build_daas_index_res12.py` (`269`). | Point d'entrée principal (partagé avec `core/logic_overture_build_morphology_store.py` et `core/logic_build_pyramid_poles_nms.py`). |

### 2.2. Inventaire Anatomique des `5` Référentiels CSV Auxiliaires du Socle Multi-DAG (`28` CSV SSOT au Total)

#### 1. `config/csv/ingest_overture_transit_cfg.csv` (`21` lignes physiques = **`10` lignes de données** $\times$ **`7` colonnes**, `OVERTURE 00/10/20`)
- **Clé primaire & `.ini`** : `col[0] = schema_key` (`10` schémas : `addresses_address`, `base_land_use`, `base_water`, `buildings_building`, `places_place`, `transportation_segment`, `transit_stop`, `transit_route`, `divisions_division`, `divisions_division_area`) ; clé `global.ingest_overture_transit_cfg_csv` consommée par `OVERTURE 00` (`overture_fetch_raw`), `OVERTURE 10` (`overture_validate_contracts`, `core/logic_overture_validate_contracts.py`) et `OVERTURE 20` (`overture_diff_and_audit`).
- **Colonnes** : `schema_key, theme, type, source_kind (OVERTURE_RAW: 8, GTFS_BASELINE: 2), enabled, contract_ref, code_entrypoint`.

#### 2. `config/csv/filter_entity_store_cfg.csv` (`24` lignes physiques = **`8` lignes de données** $\times$ **`12` colonnes**, `OVERTURE 48/50/60` & `ISO 21`)
- **Clé primaire & `.ini`** : `col[0] = schema_key` (`8` schémas thématiques hors `divisions_*`) ; clés `overture_build_road_network.filter_entity_store_cfg_csv`, `overture_build_morphology_store.filter_entity_store_cfg_csv`, `overture_build_routing_targets.filter_entity_store_cfg_csv` et `build_daas_index_res12.filter_entity_store_cfg_csv` (`core/logic_overture_build_morphology_store.py`, `core/logic_overture_build_road_network.py`, `core/logic_enrich_gtfs_layer_res12.py`).
- **Colonnes & règles clés** :
  - `allow_null_dim1` (`true` uniquement sur `buildings_building`) ;
  - `min_confidence` (`0.70`), `low_min_confidence` (`0.50` sur `places_place` pour `low_conf_categories_pipe` `[REG-PLC-QUAL-01]`) ;
  - `exclude_dim2_pipe` (`sidewalk|crosswalk` sur `transportation_segment`) et `allowed_dim1_pipe` (listes blanches explicites par schéma).

#### 3. `config/csv/division_levels_cfg.csv` (`55` lignes physiques = **`29` lignes de données** $\times$ **`17` colonnes**, `OVERTURE 30` `overture_build_division_store`)
- **Clé primaire & `.ini`** : `col[0] = rule_id` (`29` règles multi-pays `BE/FR/NL/LU/DE` incluant `L4/L5_WAL_OSTBELGIEN`, sentinelle `*` interdisant `ALL`/`ANY`) ; clé `overture_build_division_store.division_levels_cfg_csv` (`core/logic_overture_build_division_store.py`).
- **Colonnes clés (`17` colonnes)** : `country_iso2`, `region_scope`, `hierarchy_level` (`1..5`), `level_slug` (`L1_country`..`L5_neighborhood`), `require_area_polygon`, `point_fallback_buffer_m`, `fallback_to_level`, `is_extra_provincial_fallback`, `language_zone`, `match_names_pipe`.

#### 4. `config/csv/facade_snapping_cfg.csv` (`42` lignes physiques = **`11` lignes de données** $\times$ **`20` colonnes**, `OVERTURE 50`, `INFRA 50` & `ISO 15`)
- **Clé primaire & `.ini`** : `col[0] = rule_id` (`11` règles multi-pays couvrant `TRANSIT_ROUTE`, `TRANSIT_STOP`, `LAND_USE`, `BUILDING`, `ADDRESS`, `POI`) ; clés `overture_build_morphology_store.facade_snapping_cfg_csv` (`OVERTURE 50`), `infra_build_routing_pillars.facade_snapping_cfg_csv` (`INFRA 50`) et `enrich_gtfs_layer_res12.facade_snapping_cfg_csv` (`ISO 15`).
- **Règles clés (`snapping_rule_enum`)** : `SURFACE_CORRIDOR_DWITHIN` (`TRANSIT_ROUTE`, `ISO 15`), `POINT_NEAREST_MAGNET` (`TRANSIT_STOP`, `ISO 15`), `BOUNDARY_FACADE_1M` (`LAND_USE`), `BOSA_DOOR_FACADE_POI_3SOURCE` (`BUILDING`, verrou résidentiel `min_bosa_units_lock_res = 2`, `min_bosa_addrs_lock_res = 3`), `VIA_BUILDING_FACADE_OR_DIRECT_PT` (`ADDRESS`, `AGGREGATE_BY_HOUSE_NUMBER`), `LEXICAL_STREET_PRIORITY_NEAREST` (`POI`).

#### 5. `config/csv/daas_variables_cfg.csv` (`47` lignes physiques = **`29` lignes de données** $\times$ **`11` colonnes**, `OVERTURE 48` & `ISO 21` `build_daas_index_res12`)
- **Clé primaire & `.ini`** : `col[0] = var_name` (`29` variables analytiques de `super_magnet_index.parquet`) ; clés `overture_build_road_network.daas_variables_cfg_csv` et `build_daas_index_res12.daas_variables_cfg_csv` (`core/logic_build_daas_index_res12.py`).
- **Énumérations exactes des `11` colonnes** :
  - `var_family` (`col[1]`) : `NUISANCE_PERIM` (`10`), `SOCIO_POI` (`6`), `ROAD_CANOPY` (`5`), `3D_MORPHO` (`4`), `CONFIDENCE` (`4`) ;
  - `aggregation_scope` (`col[3]`) : `H3_RES9` (`11`), `H3_RES12_HALO_R8` (`10`), `H3_RES10_RING3` (`6`), `H3_RES9_RING3` (`1`), `H3_RES12` (`1`) ;
  - `confidence_weight` (`col[8]`) : `0.0` (`25`), `0.3333` (`2`), `0.3334` (`1`), `1.0` (`1`, somme exacte `1.0000`).

---

## 3. Projection de `brands_affluence_cfg.csv` et des Référentiels Auxiliaires dans l'Hypercube `4 Axes × 6 Modalités`

| Dimension de l'Hypercube | Colonnes de `brands_affluence_cfg.csv` (& Référentiels Auxiliaires) | Rôle de Contrôle & Gouvernance Multi-Échelle | Cellules Forcées à Vide (`NONE` / `false` / `0` / Exclusions) |
| :--- | :--- | :--- | :--- |
| **Axe $A_1$ (`level_id`)** | `aggregation_scope` (`daas_variables_cfg.csv`), `hierarchy_level 1..5` (`division_levels_cfg.csv`) | Échelonne les calculs depuis le filtrage/snapping `H3_RES12` (`OVERTURE 48/50`, `ISO 15`), le lissage socio-commercial `H3_RES10_RING3` et le gradient `H3_RES9_RING3` (`ISO 21`), jusqu'aux `3` niveaux pyramidaux NMS `Res 11 / 10 / 9` (`ISO 25`). | Les schémas polygonaux/linéaires ne subissent pas la déduplication ponctuelle `H3 Res 15` (`[REG-FLT-DEDUP-01]`). |
| **Axe $A_2$ (`routing_stratum`)** | `fallback_basic_category`, `fallback_category` $\to$ `tuple_slug` | En sauvant un POI sans catégorie en `OVERTURE 50`, l'assigne à un `tuple_slug = poi_<fb_bc>__<fb_cat>` que `routing_tuples_cfg.csv` route soit vers `STRATUM_0_DISCRETE_POLE` (`grocery_store` $\to$ `supermarket_anchor`, `pharmacy` $\to$ `pharmacy`), soit vers `STRATUM_1..3` (`bakery`, `butcher_shop`, `clothing_store`, `doctors_office`). | La sentinelle `*` (`L28`) et `ladbrokes` (`L145`) portent `fallback_basic_category = NONE` et `fallback_category = NONE` : ils sont exclus du sauvetage en `OVERTURE 50` (`WHERE TRIM(brand_pattern) != '*' AND TRIM(fallback_basic_category) NOT IN ('', 'NONE')`). |
| **Axe $A_3$ (`target_group_or_slug`)** | `26` valeurs de `fallback_basic_category` $\times$ `28` valeurs de `fallback_category` (`brand_kind` Dual-Gate) | Alimente directement les `quota_group_slug` commerciaux, médicaux, bancaires, sportifs, postaux et de mobilité (`ev_charging_station`, `gas_station`) sous FK composite vers `routing_tuples_cfg.csv`. | Le motif `farm` (`L40`) est forcé à `enabled = false` (`col[9]`) pour empêcher tout faux sauvetage des toponymes anglophones contenant *Farm*. |
| **Axe $A_4$ (`calc_rule_enum`)** | `affluence_score`, `gravity_weight`, `brand_kind`, `formula_rule_enum` (`daas_variables_cfg.csv`) | Pilote `RING1_NON_CHAIN_POI_SHARE` (`independent_poi_ratio`), `RING1_BRAND_TIER_WEIGHTED_AVG` (`affluence_brand_score`), `RING3_AFFLUENCE_SCORE_GRADIENT` (`local_gradient_k3`), puis les ratios `PYRAMID_GRAVITY_SCALE_RATIO` et `HANSEN_EXP_GRAVITY` en `ISO 38`. | Dans `magnet_pyramid_scores_res12.parquet`, les colonnes `score_*_aff` sont omises sur `n1_transit`, `n2_healthcare` et `n2_leisure`. |
| **Modalité $M_1$ (`routing_mode`)** | Catégories de mobilité sauvées (`gas_station`, `ev_charging_station`, `bank_or_credit_union`) | Oriente chaque POI sauvé vers les modes de son `tuple_slug` (`pedestrian` + `auto` pour `ev_charging`, `auto` pour `gas_station`, `pedestrian` pour `pharmacy`). | `brands_affluence_cfg.csv` est agnostique au mode de transport direct : la cinématique est déléguée à `routing_tuples_cfg.csv` et `pyramid_strata_nms_cfg.csv`. |
| **Modalité $M_2$ (`Rang K-NN`)** | Départage déterministe `FIRST(... ORDER BY length(b.pat) DESC, b.score DESC)` | Garantit qu'un POI dont le nom contient plusieurs motifs emboîtés (ex. `proxy delhaize` vs `delhaize`) reçoit un unique `(tier, score, gw, brand_kind, fb_bc, fb_cat)` déterministe ($K=1$). | Zéro duplication de lignes par POI (`GROUP BY p.entity_id` dans `02_socio_and_super_magnet_index.sql` et `01_local_masses_and_ring3_scores.sql`). |
| **Modalité $M_3$ (`Horizon Spatial`)** | Rayons de snapping (`facade_snapping_cfg.csv`) & disques `Ring-3` (`Res 10` et `Res 9`) | Combine le rayon de rattachement façade `POI <= 90.0` m (`to_building <= 5.0` m) en `OVERTURE 50` avec le lissage `H3_RES10_RING3` ($\sim 41{,}7\text{ ha}$) en `ISO 21`. | `TRANSIT_ROUTE` a `export_rows_mode = SUMMARY_ONLY` dans `facade_snapping_cfg.csv` : ses liens ne polluent pas `gtfs_magnet_features.parquet`. |
| **Modalité $M_4$ (`Pondération`)** | Triple schéma `(raw = 1.0, aff = score / 50.0, loco = gravity_weight)` | Sépare orthogonalement le comptage brut (`1.0`), le standing socio-économique (`0.40`, `1.00`, `1.70`) et la masse locomotive (`0.20`, `1.00`, `1.40`, `1.70`). | Les `12` motifs à `gravity_weight = 0.20` (`9` paris/transfert + `3` `EV_CHARGING`) ont leur masse gravitaire divisée par $5$. |
| **Modalité $M_5$ (`Urbain/Rural`)** | `country_iso2` (`BE/FR/NL/LU/DE/*`), règles `division_levels_cfg.csv` & locomotives `1.40` | Permet aux bourgs ruraux transfrontaliers dotés d'un supermarché (`1.40`) et d'une pharmacie (`1.00`) de franchir `tau_abs_floor = 3.0` sous `RURAL_REL_RES8`. | Dans les centres urbains denses, l'élection bascule sur le seuil absolu `tau_med_urban`. |
| **Modalité $M_6$ (`Typage Physique`)** | `contract_ref = super_magnet_index` | Produit les colonnes typées `DOUBLE` (`affluence_brand_score`, `independent_poi_ratio`, `local_gradient_k3`) dans `super_magnet_index.parquet` (`63` cols). | Toutes les tables respectent l'invariant `Z-Order` `ORDER BY h3_res12 ASC` (`[GLOBAL-ARC-50]`). |

---

## 4. Décodage de 2 Lignes Représentatives (Cas Nominaux)

### 4.1. Cas Nominal 1 — Comparaison Directe entre Locomotive Alimentaire `premium` (`delhaize`, ligne 47) et Locomotive Alimentaire `discount` (`colruyt`, ligne 98)

```csv
delhaize,BE,premium,85.0,1.70,RETAIL_LOCOMOTIVE,food_and_beverage_store,grocery_store,false,true,super_magnet_index,core/logic_build_daas_index_res12.py
colruyt,BE,discount,20.0,1.40,RETAIL_LOCOMOTIVE,food_and_beverage_store,grocery_store,false,true,super_magnet_index,core/logic_build_daas_index_res12.py
```

| `col` | Colonne | Valeur (`delhaize` vs `colruyt`) | Décodage Technique & Métier Comparé |
| :---: | :--- | :--- | :--- |
| `col[0]` | `brand_pattern` | `delhaize` vs `colruyt` | Deux enseignes majeures de supermarchés belges détectées par frontières de mots UTF-8. |
| `col[1]` | `country_iso2` | `BE` vs `BE` | Portée géographique belge chargée dès que `'BE'` appartient à `global.active_countries`. |
| `col[2]` | `affluence_tier` | `premium` vs `discount` | Positionnement socio-économique supérieur (`delhaize`) vs engagement prix le plus bas (`colruyt`). |
| `col[3]` | `affluence_score` | `85.0` vs `20.0` | En `ISO 21`, `delhaize` pousse `affluence_brand_score` (`H3_RES10_RING3`) vers $85.0$ ($w_{\text{aff}} = 85.0 / 50.0 = \mathbf{1.70}$), tandis que `colruyt` le tire vers $20.0$ ($w_{\text{aff}} = 20.0 / 50.0 = \mathbf{0.40}$). |
| `col[4]` | `gravity_weight` | `1.70` vs **`1.40`** | **Découplage gravitaire clé** : bien que `colruyt` ait un score d'affluence de $20.0$ ($w_{\text{aff}} = 0.40$), son poids de locomotive commerciale vaut **$w_{\text{loco}} = 1.40$** (contre $1.70$ pour `delhaize`). |
| `col[5]` | `brand_kind` | `RETAIL_LOCOMOTIVE` vs `RETAIL_LOCOMOTIVE` | Classés tous deux comme locomotives commerciales de détail (hors `NON_COMMERCIAL_BRAND_KINDS`). |
| `col[6..7]` | `fallback_basic_category`, `fallback_category` | `food_and_beverage_store, grocery_store` | Identiques pour les deux enseignes : en cas de catégorie Overture nulle en `OVERTURE 50`, toutes deux sont sauvées en `(food_and_beverage_store, grocery_store)` (vérifié par FK composite vers `routing_tuples_cfg.csv`). |
| `col[8..9]` | `requires_brand_or_exact`, `enabled` | `false, true` | Noms propres distinctifs ($\ge 7$ lettres) sans risque d'homonymie ; actifs dans tout le pipeline. |
| `col[10..11]` | `contract_ref`, `code_entrypoint` | `super_magnet_index, core/logic_build_daas_index_res12.py` | Contrat et processeur de `ISO 21`. |

- **Trace comparée dans les tables SQL et GeoParquet (`OVERTURE 50 -> ISO 21 -> ISO 25 -> ISO 38 -> ISO 52`)** :
  1. **`OVERTURE 50` (`overture_build_morphology_store`)** : tous deux sont snappés sur leur aimant de façade `h3_res12` dans `ov_super_magnet_features.parquet` avec `tuple_slug = 'poi_food_and_beverage_store__grocery_store'` (`quota_group_slug = 'supermarket_anchor'`, `STRATUM_0_DISCRETE_POLE`).
  2. **`ISO 21` (`super_magnet_index.parquet`)** : dans `tmp_poi_brands_classified` (`02_socio_and_super_magnet_index.sql`), tous deux reçoivent `is_chain = TRUE` (abaissant `independent_poi_ratio`), mais divergent sur `affluence_brand_score` ($85.0$ vs $20.0$) et `local_gradient_k3`.
  3. **`ISO 25` (`magnet_pyramid_scores_res12.parquet` & `elected_nms_poles_res11.parquet`)** : grâce au pont `input_quota_groups_pipe` incluant `supermarket_anchor` dans `nms_n1_retail_daily`, `nms_n2_quarter_commercial` et `nms_n3_urban_core_hub`, le supermarché `colruyt` injecte une masse locomotive $w_{\text{loco}} = 1.40$ au centre du disque `Ring-3`, permettant l'élection du pôle commercial de quartier ou de village sur `r3_score_loco`, tout en distinguant fidèlement dans `magnet_pyramid_scores_res12.parquet` un pôle à dominante `discount` (`score_n1_retail_aff < score_n1_retail_raw < score_n1_retail_loco`) d'un pôle à dominante `premium` (`score_n1_retail_aff == score_n1_retail_loco > score_n1_retail_raw`) !

### 4.2. Cas Nominal 2 — Sauvetage Lexical Multi-Pays d'un Service de Santé de Proximité (`apotheek`, ligne 167)

```csv
apotheek,*,neutral,50.0,1.00,RETAIL_LOCOMOTIVE,pharmacy_and_drug_store,pharmacy,false,true,super_magnet_index,core/logic_build_daas_index_res12.py
```

| `col` | Colonne | Valeur | Décodage Technique & Métier |
| :---: | :--- | :--- | :--- |
| `col[0..1]` | `brand_pattern`, `country_iso2` | `apotheek, *` | Radical lexical néerlandais universel (« pharmacie », pendant exact de `pharmacie` ligne 166). |
| `col[2..5]` | `affluence_tier` .. `brand_kind` | `neutral, 50.0, 1.00, RETAIL_LOCOMOTIVE` | Officine indépendante de santé : positionnement socio-économique neutre ($50.0 \implies w_{\text{aff}} = 1.00$) et poids gravitaire unitaire ($w_{\text{loco}} = 1.00$). |
| `col[6..7]` | `fallback_basic_category`, `fallback_category` | `pharmacy_and_drug_store, pharmacy` | Couple catégoriel Overture canonique assigné lors du sauvetage en `OVERTURE 50`. |
| `col[8..11]` | `requires_brand_or_exact` .. `code_entrypoint` | `false, true, super_magnet_index, core/logic_build_daas_index_res12.py` | Radical de $8$ lettres sans homonyme parasite, actif en `OVERTURE 50`, `ISO 21` et `ISO 25`. |

- **Trace SQL et GeoParquet d'un POI Overture nommé « *Apotheek Peeters* » ayant `misc.basic_category IS NULL`** :
  1. **`OVERTURE 50` (`core/logic_overture_build_morphology_store.py`)** : sans `brands_affluence_cfg.csv`, ce POI à catégorie nulle serait écarté par `allowed_dim1_pipe` (`allow_null_dim1 = false` sur `places_place`). Grâce au sauvetage lexical, `clean_label = 'apotheek peeters'` matche `apotheek`, réhydrate `misc.basic_category = 'pharmacy_and_drug_store'` et `misc.category = 'pharmacy'`, et est snappé sur son aimant de façade `h3_res12` dans `ov_super_magnet_features.parquet` avec `tuple_slug = 'poi_pharmacy_and_drug_store__pharmacy'`.
  2. **`ISO 21` (`super_magnet_index.parquet`)** : `matched_tier = 'neutral'` (`brand_score = 50.0`). Comme `'neutral' NOT IN ('premium', 'discount')` (`02_socio_and_super_magnet_index.sql`), « *Apotheek Peeters* » conserve `is_chain = FALSE` (augmentant `independent_poi_ratio`) et compte positivement dans `day_vs_night_ratio` et au dénominateur de `med_specialist_ratio`.
  3. **`ISO 25 -> ISO 31 -> INFRA 50 -> ISO 37/38/52`** : son `quota_group_slug = 'pharmacy'` (`STRATUM_0_DISCRETE_POLE`) alimente à la fois les masses pyramidales de `nms_n1_retail_daily` et `nms_n2_health_care_local` (`ISO 25`), le routage individuel K-NN (`INFRA 50` -> `tt1_pharmacy_walk_s`, `tt2_pharmacy_walk_s`, `delta_tt3_tt1_pharmacy_walk_s` en `ISO 38`) et les colonnes d'isochrones `poi_pharmacy_and_drug_store__pharmacy_*` + `macro_cat_healthcare` en `ISO 52`.

---

## 5. Décodage de 2 Lignes Ésotériques (Cas Limites / Exceptions Métier)

### 5.1. Cas Limite 1 — Marques Homonymes Courtes sous Verrou `requires_brand_or_exact = true` (`action`, ligne 100, & `di`, ligne 61 `[REG-SUPER-02]`)

```csv
action,*,discount,20.0,1.40,RETAIL_LOCOMOTIVE,discount_store,discount_store,true,true,super_magnet_index,core/logic_build_daas_index_res12.py
di,BE,premium,85.0,1.70,RETAIL_LOCOMOTIVE,personal_care_and_beauty_store,cosmetics_and_fragrance_store,true,true,super_magnet_index,core/logic_build_daas_index_res12.py
```

- **Justification architecturale du verrou `requires_brand_or_exact = true` (`col[8]`)** :
  1. **Le piège linguistique des mots-outils et substantifs communs** :
     - L'enseigne belge de parfumerie/droguerie **`Di`** (`2` lettres, `country_iso2 = BE`) homonymise la préposition italienne *di* présente dans des centaines de restaurants (« *Trattoria di Napoli* », « *Pizzeria di Roma* »).
     - L'enseigne néerlandaise de bazar hard-discount **`Action`** (`6` lettres, `country_iso2 = *`) homonymise le substantif français *action* présent dans d'innombrables associations, services publics et cabinets paramédicaux (« *Centre d'Action Sociale* », « *Action Kiné* », « *Action Logement* »).
     - Comme *di* et *action* y figurent sous forme de **mots entiers entourés d'espaces**, l'expression régulière à frontières de mots `(^|[^a-z0-9à-ÿ])(di|action)($|[^a-z0-9à-ÿ])` les matche à $100\%$ !
  2. **Comment la disjonction SQL à 3 branches élimine 100 % des faux positifs sans perdre les vrais magasins** :
     - En `OVERTURE 50` (sur POIs à catégorie nulle, `core/logic_overture_build_morphology_store.py`) :
       ```sql
       AND (NOT b.req_exact OR p.has_explicit_brand OR p.clean_label = b.pat)
       ```
       Une ASBL sans catégorie nommée « *Centre d'Action Sociale* » (`has_explicit_brand = FALSE`, `clean_label != 'action'`) est immédiatement rejetée, tandis qu'un magasin nommé `'Action'` ou portant `misc.brand = 'Action'` est sauvé en `discount_store`.
     - En `ISO 21` et `ISO 25` (sur POIs catégorisés, `02_socio_and_super_magnet_index.sql` et `01_local_masses_and_ring3_scores.sql`) :
       ```sql
       AND (NOT b.req_exact OR p.has_explicit_brand OR p.clean_label = b.pat OR p.primary_cat = b.fb_bc)
       ```
       Une pizzeria nommée « *Trattoria di Roma* » (`primary_cat = 'restaurant' != 'personal_care_and_beauty_store'`, `has_explicit_brand = FALSE`) ne matche jamais `di`, alors qu'une boutique nommée « *Di Uccle Centre* » ayant `primary_cat = 'personal_care_and_beauty_store'` valide `p.primary_cat = b.fb_bc` et reçoit son score `premium` ($85.0, 1.70$) même si son tag `misc.brand` Overture n'était pas renseigné !

### 5.2. Cas Limite 2 — Amortissement Gravitaire à `0.20` & Mode Scoring-Only (`ladbrokes`, `NONE,NONE`, ligne 145) vs Désactivation du Faux-Ami Anglais `farm` (`enabled = false`, ligne 40) au Profit de `färm` (`enabled = true`, ligne 45)

```csv
ladbrokes,*,discount,20.0,0.20,BETTING_GAMBLING,NONE,NONE,false,true,super_magnet_index,core/logic_build_daas_index_res12.py
farm,BE,premium,85.0,1.70,RETAIL_LOCOMOTIVE,food_and_beverage_store,grocery_store,false,false,super_magnet_index,core/logic_build_daas_index_res12.py
färm,BE,premium,85.0,1.70,RETAIL_LOCOMOTIVE,food_and_beverage_store,grocery_store,false,true,super_magnet_index,core/logic_build_daas_index_res12.py
```

- **Justification architecturale de `ladbrokes` (`gravity_weight = 0.20`, `brand_kind = BETTING_GAMBLING`, `fallback_basic_category = NONE`, `fallback_category = NONE`, ligne 145)** :
  1. **Prévention des faux pôles commerciaux et blocage du faux sauvetage `bar` en `OVERTURE 50`** :
     - Dans certains axes péricentraux, il est fréquent d'observer sur moins de $150\text{ m}$ une concentration de 4 à 6 agences de paris sportifs (`ladbrokes`, `circus`, `golden palace`, `magic dice`, `napoleon games`, `betfirst`, tous classés `BETTING_GAMBLING` $\in$ `NON_COMMERCIAL_BRAND_KINDS`) et de guichets de transfert d'argent (`western union`, `ria money`, `moneygram`).
     - En abaissant leur `gravity_weight` à **`0.20`** (un cinquième de poids unitaire), 5 salles de paris regroupées ne produisent qu'une masse gravitaire de $5 \times 0.20 = \mathbf{1.00} \ll \tau_{\text{abs\_floor}}$ en `ISO 25`. En parallèle, fixer `fallback_basic_category = NONE` et `fallback_category = NONE` sur `ladbrokes` (respectant la symétrie `NONE`/`NONE` auditée par `mixin_csv_sovereignty_auditor.py`) empêche le sauvetage lexical en `OVERTURE 50` de transformer des agences `Ladbrokes.be` sans catégorie Overture en faux `bar` qui pollueraient `poi_bar__bar`, `dist_nightlife_m` et `day_vs_night_ratio`, tout en conservant intacts `affluence_score = 20.0`, `gravity_weight = 0.20` et `is_chain = TRUE` en `ISO 21` et `ISO 25` pour toute agence déjà catégorisée dans Overture.
- **Justification architecturale du couple `farm` (`enabled = false`, ligne 40) vs `färm` (`enabled = true`, ligne 45)** :
  1. **Sensibilité diacritique UTF-8 de la RegExp de marque et neutralisation du faux-ami anglophone *Farm*** :
     - Le réseau coopératif bruxellois de supermarchés biologiques s'orthographie officiellement avec un tréma sur le *a* : **`Färm`**.
     - L'expression régulière SQL `(^|[^a-z0-9à-ÿ])<pat>($|[^a-z0-9à-ÿ])` (`02_socio_and_super_magnet_index.sql`) opère en **UTF-8 natif avec conservation des diacritiques** (sans `strip_accents`), ce qui permet de distinguer `färm` (avec tréma) du mot anglais `farm` (sans tréma).
     - Si `farm` (ligne 40) était laissé à `enabled = true`, tout POI dont le nom contient le mot anglais *Farm* (« *Server Farm* », « *Wind Farm* », « *Beauty Farm* », « *Pony Farm* », « *Farm Frits* ») serait classé à tort comme supermarché bio `premium` (`affluence_score = 85.0`, `gravity_weight = 1.70`, `grocery_store`) !
     - Maintenir `farm` dans `brands_affluence_cfg.csv` avec **`enabled = false`** (l'unique ligne désactivée sur les `269` lignes du fichier) tout en activant **`färm` (`enabled = true`)** élimine $100\%$ de ces faux positifs anglophones tout en documentant explicitement dans la SSOT la raison de son exclusion.
