# docs/missions/007_plan_medium_isolation_etancheite_module.md
# Mission 007 [READ_ONLY_PLAN] — Audit Récurrent d'Isolation & d'Étanchéité du Module
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Périmètre** : cadrage Plan-and-Execute 1-à-N pour `target: isfyou-builder` (`modules/isfyou-builder`, `requires_etl_replay: false`, `0` mutation disque hors rapport `final_report.md`).
- **Enjeu d'architecture** : conduire l'audit récurrent d'isolation, de sécurité conteneur et d'étanchéité monorepo (`[GLOBAL-ARC-31]`, `[TOOL-DEVEX-07]`, `[BUILDER-ARCH-01]`, `[BUILDER-PUB-04]`) sur le code actif, les entrées scellées `:ro` et les distributions statiques afin de planifier la fermeture immédiate de tout écart ou angle mort détecté.

## Faits & Mesures
- Couple amont scellé actif en lecture seule (`:ro`) : `(v1.03.01, b775-lot327.2)` dans `data/pins/`, `data/common/` et `data/ssot/` (`0` écriture amont, interdiction absolue de `latest`, jamais `latest`).
- Hygiène conteneur et monorepo : `0` `git`, `0` import ou outil `geo-etl` ou `orchestrator`, `0` accès AWS (`0` `aws-cli`, `0` `~/.aws`, `0` `AWS_*`, `0` `docker.sock`), règle `HANDS_OFF_INI` sur `config/ini/portal_build.ini`.
- Confinement d'écriture et audit IP public : sorties exclusives dans `data/isfyou-builder/dist/{public,datarade}/`, étanchéité `/site_out` (`tools/publish_public.py`), `make audit-public` en `--audit-only` (`0` `.badge-private`, `0` chemin hôte ou `symlink`, logo JPEG stdlib `720x200` via `core/portal_guards.py`), couverture AST via `tests/ast_guard_helpers.py` et cible fractale `near=0, over=0` vérifiée par lecture `/app/tmp/repo_tree.txt`.

## Rapports Sources
- N/A

## Objectif & Invariants
- Émettre un manifeste `AUTO_PLAN_MANIFEST` découpant le durcissement d'isolation et d'étanchéité en missions atomiques `WRITE_COMMIT` (`target: isfyou-builder`, `<= 12` fichiers hors `docs/`, `0 OVER`, `near=0, over=0`, `requires_etl_replay: false`, `validation_cmd: make check-q`, 1 axe technique par mission).
- Invariants d'étanchéité : `0` `git`, `0` import/outil `geo-etl` ou `orchestrator`, `0` accès AWS (`0` `aws-cli`, `0` `~/.aws`, `0` `AWS_*`, `0` `docker.sock`), lecture strictement `:ro` de `data/pins/`, `data/common/` et `data/ssot/` avec interdiction absolue de `latest` (jamais `latest`), confinement strict d'écriture dans `data/isfyou-builder/dist/{public,datarade}/` et étanchéité `/site_out` (`tools/publish_public.py`, `0` `rsync` en audit), respect `HANDS_OFF_INI` (`config/ini/portal_build.ini`), confinement IP public (`make audit-public` en `--audit-only`, `0` `.badge-private`, `0` chemin hôte ou `symlink`, logo JPEG stdlib `720x200` dans `core/portal_guards.py`), couverture AST complète (`tests/ast_guard_helpers.py`, `tests/test_BUILDER_ARCH_01_isolation_and_ast_guards.py`, `tests/test_BUILDER_PUB_04_publish_and_ip_guard.py`) et parité `/app/tmp/repo_tree.txt` (`near=0, over=0`).

## Pistes d'Exploration
- Fichiers candidats : `config/settings.py`, `config/ini/portal_build.ini` (`:ro`, `HANDS_OFF_INI`), `core/base_builder.py`, `core/portal_guards.py`, `core/mini_portal_rewriter.py`, `core/mixins/`, `tools/publish_public.py`, `Makefile`, `makefiles/*.mk`, `tests/ast_guard_helpers.py`, `tests/test_BUILDER_ARCH_01_isolation_and_ast_guards.py`, `tests/test_BUILDER_PUB_04_publish_and_ip_guard.py`.
- Commandes lecture seule : `make help`, `make audit-public` (`--audit-only`), `make check-q`, lecture `/app/tmp/repo_tree.txt`, inspection `:ro` de `data/pins/`, `data/common/` et `data/ssot/`.

## Validation
- `make help`, `make audit-public` (`--audit-only`, `0` écriture `/site_out`), vérification `make check-q` et validation structurelle de `AUTO_PLAN_MANIFEST` (`0` mutation disque hors `final_report.md`).
