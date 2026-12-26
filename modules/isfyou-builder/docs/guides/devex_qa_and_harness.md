# Guide Opérateur — DevEx, QA Autonome & Harnais Agentique (`v1.03.01`)

Ce guide documente le harnais conteneur autonome, le tollgate QA, l'orchestration multi-cibles côté hôte, le catalogue des `7` OM génériques, la matrice SSOT interne et les règles d'étanchéité de `modules/isfyou-builder` (`[BUILDER-DEVEX-01]`, `[BUILDER-ARCH-01]`, `[GLOBAL-ARC-31]`, `[TOOL-DEVEX-07]`) sur le couple amont scellé `(v1.03.01, b775-lot327.2)`.

---

## 1. Cibles `Makefile` & QA Autonome (`100 %` Conteneur)

Toutes les opérations de build, d'audit et de QA s'exécutent nativement dans le conteneur `isfyou-builder` (`/app`, `PYTHON := python3`, `0` `docker exec`) via `Makefile` et `makefiles/{00_helpers,01_build,02_publish}.mk`.

### Les `11` cibles exposées par `make help`

| Cible | Définition | Rôle |
| :--- | :--- | :--- |
| `make help` | `00_helpers.mk` | Affiche l'aide groupée des cibles `Makefile`. |
| `make build-public [json=0\|1]` | `01_build.mk` | Génère atomiquement `data/isfyou-builder/dist/public/`. |
| `make build-datarade [json=0\|1]` | `01_build.mk` | Génère et scelle `data/isfyou-builder/dist/datarade/v1.03.01_b775-lot327.2/`. |
| `make build-all [json=0\|1]` | `01_build.mk` | Exécute les deux cibles canoniques (`build-public` puis `build-datarade`). |
| `make audit-public [src=dir]` | `02_publish.mk` | Audite le confinement IP, le contenu et les liens de `dist/public/` sans `rsync`. |
| `make publish-public [apply=0\|1]` | `02_publish.mk` | Audite puis synchronise `dist/public/` vers `/site_out` (`apply=0` dry-run par défaut). |
| `make mypy` | `00_helpers.mk` | Analyse statique de typage `mypy` (`mypy.ini`, Python 3.11, exclut `^data\|^tmp`). |
| `make test [k=expr]` | `00_helpers.mk` | Exécute la suite `pytest` (`pytest.ini`, `testpaths = tests`, filtre optionnel `k=`). |
| `make check-q` | `00_helpers.mk` | Tollgate QA combiné obligatoire (`mypy` + `pytest`, `exit=0`). |
| `make tree` | `00_helpers.mk` | Génère l'arbre déterministe du module dans `tmp/repo_tree.txt`. |
| `make clean` | `00_helpers.mk` | Purge `.mypy_cache`, `.pytest_cache` et `__pycache__` (préserve `tmp/` et `data/`). |

### Commandes QA de référence

```bash
make check-q                           # Tollgate QA complet (mypy Python 3.11 + pytest)
make test k=BUILDER_DEVEX_01           # Exécution ciblée d'une suite ou d'un test
make audit-public                      # Contrôle IP/contenu/liens sur dist/public/
make audit-public src=custom/dir       # Contrôle ciblé sur un répertoire alternatif
```

> **Note `make tree`** : `make tree` est un utilitaire local d'inventaire destiné à régénérer `tmp/repo_tree.txt` (`excluded=data,tmp,caches,oneshot_oms`, exclusion déterministe de `docs/missions/_archive/`, `docs/missions/0[5-9][0-9]_*` et `docs/missions/[1-9][0-9][0-9]_*`, conservation des OM génériques `001..049`, compacité `<= 215 L`) ; il est volontairement exclu des prompts `docs/prompts/*` et du catalogue d'OM génériques `001..007` (qui consomment `/app/tmp/repo_tree.txt` en lecture seule).

---

## 2. Orchestration Multi-Cibles Côté Hôte (`orchestrator/`)

La séparation entre le conteneur `isfyou-builder` et l'hôte parent `geo-etl` est absolue (`[GLOBAL-ARC-31]`, `[TOOL-DEVEX-07]`) :

- **Dans le conteneur `/app` (`isfyou-builder`)** : édition in-place, `make check-q`, `make build-public`, `make build-datarade`, `make audit-public`, `make publish-public` et lecture seule `:ro` du couple `(v1.03.01, b775-lot327.2)`.
- **Côté hôte parent `geo-etl` (`orchestrator/`)** : planification des lots, contrôle d'étanchéité de périmètre et intégration Git :
  - Planification d'un lot ciblé module (commande hôte uniquement) : `make batch-plan target=isfyou-builder` (`requires_etl_replay: false`).
  - Contrôle d'étanchéité de périmètre : `python3 tools/batch_scheduler.py check-scope --target isfyou-builder`.
  - Commits Git sur le monorepo `geo-etl` et sur le dépôt public `../isfyou-site` : exécutés **exclusivement côté hôte** (zéro binaire Git dans le conteneur).

---

## 3. Catalogue des `7` OM Génériques (`docs/missions/001..007_*.md`) & Harnais KV-Cache

### Catalogue suivi (`001..049`, `7` OM actifs)

| ID | Fichier `docs/missions/` | Mode / Gabarit | Périmètre |
| :--- | :--- | :--- | :--- |
| `001` | `001_plan_high_synchronisation_missions_generiques_module.md` | `READ_ONLY_PLAN` (`om_plan`) | Synchronisation du catalogue générique `001..007` et filtrage `om_targets=`. |
| `002` | `002_plan_high_mise_a_niveau_release_geo_etl.md` | `READ_ONLY_PLAN` (`om_plan`) | Plan de mise à niveau contrôlée du couple amont (anti-`latest`). |
| `003` | `003_plan_medium_synchronisation_ssot_et_specs.md` | `READ_ONLY_PLAN` (`om_plan`) | Synchronisation de la matrice SSOT interne et des tags `[BUILDER-*]`. |
| `004` | `004_read_medium_audit_ip_seo_et_liens_portail.md` | `READ_ONLY` (`om_read`) | Audit IP, SEO et intégrité des liens (`make audit-public`, `0` manifeste). |
| `005` | `005_plan_medium_hygiene_ast_et_fractales.md` | `READ_ONLY_PLAN` (`om_plan`) | Audit AST, plafonds fractals (`near=0, over=0`) et étanchéité monorepo. |
| `006` | `006_plan_medium_tests_templates_et_ux_portails.md` | `READ_ONLY_PLAN` (`om_plan`) | Plan d'évolution tests, gabarits Jinja2 et UX des portails. |
| `007` | `007_plan_medium_isolation_etancheite_module.md` | `READ_ONLY_PLAN` (`om_plan`) | Audit récurrent d'isolation, d'étanchéité monorepo, de confinement `/site_out` et IP (`make audit-public`). |

### Plage one-shot, contrat machine & prompts KV-Cache

- **Filtrage `om_targets` (`001`)** : piloté côté hôte (`orchestrator/`, alignement miroir `001` sur les `3` périmètres `geo-etl`, `modules/isfyou-builder`, `../isfyou-site`), l'OM `001` accepte `om_targets="003,004"` pour restreindre l'audit aux OM désignés ; `om_targets="all"` (ou omis) auto-exclut automatiquement la mission appelante `001` pour auditer effectivement `002..007`, tandis que le ciblage explicite `om_targets="001"` (ou l'inclusion explicite dans une liste) reste maintenu, avec auto-spawn libre de missions atomiques `WRITE_COMMIT` par OM ciblé dans le bloc `isfyou-builder`.

- **Plage one-shot (`050..999`)** : missions manuelles ou auto-spawnées `WRITE_COMMIT` (`max_spawn_depth: 1`), gitignorées, archivées sous `docs/missions/_archive/`, et exclues de manière déterministe de `tmp/repo_tree.txt` (`docs/missions/_archive/`, `docs/missions/0[5-9][0-9]_*`, `docs/missions/[1-9][0-9][0-9]_*`, en-tête `excluded=data,tmp,caches,oneshot_oms`), garantissant la conservation des OM génériques `001..049` et une compacité `<= 215 L`.
- **Contrat machine (`config/agent_harness_contract.yaml`)** : définit les balises `AUTO_PLAN_MANIFEST`, les modes `READ_ONLY` / `READ_ONLY_PLAN` / `WRITE_COMMIT`, l'en-tête 4 lignes + `6` sections canoniques, et le budget de découpage (`<= 12` fichiers hors `docs/` normatif, Fail-Fast `> 15`).
- **Immuabilité & KV-Cache** :
  - `docs/ssot/prompt_initio.txt` est un gabarit statique **immuable** (`< 2 500 B`).
  - Les `9` prompts `docs/prompts/{om,inv,run}_{read,plan,write}.txt` maintiennent un préfixe statique KV-Cache **`> 85 %`** et **zéro version/build hardcodé** (résolution dynamique par `{release_id}`, `{build_id}`).

---

## 4. Matrice SSOT Interne `BUILDER-*` & Plafonds Fractals (`[BUILDER-ARCH-01]`)

### Matrice SSOT (`docs/ssot/yaml/specs/`) & bijection des `6` suites de tests

`00_document.yaml` indexe `5` spécifications normatives (chacune strictement `<= 45 L`), liées en bijection exacte aux tags `[BUILDER-*]` et aux `6` suites `tests/test_BUILDER_*.py` :

| Spec SSOT (`<= 45 L`) | Suite(s) de tests liée(s) (`tests/`) |
| :--- | :--- |
| `BUILDER-ARCH-01` | `test_BUILDER_ARCH_01_config_and_sources.py`, `test_BUILDER_ARCH_01_isolation_and_ast_guards.py` |
| `BUILDER-SITE-02` | `test_BUILDER_SITE_02_public_render_and_samples.py` |
| `BUILDER-BUILD-03` | `test_BUILDER_BUILD_03_portal_build_and_cli.py` |
| `BUILDER-PUB-04` | `test_BUILDER_PUB_04_publish_and_ip_guard.py` |
| `BUILDER-DEVEX-01` | `test_BUILDER_DEVEX_01_harness_and_om_contracts.py` |

### Plafonds fractals & garde-fous AST

- **Plafonds de lignes (`0 OVER`)** : `PROD <= 350 L` (`config/`, `core/`), `TOOL <= 250 L` (`tools/`), `TEST <= 300 L` (`tests/`), `conftest <= 60 L`, `INI <= 140 L` (`0` commentaire inline), `YAML_SPEC <= 45 L`.
- **Mixins orthogonaux** : chaque classe dans `core/mixins/` expose strictement `1..4` méthodes (`def`).
- **Fail-Fast & configuration stricte** : accès strict `StrictConfig` (`config['clé']`, `0` `config.get()` permissif), règle `HANDS_OFF_INI` sur `config/ini/*.ini`, `0` `raise` nu et exceptions obligatoirement taguées `[BUILDER-*]`.

---

## 5. Étanchéité Conteneur & Confinement IP (`[GLOBAL-ARC-31]`, `[TOOL-DEVEX-07]`)

- **Hygiène conteneur minimale** : `0` binaire `git`, `0` `aws-cli`, `0` montage de secrets ou identifiants cloud, `0` socket Docker.
- **Étanchéité AST monorepo** : `0` import cross-périmètre (`executors`, `geo_etl`, `modules.*`, `boto3`, `pyarrow`, `duckdb`) et `0` mutation de `sys.path`.
- **Consommation `:ro` exclusive** : lecture seule du couple actif `(v1.03.01, b775-lot327.2)` dans `data/{pins,common,ssot}/` (`0` écriture amont).
- **Sorties exclusives & confinement `/site_out`** : uniquement `build-public` (synchronisé à sens unique vers `/site_out` après `make audit-public`) et `build-datarade` (strictement hors dépôt public GitHub Pages).

---

## 6. Références Croisées

- Point d'entrée module : [README.md](../../README.md)
- Portail public EN `isfyou.com` : [public_portal.md](public_portal.md)
- Kit éditorial Datarade : [datarade_editorial_kit.md](datarade_editorial_kit.md)
- Règles métier & sécurité : [AGENTS.md](../../AGENTS.md)
- Contrat de collaboration IA : [meta_prompt.yaml](../../meta_prompt.yaml)
- Contrat machine du harnais : [agent_harness_contract.yaml](../../config/agent_harness_contract.yaml)
