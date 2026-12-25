# docs/missions/002_plan_high_mise_a_niveau_release_geo_etl.md
# Mission 002 [READ_ONLY_PLAN] — Plan de Mise à Niveau Contrôlée du Couple Amont geo-etl
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : orchestrer une montée de version contrôlée vers un nouveau couple amont officiel verrouillé `(release_id, build_id)` produit par `geo-etl`, en vérifiant les manifestes et empreintes SHA-256 croisés sans jamais recourir à un pointeur dynamique `latest` (interdiction absolue de `latest`).

## Faits & Mesures
- Couple amont scellé de référence (`:ro`) : `data/pins/{release_id}/release.json`, `data/common/{release_id}_{build_id}/common_manifest.json`, `data/ssot/{build_id}/ssot_manifest.json` (actuellement `(v1.03.01, b775-lot327.2)`).
- Alignement post-montée & gardes `audit-public` : parité de `README.md` et des `3` guides `snake_case` (`docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`), relais OM `001` (synchro pre-flight `om_targets`) et OM `005` (hygiène AST/fractales `near=0, over=0`), et continuité des gardes SEO `45` mini-portails (`meta description`/`canonical`), purge `.badge-private` (`core/mini_portal_rewriter.py`) et logo JPEG stdlib `720x200` (`core/portal_guards.py`).
- Règle `HANDS_OFF_INI` : toute mise à jour de `config/ini/portal_build.ini` exige une dérogation explicite et bornée de l'opérateur ; `0` commande `git`, `0` accès AWS, `0` écriture dans `/app/data/{common,pins,ssot}/`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant la mise à niveau du couple `(release_id, build_id)` en sous-lots `WRITE_COMMIT` atomiques (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par sous-lot).
- Invariants de cadrage : validation Fail-Fast 3-voies `release.json` (`release_pin_v1`, `status=RELEASE`, format `release_id` `vX.XX`/`vX.XX.YY`) <-> `common_manifest.json` (`common_release_v1`) <-> `ssot_manifest.json` (`bundle_sha256` croisés), parité Fail-Fast des métadonnées additives (`origin_dag`, `change_reason`, `promotion_mode`), certification Stage 40 (`PASS`/`CERTIFIED_COMMERCIAL`/`exit_code=0`), intégrité des `14` fichiers, résolution des `5` `route_id` (`commercial_portal_routing_cfg.csv`), calcul dynamique `gtfs_operators_count`, interdiction absolue de tout alias `latest` (jamais `latest`), alignement documentaire post-montée (`AGENTS.md`, `meta_prompt.yaml`, `README.md`, `docs/guides/public_portal.md`, `docs/guides/datarade_editorial_kit.md`, `docs/guides/devex_qa_and_harness.md`, `docs/ssot/yaml/specs/`, `docs/missions/001..007_*.md`), relais OM `001` (`om_targets`) et OM `005` (`near=0, over=0`), préservation des sorties exclusives `build-public` et `build-datarade`, continuité des gardes `make audit-public` (SEO `45` mini-portails `meta description`/`canonical`, purge `.badge-private` dans `core/mini_portal_rewriter.py`, logo JPEG stdlib `720x200` dans `core/portal_guards.py`) et dry-run strict `make publish-public apply=0`.

## Pistes d'Exploration
- Fichiers candidats : `config/ini/portal_build.ini` (sous dérogation bornée `HANDS_OFF_INI`), `core/mixins/builder_sources/mixin_builder_sources.py`, `core/mini_portal_rewriter.py`, `core/portal_guards.py`, `AGENTS.md`, `meta_prompt.yaml`, `README.md`, `docs/guides/*.md`, `docs/ssot/yaml/specs/*.yaml`, `docs/missions/001..007_*.md`, `tests/devex_contract_helpers.py`, `tests/site_audit_helpers.py`, `tests/test_BUILDER_ARCH_01_config_and_sources.py`, `tests/test_BUILDER_DEVEX_01_harness_and_om_contracts.py`, `tests/mixin_builder_fixture.py`.
- Commandes lecture seule : `make help`, `make audit-public`, lecture `/app/tmp/repo_tree.txt`, lecture `:ro` de `data/pins/`, `data/common/` et `data/ssot/`.

## Validation
- `make help`, contrôle d'intégrité croisée des manifestes `:ro`, vérification des cibles `make check-q` et `make audit-public`, et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
