# docs/missions/002_plan_high_mise_a_niveau_release_geo_etl.md
# Mission 002 [READ_ONLY_PLAN] — Plan de Mise à Niveau Contrôlée du Couple Amont geo-etl
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : orchestrer une montée de version contrôlée vers un nouveau couple amont officiel verrouillé `(release_id, build_id)` produit par `geo-etl`, en vérifiant les manifestes et empreintes SHA-256 croisés sans jamais recourir à un pointeur dynamique `latest` (interdiction absolue de `latest`).

## Faits & Mesures
- Couple amont scellé de référence (`:ro`) : `data/pins/<release_id>/release.json`, `data/common/<release_id>_<build_id>/common_manifest.json`, `data/ssot/<build_id>/ssot_manifest.json` (actuellement `(v1.03, b747-lot320.5)`).
- Règle `HANDS_OFF_INI` : toute mise à jour de `config/ini/portal_build.ini` exige une dérogation explicite et bornée de l'opérateur ; `0` commande `git`, `0` accès AWS, `0` écriture dans `/app/data/{common,pins,ssot}/`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant la mise à niveau du couple `(release_id, build_id)` en sous-lots `WRITE_COMMIT` atomiques (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par sous-lot).
- Invariants de cadrage : vérification Fail-Fast des `bundle_sha256` croisés entre `release.json`, `common_manifest.json` et `ssot_manifest.json`, interdiction stricte de tout alias `latest` (jamais `latest`), alignement documentaire `AGENTS.md`/`meta_prompt.yaml`/`docs/ssot/yaml/specs/`, et préservation des sorties exclusives `build-public` et `build-datarade`.

## Pistes d'Exploration
- Fichiers candidats : `config/ini/portal_build.ini` (sous dérogation bornée `HANDS_OFF_INI`), `core/mixins/builder_sources/mixin_builder_sources.py`, `AGENTS.md`, `meta_prompt.yaml`, `docs/ssot/yaml/specs/*.yaml`, `tests/test_BUILDER_ARCH_01_config_and_sources.py`.
- Commandes lecture seule : `make help`, lecture `/app/tmp/repo_tree.txt`, lecture `:ro` de `data/pins/`, `data/common/` et `data/ssot/`.

## Validation
- `make help`, contrôle d'intégrité croisée des manifestes `:ro`, vérification de la cible `make check-q` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
