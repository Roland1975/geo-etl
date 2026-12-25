# docs/missions/004_read_medium_audit_ip_seo_et_liens_portail.md
# Mission 004 [READ_ONLY] — Audit Diagnostique Confinement IP, SEO & Liens du Portail
<!-- MODE: READ_ONLY | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_read -->

## Contexte
- **Périmètre** : audit diagnostique pur dans `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`, `0` manifeste requis).
- **Question directrice** : les gabarits Jinja2, les assets statiques et les distributions `data/isfyou-builder/dist/{public,datarade}/` respectent-ils intégralement le confinement IP de `/site_out`, l'hygiène visuelle/CRS, les invariants SEO et la résolution `100 %` des liens relatifs ?

## Faits & Mesures
- Périmètre audité en lecture seule : `config/templates/site/`, `config/static/`, `config/site_public_catalog.yaml`, `core/mini_portal_rewriter.py`, `core/portal_guards.py`, `tools/publish_public.py`, `data/isfyou-builder/dist/public/` et `data/isfyou-builder/dist/datarade/` (lorsqu'existants), couple amont `:ro` `(v1.03.01, b775-lot327.2)`.
- Gardes SEO, CSS et logo vérifiés : `45` pages HTML de mini-portails (`meta description` et `canonical` alignés avec `sitemap.xml` via `inject_mini_portal_seo` dans `core/mini_portal_rewriter.py`), purge de `.badge-private` dans les `style.css` publics (`strip_private_badge_css` dans `core/mini_portal_rewriter.py`), et garde-fou logo JPEG `100 %` stdlib dans `core/portal_guards.py` (`parse_jpeg_dimensions` et `audit_public_logo` : `SOF0`/`SOF1`/`SOF2`, `<= 100 000 B`, `>= 360x100 px`, ratio `[3.4, 3.8]`, asset actif `config/static/img/logo.jpeg` `720x200` de `25 340 B`, master hors Git `data/isfyou-builder/assets_master/logo_master.jpeg`).
- Contraintes : `0` commande `git`, `0` accès AWS, `0` écriture dans `/app/data/` ou `/site_out`, `0` modification du dépôt.

## Rapports Sources
- N/A

## Objectif & Invariants
- Produire un diagnostic factuel vérifié sur disque dans `final_report.md` (aucune modification du dépôt, `0` manifeste `AUTO_PLAN_MANIFEST` requis, `0` commande `git`, `0` accès AWS).
- Invariants à contrôler : `0` fichier `.parquet`/`.geoparquet` dans la sortie publique, scan texte multi-extensions (`0` marqueur `PRIVATE_OFFER`, `V1_PROPTECH..V6_CROSSBORDER`, `AKIA`/`ASIA`, `eu-west-1`, commandes `CLI AWS/S3` ou artefact dev/IDE/Docker/Makefile), `0` CRS legacy (`EPSG:4326`/`WGS84`) et `0` teinte violette, présence et validité SEO (`robots.txt`, `sitemap.xml`, `CNAME`, ainsi que `meta description` et `canonical` alignés avec `sitemap.xml` sur les `45` pages HTML de mini-portails via `core/mini_portal_rewriter.py` / `inject_mini_portal_seo`), absence/purge de `.badge-private` dans les `style.css` publics (`strip_private_badge_css`), garde-fou logo JPEG `100 %` stdlib dans `core/portal_guards.py` (`parse_jpeg_dimensions`, `audit_public_logo`, `SOF0`/`SOF1`/`SOF2`, `<= 100 000 B`, `>= 360x100 px`, ratio `[3.4, 3.8]`, asset actif `config/static/img/logo.jpeg` `720x200` de `25 340 B`, master hors Git `data/isfyou-builder/assets_master/logo_master.jpeg`), résolution `100 %` des liens relatifs HTML et réécriture relative 5 niveaux (`../../../../../`), `3` mini-portails publics `PRO_FULL` (`6` SVG chacun) + `2` samples `FREE_SAMPLE` (`12` SVG chacun) soit `42/42` SVG avec couches `topo-parks`/`topo-roads`, plafond `max_public_asset_bytes` (`1 572 864 B`), intégrité du manifeste scellé `data/isfyou-builder/dist/datarade/{release_id}_{build_id}/datarade_editorial_manifest.json`, préservation intacte des `3` dossiers légaux Datarade `data/{attribution,eula,privacy}/`, et compatibilité QA `make check-q`.

## Pistes d'Exploration
- Fichiers candidats : `config/templates/site/**/*`, `config/static/**/*`, `config/site_public_catalog.yaml`, `core/mini_portal_rewriter.py`, `core/portal_guards.py`, `core/mixins/builder_public/mixin_builder_public.py`, `core/mixins/builder_datarade/mixin_builder_datarade.py`, `tools/publish_public.py`, `tests/site_audit_helpers.py`, `tests/test_BUILDER_SITE_02_public_render_and_samples.py`, `tests/test_BUILDER_BUILD_03_portal_build_and_cli.py`, `tests/test_BUILDER_PUB_04_publish_and_ip_guard.py`.
- Commandes lecture seule : `make help`, `make audit-public` (`--audit-only`, `0` rsync, `0` écriture `/site_out`), `make check-q`, lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, sonde lecture seule `make audit-public` (`--audit-only`, `0` rsync, `0` écriture `/site_out`), vérification de l'absence totale de mutation disque hors `final_report.md` (`0` manifeste) et synthèse structurée des écarts IP/SEO/liens.
