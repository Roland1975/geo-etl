# docs/missions/57_audit_exhumation_regles_metier_multi_pays.md
# Mission 57 [READ_ONLY] — Audit Forensique & Découpage de l'Étape 1 : Exhumation des Règles Métier vers des CSV Multi-Pays (`v1.62`)
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## 1. Contexte Stratégique & Place de l'Étape 1 dans la Feuille de Route (5 Étapes)

Le projet `geo-etl` (`v1.62`) engage une refonte structurante pour couvrir le **bassin de vie transfrontalier de la Belgique** (extensions frontalières FR, NL, LU, DE : ex. Lille/Hauts-de-France, Maastricht/Zélande, Luxembourg, Aix-la-Chapelle) ainsi que la gestion multi-versions des flux Overture Maps et GTFS.

Cette évolution est séquencée en **5 étapes strictement ordonnées**, verrouillées par un **invariant de non-régression absolu** : tant que toute la plomberie n'est pas validée, le périmètre de référence **`brussels`** (`EPSG:3812` Belgian Lambert 2008, `release=2026-10-21.0`, `gtfs=20261002`, `toi=brussels`) reste l'oracle unique (**`Delta_Rows = +0` sur 20/20 étapes** et parité stricte des KPIs). Le passage à un CRS pan-européen, aux nouvelles archives GTFS et aux périmètres multi-pays n'interviendra qu'à l'Étape 5.

1. **Étape 1 (PRÉREQUIS BLOQUANT — objet de cet audit)** : Exhumation de toutes les règles métier enfouies dans le code (`core/`, `executors/`, `tools/`, `core/sql/`) vers des référentiels CSV versionnés (`config/csv/*_cfg.csv`) prêts pour le multi-pays (`country_iso2` avec repli explicite `*`), sans modification du comportement fonctionnel sur la Belgique (`Delta_Rows = +0` sur `brussels`).
2. **Étape 2 — Paramétrage temporel GTFS & Catalogue Multi-GTFS** : Externalisation de la date de référence (`gtfs_ref_date`) et de l'heure de référence (`gtfs_ref_time`, actuellement figée à `08:30` mardi hors congés scolaires) dans `.ini` / CSV, puis gestion multi-opérateurs et multi-versions mensuelles révocables.
3. **Étape 3 — Cache Valhalla & Isochrones révocables et partitionnés (`H3 Res 6`)** : Découplage du `toi` actif (`toi_brussels` dans `.ini`) par indexation spatiale `(graph_hash, profile_version, h3_res6)` avec pointeur `active` révocable permettant d'itérer ou de revenir en arrière sans invalider le cache lors d'un changement de périmètre.
4. **Étape 4 — DAG `OVERTURE_*` & Orchestration *N*-DAG** : Encapsulation de `fetch_overture` dans un 3e DAG (`OVERTURE_<TS>_<release>_<dataset>`) avec diff automatique schéma/statistiques et promotion atomique dans `00_global.ini`.
5. **Étape 5 — Ouverture Multi-Pays (bassin transfrontalier)** : Activation des `dataset` BBOX élargis (halo frontalier), alimentation des lignes `FR`/`NL`/`LU`/`DE` dans les CSV métier, ajout des feeds GTFS voisins et évaluation du CRS pan-européen.

**Pourquoi l'Étape 1 est un prérequis indispensable :** tant que des nomenclatures belges (`BOSA`, rues `fr`/`nl`, catégories POI, règles lexicales d'hygiène, abaques de hauteur/étages du bâti, pondérations `stratum`, hiérarchies `L1..L5`) restent codées en dur dans les requêtes SQL ou les modules Python, il est impossible d'ouvrir le pipeline aux zones frontalières (`FR`/`NL`/`LU`/`DE`) ou d'automatiser les cycles Overture/GTFS sans introduire des biais silencieux ou du code spécifique par pays.

---

## 2. Mode Opératoire (`[READ_ONLY]` — Zéro Mutation du Dépôt)

- **Interdiction absolue de modifier le code, les configs, les SQL, les tests ou les YAML** : cet OM s'exécute en mode diagnostic pur (`MODE: READ_ONLY`). L'arbre Git (`git status --porcelain`) doit rester strictement propre du début à la fin.
- **Livrable unique** : rédiger un rapport forensique complet, sourcé au niveau `fichier:ligne`, dans `final_report.md` (copie éventuelle dans `tmp/audit_etape1_exhumation_csv.md` hors suivi Git autorisée, sans toucher aux fichiers suivis).
- **Méthode d'investigation** : inspecter exhaustivement `core/`, `core/sql/`, `executors/`, `tools/`, `config/ini/`, `config/csv/` et `docs/v1.62/yaml/` (sans se limiter aux seules poches déjà connues).

---

## 3. Périmètre d'Exploration Forensique (3 Axes)

### Axe A — Cartographie Exhaustive des Poches Métier Enfouies (Candidates CSV)
Recenser **chaque règle métier codée en dur** (expressions régulières, listes de catégories, seuils numériques, coefficients, heuristiques géométriques, mappings de colonnes linguistiques, règles d'inférence ou de repli), en couvrant au minimum les familles suivantes **et toute autre poche découverte lors du balayage** :

1. **Règles métier des variables & `stratum` / routage** :
   - Vérifier ce qui est déjà dans `routing_tuples_cfg.csv` / `filter_entity_store_cfg.csv` vs ce qui subsiste en dur dans `core/sql/` (`prep_origins_res11`, `build_pyramid_poles_nms`, `prep_targets_*`, `route_valhalla_sparse_res11`, `backprop_tt_edges_res12`, `compute_tt_matrix_res12`, `build_wide_feature_table_res12`) et `core/logic_*.py`.
2. **Mapping des catégories POI $\rightarrow$ typologie d'usage bâtiment** :
   - Notamment les `60+` catégories POI de `core/sql/snap_facade_entities_res12/03_bosa_3d_and_final_tables.sql` et toute table de correspondance analogue ailleurs.
3. **Regex d'hygiène lexicale & normalisation d'adresses multilingues** :
   - Regex d'inclusion/exclusion par catégorie dans `core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql` (`town_hall`, `government_office`, `hospital`, `grocery_store`, etc.).
   - Extraction, nettoyage, déduplication et formatage des adresses et noms (`street_fr`, `street_nl`, `misc.*`, `names.*`) dans `core/logic_filter_entity_store.py`, `03_bosa_3d_and_final_tables.sql`, `build_road_magnets_res12`, etc. (identifier les adhérences `fr`/`nl`/`BOSA` bloquantes pour `de`, `lb`, `nl`, `fr`).
4. **Calcul de la hauteur du bâti, des étages & volumes 3D** :
   - Localiser tous les calculs de `height`, `num_floors`, hauteur d'étage par défaut, plafonds/planchers, inférence de volume ou surface utile selon l'usage du bâtiment (`snap_facade_entities_res12`, `compute_local_nuisances_res12`, `build_daas_index_res12`, `build_wide_feature_table_res12`, etc.).
5. **Hiérarchies administratives (`L1..L5`), nuisances, DaaS & autres poches cachées** :
   - Inspecter `build_division_store`, `compute_local_nuisances_res12`, `build_daas_index_res12`, `build_road_magnets_res12` et `filter_entity_store.ini` (clés historiques `*_filter_values` dupliquant le CSV) pour relever toute règle liée à la structure territoriale belge ou à des seuils métier non externalisés.

Pour **chaque poche identifiée**, documenter précisément :
- **Identifiant & Titre** ;
- **Localisation exacte** (`chemin/fichier:ligne_debut-ligne_fin` + extrait synthétique de la logique) ;
- **Adhérence Belgique / mono-pays** (pourquoi cela casse ou biaise en `FR`/`NL`/`LU`/`DE`) ;
- **Schéma du CSV cible proposé** (`config/csv/<nom>_cfg.csv`, colonnes typées, clé primaire, colonne de portée `country_iso2` avec repli explicite `*`, et stratégie d'injection SQL via `tmp_cfg_*` conformément à `[GLOBAL-ARC-25]` et `[REG-VAL-05]`).

### Axe B — Pré-Diagnostic des Ponts vers les Étapes 2, 3 et 4 (Vérification Factuelle)
Afin de garantir que le design des CSV de l'Étape 1 prépare proprement les étapes suivantes sans impasses :
1. **GTFS (`Étape 2`)** : relever les emplacements exacts de la date de référence (`ref_date` / `gtfs_ref_date` dans `.ini`) et du filtre horaire (`08:30` ou fenêtre équivalente dans `tools/build_transit_baseline.py`, `tools/mixins/build_transit_baseline/*` et `config/ini/`).
2. **Cache Valhalla & Isochrones (`Étape 3`)** : relever exactement comment `toi_brussels` / `dataset` / `graph_hash` conditionnent `valhalla_cache` et les masques d'isochrones (`exec_valhalla_cache.py`, `exec_valhalla_isochrone_mask.py`, `tools/build_valhalla_isochrones.py`, `config/ini/`).
3. **Overture (`Étape 4`)** : relever les points d'entrée actuels de `tools/fetch_overture.py` et des cibles `Makefile` associées.

### Axe C — Découpage de l'Implémentation de l'Étape 1 en $N$ Sections (1 Section = 1 OM Ciblé)
Diviser l'implémentation complète de l'Étape 1 en **$N$ sections séquentielles et autonomes**, conçues pour que **chaque section fasse l'objet d'un OM `WRITE_COMMIT` dédié** (`OM 58`, `OM 59`, ..., `OM 58+N-1`).

Chaque section proposée dans le rapport doit respecter impérativement les contraintes suivantes :
- **Taille calibrée** : périmètre chirurgical (`<= 8` à `12` fichiers touchés par OM, respect strict des plafonds fractals `make budget` : Python `core/` `<= 350L`, `tools/` & `tests/` `<= 250L`, SQL `<= 120L`, YAML specs `<= 45L`, `NEAR < 85%`).
- **Indépendance & Ordonnancement sans conflit** : définir l'ordre d'exécution optimal (du socle CSV/loader vers les étapes aval du DAG `iso`) et les dépendances éventuelles entre sections.
- **Contrat d'entrée/sortie de chaque futur OM** :
  1. Fichiers CSV créés ou enrichis (`config/csv/*_cfg.csv`) + mise à jour du validateur SSOT 16-CSV (`mixin_csv_sovereignty_auditor.py`, passage à `16+K` CSV).
  2. Fichiers Python / SQL / YAML / Tests modifiés (`fichier:fonction/requête`).
  3. Sondes à sec (`make sql-probe`) et tests unitaires discriminants (`pytest`) à ajouter.
  4. **Critère d'acceptation bloquant** : `make check-q` (`4/4 OK`) + rejeu iso-périmètre sur Bruxelles (`make activate aliases="0-100" release=2026-10-21.0 dataset=brussels toi=brussels && make etl`) avec **`Delta_Rows = +0` sur 20/20 étapes** et comparaison `make capsule-inspect` verte.
- **Estimation de charge** : nombre de fichiers impactés et durée estimée d'exécution par OM (`inv` + `run` + `make etl`), afin de planifier efficacement les prochains lots nocturnes.

---

## 4. Structure Attendue du Rapport Final (`final_report.md`)

1. **Synthèse Exécutive & Chiffrage Global de l'Étape 1** (nombre total de poches exhumées, nombre de nouveaux CSV `*_cfg.csv`, nombre $N$ d'OMs d'implémentation recommandés).
2. **Inventaire Détaillé des Poches Métier Enfouies** (tableau maître + fiches techniques `fichier:ligne` + proposition de schéma CSV `country_iso2` pour chaque poche).
3. **Vérification Factuelle des Adhérences Étapes 2–4** (localisation exacte `gtfs_ref_date` / `08:30`, couplage `toi_brussels` dans cache/isochrones, `fetch_overture`).
4. **Plan Directeur des $N$ Sections d'Implémentation (Spécification des Futurs OMs `58` à `58+N-1`)** : pour chaque section `S1..SN`, fiche complète prête à être convertie en OM `WRITE_COMMIT` (objectif, fichiers cibles, schéma CSV, invariants SSOT, critère `Delta_Rows = +0`).
5. **Recommandations d'Ordonnancement Batch** (regroupement en lots `batch-plan` optimaux pour exécution autonome).