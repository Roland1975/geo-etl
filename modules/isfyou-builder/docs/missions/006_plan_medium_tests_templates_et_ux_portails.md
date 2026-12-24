# docs/missions/006_plan_medium_tests_templates_et_ux_portails.md
# Mission 006 [READ_ONLY_PLAN] — Audit Tests Pytest, Templates Jinja & UX Portails
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : auditer la couverture et la rapidité de la suite `pytest` (`[BUILDER-DEVEX-01]`), la qualité HTML/CSS/JS et l'accessibilité des `11` gabarits Jinja2 `config/templates/site/*` et assets `config/static/*`, ainsi que la lisibilité UX des pages `PRO_FULL`/`FREE_SAMPLE` et la cohérence `[BUILDER-SITE-02]` de `config/site_public_catalog.yaml` et des `2` sorties canoniques.

## Faits & Mesures
- Périmètre audité en lecture seule : `6` suites `tests/test_BUILDER_*.py` (`TEST <= 300 L`, `conftest.py <= 60 L`, vigilance fichiers `!NEAR` au seuil `>= 85 %` dans `/app/tmp/repo_tree.txt`), `11` templates `config/templates/site/*`, `config/static/*`, `config/site_public_catalog.yaml` (`3` `PRO_FULL` : `benelux-fr-de`, `belgium-national`, `luxembourg-greater-region` ; `2` `FREE_SAMPLE` : `brussels-uccle`, `arlon-lux-border`), et sorties `data/isfyou-builder/dist/public/` et `data/isfyou-builder/dist/datarade/{release_id}_{build_id}/`.
- Couple amont actif en lecture seule (`:ro`) lu dynamiquement depuis `config/ini/portal_build.ini` et `meta_prompt.yaml` : `(v1.03.01, b775-lot327.2)` ; contraintes : `0` mutation `/site_out`, `0` commande `git`, `0` accès AWS, `0` outil parent `geo-etl`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant les améliorations tests, templates et UX en sous-lots `WRITE_COMMIT` atomiques (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par sous-lot).
- Invariants de cadrage : respect absolu de `HANDS_OFF_INI` (`config/ini/portal_build.ini`), bilinguisme strict (`100 % EN` pour HTML/CSS/JS/tests), plafonds fractals `TEST <= 300 L` et `conftest.py <= 60 L`, accessibilité et qualité HTML/CSS/JS (`lang="en"`, landmarks sémantiques `header`/`nav`/`main`/`footer`, `aria-label`, `alt`, `rel="noopener noreferrer"` sur liens externes dont `LinkedIn` dans `partials/footer.html`, contraste thème sombre `#0B1120`/`#22D3EE`, `0` teinte violette, `0` CRS legacy `EPSG:4326`/`WGS84`, SEO `robots.txt`/`sitemap.xml`/métadonnées), cohérence `PRO_FULL`/`FREE_SAMPLE` dans `config/site_public_catalog.yaml` et `data/isfyou-builder/dist/{public,datarade/{release_id}_{build_id}}/`, `0` mutation `/site_out`, `0` commande `git`, `0` accès AWS, `0` outil parent `geo-etl`, et `0` token legacy.

## Pistes d'Exploration
- Fichiers candidats : `tests/test_BUILDER_*.py`, `tests/conftest.py`, `tests/mixin_builder_fixture.py`, `config/templates/site/**/*`, `config/static/**/*`, `config/site_public_catalog.yaml`, `core/mixins/builder_public/*`, `core/mixins/builder_datarade/*`.
- Commandes lecture seule : `make help`, `make check-q`, `make audit-public` (`--audit-only`, `0` rsync, `0` mutation `/site_out`), lecture `/app/tmp/repo_tree.txt`.

## Validation
- `make help`, vérification `make check-q`, sonde lecture seule `make audit-public` (`--audit-only`, `0` rsync, `0` mutation `/site_out`) et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
