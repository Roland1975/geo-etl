# docs/guides/04_guide_topologie_passes_et_context_store.md
# VERSION ID: 01

# GUIDE 04 — Sémantique Topologique (`face_to_face`), Passes de Distance (`best_pass`) & Agrégation (`context_store` / `wide_feature_table`)

Ce document de référence consigne les règles métier et techniques régissant la qualification topologique des bâtiments et leur projection dans les tables contextuelles et dénormalisées du pipeline `geo-etl` (étapes `[16]`, `[18]`, `[51]` et `[52]`).

---

## 1. Sémantique de `is_face_to_residential` (`is_facing_residential`) : Route vs Bâti

Dans `[51] build_context_store_res10` et `[52] build_wide_feature_table_res11`, l'indicateur **`is_face_to_residential`** (ou `is_facing_residential`) qualifie exclusivement **la classe de la voirie (`segment_class = 'residential'`)**, et non la nature du bâtiment.

* **Définition au grain Bâtiment (`[16] topology_face_to_face`)** :
  * Un bâtiment (qu'il soit résidentiel, commercial, scolaire, industriel ou public) reçoit `is_facing_residential = true` dès lors qu'au moins un des segments routiers captés par ses rayons de façade (dans `facing_segments`) possède la classe Overture `residential` (rue résidentielle locale, par opposition à `primary`, `secondary`, `tertiary`, `service`, `footway`, etc.).
* **Définition au grain Cellule H3 (`[51]` Res 10 & `[52]` Res 11)** :
  * Dans le `STRUCT` `topology_type` de `[51]` et les colonnes aplaties de `[52]`, le booléen est évalué par `BOOL_OR(is_facing_residential)` sur les bâtiments rattachés à la cellule.
  * Il signifie : *"La cellule H3 contient au moins un bâtiment dont la façade donne sur une rue de classe `residential`"*.
* **Distinction avec le bâti résidentiel** :
  * La fonction résidentielle du **bâtiment lui-même** est portée par la dimension du bâti (`building_type.residential` dans `[51]` / colonne `bldg_residential` dans `[52]`).

---

## 2. Convention des Valeurs Sentinelles (Bâtiment Isolé / Aucune Passe Trouvée)

Lorsqu'un bâtiment est en cœur d'îlot profond ou hors de portée maximale du lancer de rayons H3 Res 14 (aucun segment routier intersecté sur les 4 passes), les conventions de typage par étape garantissent **`0,00 %` de valeurs `NULL` non maîtrisées** :

| Étape / Table | Colonne | Type Physique | Valeur Sentinelle (Si Isolé / Non Trouvé) |
| :--- | :--- | :--- | :--- |
| **`[16]` Table B (`face_to_face_store`)** | `best_pass` | `INTEGER` | **`-1`** (et projeté en `'NONE'` ou `'ISOLATED'` dans les dimensions textuelles OLAP) |
| **`[16]` Table B (`face_to_face_store`)** | `facing_segments` | `STRUCT[]` | Liste vide **`[]`** (`corner_cardinality = 0`) |
| **`[16]` Table B & `[18]` (`super_entity_store`)** | `best_segment_id` | `VARCHAR` | **`NULL`** (accompagné de `topology_status = 'ISOLATED_UNMATCHED'`) |
| **`[18]` (`super_entity_store`)** | `match_distance_m` | `DOUBLE` | **`-1.0`** (valeur sentinelle numérique explicite) |
| **`[51]` (`context_store_res10`)** | `topology_type.has_pass_1..4` | `BOOLEAN NOT NULL` | Les 4 champs booléens sont à **`false`** |
| **`[52]` (`wide_feature_table_res11`)** | `has_pass_1`, `has_pass_2`, `has_pass_3`, `has_pass_4` | `BOOLEAN NOT NULL` | Les 4 colonnes booléennes sont à **`false`** |

---

## 3. Présence de `distance_pass` (`best_pass`) dans `context_store` (`[51]`) et `wide_feature_table` (`[52]`)

L'information de passe de distance (`1` à `4`) est **intégralement conservée et propagée** dans `[51]` et `[52]` sous forme d'indicateurs booléens one-hot (`has_pass_1` à `has_pass_4`) :

1. **Dans `[51] build_context_store_res10`** :
   * Le `STRUCT` `topology_type` expose explicitement 4 attributs booléens :
     * `has_pass_1` (`BOOLEAN`) : Au moins un bâtiment de la cellule est résolu en **Passe 1** (premier rideau immédiat).
     * `has_pass_2` (`BOOLEAN`) : Au moins un bâtiment est résolu en **Passe 2**.
     * `has_pass_3` (`BOOLEAN`) : Au moins un bâtiment est résolu en **Passe 3**.
     * `has_pass_4` (`BOOLEAN`) : Au moins un bâtiment est résolu en **Passe 4** (recul profond / second rideau).
2. **Dans `[52] build_wide_feature_table_res11`** :
   * Lors du dépliage Res 10 $\rightarrow$ Res 11 et de l'aplatissement des structures (`unstack`), ces 4 indicateurs deviennent des colonnes booléennes racines de premier niveau (`has_pass_1`, `has_pass_2`, `has_pass_3`, `has_pass_4`), directement interrogeables par filtre booléen sans jointure.
   * **Propriété d'agrégation spatiale** : Comme une cellule H3 Res 10 (ou Res 11) peut contenir plusieurs bâtiments (ex. un bâtiment en front de rue et un pavillon en fond de parcelle), une même cellule peut présenter simultanément `has_pass_1 = true` **et** `has_pass_3 = true`.

---

## 4. Dissociation "Chemin d'Accès en Face" vs "Vraie Route" (`[16]` Table B, `[18]` & `[52]`)

En milieu urbain dense (comme Uccle ou Bruxelles), un bâtiment est fréquemment séparé de sa véritable rue d'adresse (`residential`, `tertiary`, `secondary`, `primary`) par un chemin piétonnier de jardin, une piste cyclable latérale ou une allée de parking (`footway`, `path`, `cycleway`, `service`, `track`, `steps`).

### A. Capture Exhaustive dans la Table A et dans `facing_segments` (Table B de `[16]`)
* Le lancer de rayons H3 Res 14 ne s'arrête pas aveuglément au seul chemin piétonnier : tous les segments touchés par le bâtiment sont enregistrés dans la collection `facing_segments` (`STRUCT[]`).
* Chaque élément de `facing_segments` conserve son propre couple `(segment_id, segment_class, distance_pass)`. Ainsi :
  * Le chemin piétonnier ou la voie de service immédiate y figure avec `distance_pass = 1`.
  * La "vraie route" carrossable située juste derrière le trottoir/jardin y figure avec `distance_pass = 2` (ou `3`).

### B. Élection du `best_segment_id` vs Calcul de `best_pass` dans la Table B (`[16]`)
* **Sélection hiérarchique de `best_segment_id`** :
  * Pour élire `best_segment_id`, l'algorithme applique une priorité hiérarchique qui privilégie les **vraies routes carrossables/nommées** (`primary`, `secondary`, `tertiary`, `residential`, `living_street`, `unclassified`) par rapport aux voies mineures ou d'accès interne (`service`, `footway`, `path`, `cycleway`, `steps`, `track`).
  * Par conséquent, même si un chemin (`footway` ou `service`) est touché en Passe 1, c'est la **vraie route** (touchée en Passe 2 ou 3) qui est élue dans `best_segment_id`.
* **Comportement dans `[18] build_super_entity_store`** :
  * Cette dissociation permet à `[18]` de qualifier finement la réconciliation via `topology_status` :
    * `CONFIRMED_PRIMARY` / `CONFIRMED_SECONDARY_CORNER` lorsque l'adresse et la façade sur voirie principale concordent.
    * `DIVERGENT_SERVICE_ACCESS` lorsque le bâtiment est physiquement bordé par une voie de `service` / `footway` au plus près, tout en étant rattaché fonctionnellement à sa rue principale.

### C. Impact dans `[51] build_context_store_res10` et `[52] build_wide_feature_table_res11`
* **Qualificatifs de voirie (`is_face_to_residential`, `is_facing_road_with_tram`, `is_facing_road_with_bus`)** :
  * Ces indicateurs inspectent les segments de `facing_segments` (et le segment principal élu). Ainsi, la présence d'un `footway` ou d'une allée de `service` en Passe 1 **ne masque jamais** la vraie route résidentielle ou la ligne de bus/tram située en Passe 2 : `is_face_to_residential` vaut bien `true`.
* **Point d'attention architectural (noté pour évolution future)** :
  * Selon que `best_pass` dans la Table B est défini comme le `MIN(distance_pass)` global de `facing_segments` (incluant le chemin en Passe 1) ou comme la passe spécifique du `best_segment_id` élu (la vraie route en Passe 2), l'indicateur `has_pass_1..4` dans `[52]` reflète soit la proximité au premier tronçon quel qu'il soit, soit la distance stricte à la voirie principale.
  * *Piste d'évolution conservée en réserve* : distinguer explicitement `best_road_pass` (passe du `best_segment_id` carrossable) et `min_access_pass` (passe minimale tous chemins confondus).