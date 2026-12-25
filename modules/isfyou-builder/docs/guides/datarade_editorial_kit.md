# Guide Opérateur — Kit Éditorial Datarade (`v1.03.01`)

Ce guide documente la validation Fail-Fast du triangle amont scellé (`:ro`), la génération atomique du kit éditorial Datarade (`[BUILDER-ARCH-01]`, `[BUILDER-BUILD-03]`) et la structure du manifeste de scellement `datarade_editorial_manifest.json` pour le couple `(v1.03.01, b775-lot327.2)`.

---

## 1. Validation Fail-Fast du Triangle Amont `:ro` (`[BUILDER-ARCH-01]`)

Avant toute écriture, `BuilderSourcesMixin.resolve_exports_release_dir` et `BuilderSourcesMixin.validate_ssot_snapshot` vérifient intégralement le triangle amont en lecture seule (`0` mutation dans `data/pins/`, `data/common/`, `data/ssot/`) :

### 1.1 Garde-fous d'identifiant & anti-alias
- **Rejet strict de tout alias `latest`** dans `sources.release_id`, `sources.build_id`, les chemins racines (`pins_root_dir`, `common_root_dir`, `ssot_root_dir`), les champs `common_export_rel`, `ssot_snapshot_rel`, `exports.symlink`, `exports.target_rel` et le répertoire résolu.
- **Format `release_id` strict** : regex `^v\d+\.\d{1,2}(?:\.\d{2})?$` (ex. `v1.03.01`).

### 1.2 Contrôle 3-voies du triangle `(v1.03.01, b775-lot327.2)`
1. **Pin de release (`data/pins/v1.03.01/release.json`)** :
   - Vérifie `schema_version=release_pin_v1`, `status=RELEASE`, `release_id=v1.03.01`, `ssot_build_id=b775-lot327.2`, présence non vide de `common_bundle_sha256` et `ssot_bundle_sha256`.
   - Vérifie les métadonnées additives (`origin_dag=exports`, `promotion_mode=PATCH_EXPORTS`, `change_reason`) en parité stricte avec `common_manifest.json`.
   - Résout le lien `exports.symlink` vers `release_v1.03.01/datarade/`.
2. **Bundle commun (`data/common/v1.03.01_b775-lot327.2/common_manifest.json`)** :
   - Vérifie `schema_version=common_release_v1`, `release_id=v1.03.01`, `build_id=b775-lot327.2`, `pins_ref.release_id=v1.03.01`.
   - **Certification Stage 40** : `status=PASS`, `global_status=PASS`, `exit_code=0` (entier strict, non booléen), `release_mode=CERTIFIED_COMMERCIAL`.
   - **Intégrité cryptographique des `14` fichiers** : contrôle taille exacte (`size_bytes`) + empreinte SHA-256 de chaque fichier, puis recomputation du `bundle_sha256` agrégé (`4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489`) en parité avec `release.json`.
   - **Contrôles croisés catalogue** : parité `gtfs_operators_count=13` entre `catalog/gtfs_sources_cfg.csv` (`enabled=true`) et `catalog_summary.gtfs_operators_count` ; validation des `5` routes dans `catalog/commercial_portal_routing_cfg.csv`.
3. **Snapshot SSOT (`data/ssot/b775-lot327.2/ssot_manifest.json`)** :
   - Requis par `sources.require_ssot_snapshot = True`.
   - Vérifie `build_id=b775-lot327.2` et la parité 3-voies du `bundle_sha256` (`29d25dc2ebd29e6621cb7d709cd3307d2e1c5fc83c8cfb7f795752ba2d72cee0`) entre `release.json`, `common_manifest.json` (`ssot_ref.bundle_sha256`) et `ssot_manifest.json`.

---

## 2. Génération `make build-datarade` (`[BUILDER-BUILD-03]`)

```bash
make build-datarade          # exécute: python3 -m tools.build_portal --target datarade
make build-datarade json=1   # sortie JSON machine-lisible
```

- **Destination canonique** : `data/isfyou-builder/dist/datarade/v1.03.01_b775-lot327.2/`.
- **Confinement** : artefact strictement hors dépôt public GitHub Pages (`../isfyou-site`).

---

## 3. Structure du Kit Éditorial (`173` Fichiers Scellés)

Le kit produit sous `data/isfyou-builder/dist/datarade/v1.03.01_b775-lot327.2/` regroupe **`173` fichiers scellés** (plus le manifeste `datarade_editorial_manifest.json`), répartis en 5 répertoires :

| Répertoire | Contenu & Filtres appliqués | Volume (`v1.03.01`) |
| :--- | :--- | :--- |
| `listings/` | `README.md` + `3` paires `<slug>.{json,md}` (`benelux-fr-de`, `belgium-national`, `luxembourg-greater-region`) en `schema_version=datarade_public_listing_v1`, `sku_id=PRO_FULL`, `exposure_mode=PUBLIC_LISTING`. | `7` fichiers (`3` listings `PRO_FULL`) |
| `catalog/` | `DATA_DICTIONARY.csv` (colonne interne `verticals_pipe` supprimée), `PUBLIC_OFFERS_AND_COVERAGE_MATRIX.md`, `territory_boundaries_public.geojson` (filtré strictement aux `5` territoires publics/samples autorisés). | `3` fichiers |
| `samples/` | `2` mini-portails `FREE_SAMPLE` (`brussels-uccle`, `arlon-lux-border`) avec pages HTML réécrites (liens QA -> `qa/`, EULA -> `../../legal/DIRECT_B2B_EULA_TEMPLATE.md`, breadcrumb vers `../../listings/README.md`), assets CSS/JS/SVG et rapports QA `.txt` (`0` Parquet). | `16` pages HTML réécrites (+ assets/SVG/QA `.txt`) |
| `legal/` | `ATTRIBUTION_AND_LICENSES.txt`, `DIRECT_B2B_EULA_TEMPLATE.md`, `PRIVACY_GDPR_STATEMENT.md` (hygiène texte vérifiée). | `3` fichiers |
| `assets/` | Visuels généraux allowlistés (`01_`, `02_`, `03_`, `04_`, `06_`), cartes de couverture `05_map_*` (datasets + samples) et `assets/portal_previews/` filtrés sur les `5` `route_id` autorisés. | `102` fichiers |

---

## 4. Staging Atomique, Audit Fail-Fast & Scellement

`BuilderDataradeMixin.build_datarade_kit` et `_audit_and_seal_datarade_kit` garantissent l'atomicité et l'étanchéité commerciale du kit :

1. **Staging isolé** :
   - Construction intégrale dans un répertoire temporaire voisin `.<release_id>_<build_id>.tmp.<pid>` (`data/isfyou-builder/dist/datarade/.v1.03.01_b775-lot327.2.tmp.<pid>`).
2. **Audit Fail-Fast intégral avant promotion** :
   - **`0` fichier `.parquet` / `.geoparquet`** (`parquet_files_count=0`).
   - **`0` `s3_upload_manifest.json`** et **`0` chemin privé** (`private_offer` ou segment `private`).
   - **Scan texte complet** (`.md`, `.json`, `.csv`, `.geojson`, `.html`, `.txt`, `.svg`, `.css`, `.js`) : `assert_text_hygiene` (`OGC:CRS84`, zéro teinte violette bannie) et `_CONTENT_GUARD_PATTERNS` (`private_offer_hits=0`, `s3_command_hits=0`, zéro SKU vertical privé, zéro référence cloud/credentials).
3. **Scellement `datarade_editorial_manifest.json`** :
   - Écriture atomique de `datarade_editorial_manifest.json` contenant :
     - `schema_version`: `datarade_editorial_kit_v1`
     - `release_id`: `v1.03.01`, `build_id`: `b775-lot327.2`, `drop_date`: `2026-12-09`, `crs`: `OGC:CRS84`, `gtfs_operators_count`: `13`
     - `upstream_triangle`: `release_id`, `build_id`, `common_bundle_sha256`, `ssot_bundle_sha256`, `ssot_available`
     - `guards`: `{parquet_files_count: 0, private_offer_hits: 0, s3_command_hits: 0, status: "PASS"}`
     - `counts`, `file_count` (`173`), `total_bytes`, `bundle_sha256` et la liste exhaustive `files[]` (`path`, `sha256`, `size_bytes`).
4. **Swap atomique & rollback** :
   - Si le répertoire cible existe déjà, déplacement vers `.<release_id>_<build_id>.bak.<pid>` via `os.replace`, puis promotion atomique de `.tmp.<pid>` vers `v1.03.01_b775-lot327.2/`.
   - En cas d'erreur de promotion, restauration automatique depuis `.bak.<pid>` et purge systématique du staging temporaire dans le bloc `finally`.

---

## Références
- Point d'entrée module : [README.md](../../README.md)
- Portail public EN : [public_portal.md](public_portal.md)
