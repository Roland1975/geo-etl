# Guide Opérateur — Portail Public EN `isfyou.com` (`v1.03.01`)

Ce guide documente la génération, la vérification de confinement IP et la publication à sens unique du portail public statique EN `isfyou.com` (`[BUILDER-SITE-02]`, `[BUILDER-BUILD-03]`, `[BUILDER-PUB-04]`) sur le couple amont scellé `(v1.03.01, b775-lot327.2)`.

---

## 1. Couche Déclarative & Identité Visuelle (`[BUILDER-SITE-02]`)

Le rendu du portail public repose sur une couche déclarative stricte :

- **Configuration scellée (`config/ini/portal_build.ini`, règle `HANDS_OFF_INI`)** :
  - Couple amont : `sources.release_id = v1.03.01`, `sources.build_id = b775-lot327.2`, `sources.require_ssot_snapshot = True`.
  - Plafond d'actif statique : `public_scope.max_public_asset_bytes = 1572864` (`1.5 MiB`).
  - Listes blanches territoriales :
    - `public_scope.allowed_public_territories` : `benelux_fr_de_corridor`, `be_national`, `lu_crossborder_basin`.
    - `public_scope.allowed_sample_territories` : `sample_brussels_uccle`, `sample_arlon_lux_border`.
- **Catalogue public SSOT (`config/site_public_catalog.yaml`)** :
  - Déclare les `5` `route_id` publics/samples, tous validés Fail-Fast contre `data/common/v1.03.01_b775-lot327.2/catalog/commercial_portal_routing_cfg.csv` (`target_portal=datarade`, `enabled=true`, correspondance exacte `exposure_mode`, `territory_slug`, `sku_id`).
  - Injecte le KPI dynamique `13 GTFS` (vérifié entre `gtfs_sources_cfg.csv` et `common_manifest.json`).
- **Gabarits Jinja2 (`11` fichiers 100 % EN sous `config/templates/site/`)** :
  - `base.html`, `index.html`, `datasets_index.html`, `dataset_detail.html`, `samples_index.html`, `legal_index.html`, `legal_detail.html`, `partials/header.html`, `partials/footer.html`, `robots.txt`, `sitemap.xml`.
  - Rendu en mode `jinja2.StrictUndefined` avec auto-échappement HTML/XML.
- **Charte & hygiène contractuelle** :
  - Thème sombre institutionnel `#0B1120` (fond) et `#22D3EE` (accent cyan), zéro teinte violette bannie.
  - CRS canonique unique : `OGC:CRS84` (zéro CRS legacy).
  - Politique de confidentialité : `0 PII (GDPR-safe)`.

### 1.1 Garde-fou Logo JPEG Stdlib & Procédure de Régénération (`[BUILDER-PUB-04]`, `[BUILDER-SITE-02]`)

- **Contrat binaire & garde-fou stdlib (`core/portal_guards.py`)** :
  - Parseur `100 %` stdlib Python (`struct` uniquement via `parse_jpeg_dimensions` et `audit_public_logo`, appelés par `audit_public_tree` lors de `make audit-public` et `make publish-public` ; zéro dépendance ajoutée dans `requirements.txt` ni `Dockerfile`).
  - Marqueurs JPEG supportés : `SOF0` (`0xC0`), `SOF1` (`0xC1`) et `SOF2` (`0xC2` progressif) ; rejet Fail-Fast `[BUILDER-PUB-04]` en cas de fichier manquant, non-JPEG, corrompu ou hors seuils.
  - Seuils contractuels sur `assets/img/logo.jpeg` : poids `<= 100 000 B` (`< 100 Ko`), définition `>= 360x100 px`, ratio largeur/hauteur dans `[3.4, 3.8]`.
  - Asset actif versionné : `config/static/img/logo.jpeg` (`720x200 px`, ratio `3.6:1`, `4x` Retina pour affichage `width="180" height="50"` dans `config/templates/site/partials/header.html`, `SOF2` progressif, `25 340 B` sous `100 Ko`).
- **Procédure déterministe de régénération (hors conteneur)** :
  - Source master hors Git (sous `data/`, ignoré) : `data/isfyou-builder/assets_master/logo_master.jpeg` (`3686x1024 px`, `SOF0` baseline, ratio `3.6:1`).
  - Cible versionnée : `config/static/img/logo.jpeg` (`720x200 px`, ratio `3.6:1`, `4x` Retina pour `180x50`, `< 100 Ko`).
  - Exécuter depuis la racine du module **sur l'hôte local** (avec Pillow installé hors conteneur, sans modifier `requirements.txt` ni `Dockerfile`, chemins strictement relatifs au module) :
    ```bash
    python3 -c "from PIL import Image; Image.open('data/isfyou-builder/assets_master/logo_master.jpeg').convert('RGB').resize((720, 200), Image.Resampling.LANCZOS).save('config/static/img/logo.jpeg', format='JPEG', quality=85, optimize=True, progressive=True)"
    ```
  - Valider ensuite dans le conteneur `isfyou-builder` (`/app`) : `make build-public`, `make audit-public` et `make check-q`.

---

## 2. Génération `make build-public` (`[BUILDER-BUILD-03]`)

```bash
make build-public          # exécute: python3 -m tools.build_portal --target public
make build-public json=1   # sortie JSON machine-lisible
```

`BuilderPublicMixin.build_public_site` reconstruit `data/isfyou-builder/dist/public/` de manière atomique *from scratch* (purge préalable du dossier cible puis réécriture complète via `atomic_write_text` avec contrôle d'hygiène texte) :

- **Volume produit (`v1.03.01`)** : **`161` fichiers** au total, dont **`55` fichiers HTML**.
- **Racine & métadonnées techniques** : `CNAME` (`isfyou.com`), `README.md`, `index.html`, `robots.txt`, `sitemap.xml`, `assets/{css,js,img}/`.
- **Couverture `25` `REQUIRED_PUBLIC_FILES`** : garantit la présence de la racine, des pages catalogue (`datasets/`, `samples/`, `legal/`), des 5 entrées de mini-portails et des 3 fichiers légaux bruts Datarade.

---

## 3. Mini-Portails (`3` `PRO_FULL` + `2` `FREE_SAMPLE`) & `42` SVG `v1.03.01`

Les mini-portails interactifs amont (HTML, CSS, JS, SVG et rapports QA `.txt` uniquement — **zéro Parquet copié**) sont intégrés dans `dist/public/` :

| Type | Offre (`slug`) | `route_id` | Entrée générée dans `dist/public/` | Visuels SVG |
| :--- | :--- | :--- | :--- | :---: |
| `PRO_FULL` | `benelux-fr-de` | `dr_corridor_public` | `datasets/benelux-fr-de/portal/index.html` | `6` SVG |
| `PRO_FULL` | `belgium-national` | `dr_be_public` | `datasets/belgium-national/portal/index.html` | `6` SVG |
| `PRO_FULL` | `luxembourg-greater-region` | `dr_lu_cb_public` | `datasets/luxembourg-greater-region/portal/index.html` | `6` SVG |
| `FREE_SAMPLE` | `brussels-uccle` | `dr_sample_brussels_free` | `samples/brussels-uccle/index.html` | `12` SVG |
| `FREE_SAMPLE` | `arlon-lux-border` | `dr_sample_arlon_lux_border` | `samples/arlon-lux-border/index.html` | `12` SVG |

- **Parité `v1.03.01` (`PATCH_EXPORTS`)** : l'ensemble des **`42/42` SVG** (`18` `PRO_FULL` + `24` `FREE_SAMPLE`) embarque les couches basemap **`topo-parks`** et **`topo-roads`** corrigées lors du patch `v1.03.01`.

---

## 4. Réécriture Relative sur 5 Niveaux (`BuilderPublicMixin._copy_and_rewrite_mini_portal`)

Les pages HTML des mini-portails amont sont réécrites pour fonctionner en autonomie complète sous `dist/public/` sans aucun lien absolu ni échappement hors racine :

1. **Profondeur & préfixe racine (`root_prefix = "../" * depth`)** :
   - `samples/<slug>/` : `depth=2` (`root_prefix = "../../"`).
   - `datasets/<slug>/portal/` : `depth=3` (`root_prefix = "../../../"`).
2. **Liens amont sur 4 à 5 niveaux (`../../../../` et `../../../../../`)** :
   - Rapports QA `.txt` (`(?:\.\./){4,5}data/<portal_kind>/<territory_slug>/<sku_id>/`) -> réécrits vers `qa/`.
   - Contrat EULA (`(?:\.\./){4,5}legal/DIRECT_B2B_EULA_TEMPLATE.md`) -> réécrit vers `<root_prefix>data/eula/DIRECT_B2B_EULA_TEMPLATE.md`.
3. **Assets locaux des mini-portails** :
   - `../../../style.css` -> `style.css`
   - `../../../interactive_map.js` -> `interactive_map.js`
   - `../../../assets/` -> `assets/`
4. **Résolution croisée inter-portails & breadcrumbs** :
   - Résolution des liens croisés via `portal_link_map` (`../../../<src_sub>/` -> `<root_prefix><dst_sub>/`).
   - Remapping des index parents (`_PARENT_LINK_MAPS`) et réécriture complète du fil d'Ariane HTML (`<nav class="breadcrumb">`).

---

## 5. Préservation 1:1 des `3` Dossiers Légaux Datarade

Les 3 documents légaux amont sont copiés à l'identique sur les chemins stables attendus par Datarade (`preserve_legal_datarade_paths = True`) et doublés de pages HTML consultables :

| Document | Chemin brut préservé 1:1 (`dist/public/`) | Miroir HTML (`dist/public/`) |
| :--- | :--- | :--- |
| Attribution & Licenses | `data/attribution/ATTRIBUTION_AND_LICENSES.txt` | `legal/attribution/index.html` |
| Direct B2B EULA | `data/eula/DIRECT_B2B_EULA_TEMPLATE.md` | `legal/eula/index.html` |
| Privacy & GDPR Statement | `data/privacy/PRIVACY_GDPR_STATEMENT.md` | `legal/privacy/index.html` |

---

## 6. Audit de Confinement IP & Publication Sens Unique (`[BUILDER-PUB-04]`)

### 6.1 Audit autonome sans `rsync` (`make audit-public`)

```bash
make audit-public                  # exécute: python3 -m tools.publish_public --audit-only
make audit-public src=custom/dir   # audit ciblé d'un répertoire alternatif
```

En mode `--audit-only` (`0` `rsync`, `0` accès à `/site_out`), `PublishPublicTool.audit_public_dist` valide Fail-Fast :
- **Présence intégrale des `25` `REQUIRED_PUBLIC_FILES`**.
- **`FORBIDDEN_PARTS`** : rejet de tout artefact dev/build (`.vscode`, `.devcontainer`, `.dockerignore`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `makefiles`, `missions`, `isfyou-site.txt`, `portal_build.ini`, `.env`).
- **`FORBIDDEN_EXTS`** : rejet strict de `.parquet`, `.geoparquet`, `.gpkg`, `.gz`, `.db`, `.sqlite`, `.pem`, `.key`.
- **Tokens et motifs privés** : blocage des chemins privés (`FORBIDDEN_PRIVATE_TOKENS`) et des contenus commerciaux/cloud interdits (`FORBIDDEN_CONTENT_PATTERNS`).
- **Plafond de taille & hygiène visuelle/CRS** : chaque fichier `<= max_public_asset_bytes` (`1572864` B), respect de `OGC:CRS84` et absence de teinte violette bannie.
- **Garde-fou logo JPEG stdlib (`audit_public_logo`)** : vérifie `assets/img/logo.jpeg` (`<= 100 000 B`, `>= 360x100 px`, ratio `[3.4, 3.8]`, marqueurs `SOF0`/`SOF1`/`SOF2` via `parse_jpeg_dimensions` en stdlib `struct` uniquement).
- **Intégrité des liens HTML (`100 %`)** : tout lien relatif `href`/`src` dans les `55` fichiers HTML doit résoudre dans `dist/public/` sans lien absolu interne, sans échappement de racine ni lien cassé.

Résultat nominal attendu sur `v1.03.01` : `PASS | audited_files=161 | html_files=55`.

### 6.2 Publication sens unique vers `/site_out` (`make publish-public`)

```bash
# 1. Prévisualisation sûre par défaut (DRY-RUN jaune ANSI, zéro écriture cible)
make publish-public
make publish-public apply=0

# 2. Synchronisation effective sur opt-in explicite (LIVE APPLY vert ANSI)
make publish-public apply=1

# Surcharge optionnelle des répertoires
make publish-public apply=0 src=data/isfyou-builder/dist/public dst=/site_out
```

- `publish-public` exécute systématiquement `audit_public_dist` **avant** tout appel `rsync`.
- En mode `apply=1`, la synchronisation exécute `rsync -av --delete --exclude=.git` vers `/site_out` (`../isfyou-site`).
- La revue du diff et le commit/push du dépôt public `../isfyou-site` restent **strictement manuels côté hôte** (zéro commande Git dans le conteneur `isfyou-builder`).

---

## Références
- Point d'entrée module : [README.md](../../README.md)
- Kit éditorial Datarade : [datarade_editorial_kit.md](datarade_editorial_kit.md)
