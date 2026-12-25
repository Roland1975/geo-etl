# docs/missions/006_plan_medium_tests_templates_et_ux_portails.md
# Mission 006 [READ_ONLY_PLAN] — Audit Tests Pytest, Templates Jinja & UX Portails
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : auditer la couverture et la rapidité de la suite `pytest` (`[BUILDER-DEVEX-01]`), la qualité HTML/CSS/JS et l'accessibilité des `11` gabarits Jinja2 `config/templates/site/*` et assets `config/static/*`, ainsi que la lisibilité UX des pages `PRO_FULL`/`FREE_SAMPLE` et la cohérence `[BUILDER-SITE-02]` de `config/site_public_catalog.yaml` et des `2` sorties canoniques.

## Faits & Mesures
- Périmètre audité en lecture seule : `6` suites `tests/test_BUILDER_*.py` et helpers (`tests/site_audit_helpers.py`, `tests/devex_contract_helpers.py`, `TEST <= 300 L`, `conftest.py <= 60 L`, objectif `near=0, over=0` en relais de l'OM `005` et synchro pre-flight `om_targets` via l'OM `001`), `11` templates `config/templates/site/*`, `config/static/*` (dont logo JPEG stdlib `720x200` `config/static/img/logo.jpeg`), `config/site_public_catalog.yaml` (`3` `PRO_FULL` : `benelux-fr-de`, `belgium-national`, `luxembourg-greater-region` ; `2` `FREE_SAMPLE` : `brussels-uccle`, `arlon-lux-border`), guides `snake_case` (`docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`) et sorties `data/isfyou-builder/dist/public/` et `data/isfyou-builder/dist/datarade/{release_id}_{build_id}/`.
- Gardes visuels, SEO et CSS vérifiés : logo JPEG stdlib `720x200` (`config/static/img/logo.jpeg`, `core/portal_guards.py`), SEO des `45` pages HTML de mini-portails (`meta description` et `canonical` via `core/mini_portal_rewriter.py`) et purge `.badge-private` dans les `style.css` publics.
- Couple amont actif en lecture seule (`:ro`) lu dynamiquement depuis `config/ini/portal_build.ini` et `meta_prompt.yaml` : `(v1.03.01, b775-lot327.2)` ; contraintes : `0` mutation `/site_out`, `0` commande `git`, `0` accès AWS, `0` outil parent `geo-etl`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant les améliorations tests, templates et UX en sous-lots `WRITE_COMMIT` atomiques (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par sous-lot).
- Invariants de cadrage : respect absolu de `HANDS_OFF_INI` (`config/ini/portal_build.ini`), bilinguisme strict (`100 % EN` pour HTML/CSS/JS/tests), plafonds fractals `TEST <= 300 L`, `conftest.py <= 60 L` et `near=0, over=0` (relais OM `005` et OM `001` `om_targets`, helpers `tests/site_audit_helpers.py` et `tests/devex_contract_helpers.py`), accessibilité et qualité HTML/CSS/JS (`lang="en"`, landmarks sémantiques `header`/`nav`/`main`/`footer`, `aria-label`, `alt`, `rel="noopener noreferrer"` sur liens externes dont `LinkedIn` dans `partials/footer.html`, contraste thème sombre `#0B1120`/`#22D3EE`, `0` teinte violette, `0` CRS legacy `EPSG:4326`/`WGS84`, logo JPEG stdlib `720x200` `config/static/img/logo.jpeg` via `core/portal_guards.py`, SEO `robots.txt`/`sitemap.xml`/`meta description`/`canonical` sur les `45` pages HTML de mini-portails via `core/mini_portal_rewriter.py` et purge `.badge-private` dans `style.css` public), cohérence `PRO_FULL`/`FREE_SAMPLE` dans `config/site_public_catalog.yaml`, guides `snake_case` (`docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`) et `data/isfyou-builder/dist/{public,datarade/{release_id}_{build_id}}/`, `0` mutation `/site_out`, `0` commande `git`, `0` accès AWS, `0` outil parent `geo-etl`, et `0` token legacy.

## Pistes d'Exploration
- Fichiers candidats : `tests/test_BUILDER_*.py`, `tests/conftest.py`, `tests/mixin_builder_fixture.py`, `tests/site_audit_helpers.py`, `tests/devex_contract_helpers.py`, `config/templates/site/**/*`, `config/static/**/*`, `config/static/img/logo.jpeg`, `config/site_public_catalog.yaml`, `core/mini_portal_rewriter.py`, `core/portal_guards.py`, `core/mixins/builder_public/*`, `core/mixins/builder_datarade/*`, `docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`.
- Commandes lecture seule : `make help`, `make check-q`, `make audit-public` (`--audit-only`, `0` rsync, `0` mutation `/site_out`), lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, vérification `make check-q`, sonde lecture seule `make audit-public` (`--audit-only`, `0` rsync, `0` mutation `/site_out`) et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
