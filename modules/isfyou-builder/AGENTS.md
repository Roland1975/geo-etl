# AGENTS.md

Complète `meta_prompt.yaml` avec les règles métier, d'étanchéité monorepo, de confinement IP et de sécurité opposables dans `/app` pour **`modules/isfyou-builder`**.

## [Architecture 3 Périmètres & Étanchéité Monorepo ([GLOBAL-ARC-31])]

1. **`geo-etl` (usine ETL privée parente)** :
   - Conserve exclusivement `OVERTURE`, `INFRA`, `ISO`, `EXPORTS` (`geo-sandbox` Stage 40), l'orchestrateur multi-cibles `orchestrator/` (`make batch-plan target=isfyou-builder`, `tools/batch_scheduler.py`) et l'ensemble des opérations Git sur l'hôte.
   - **Étanchéité AST stricte (`[GLOBAL-ARC-31]`)** : `0` import cross-périmètre entre `geo-etl` et `modules/isfyou-builder` (`0` import `executors`, `geo_etl`, `modules.*`, `0` fuite `sys.path` hors du module ; homonymes locaux `config`/`core`/`tools` autorisés uniquement s'ils existent localement dans le module).
2. **`modules/isfyou-builder` (studio statique Jinja2 privé dans `/app`)** :
   - Opère exclusivement dans son propre périmètre (`modules/isfyou-builder/`) et produit ses artefacts dans `/app/data/isfyou-builder/` (`rw`).
   - Ne duplique jamais la logique ETL, les outils d'audit `geo-etl` ni les workflows Git du dépôt parent.
3. **`../isfyou-site` (`/site_out`, dépôt public GitHub Pages `isfyou.com`)** :
   - **Jamais ouvert dans VS Code** ; strictement pages statiques exportées en sens unique.
   - **Confinement IP absolu** : uniquement HTML/CSS/JS/assets publics légers (`CNAME`, `README.md`, `index.html`, `robots.txt`, `sitemap.xml`, `assets/`, fiches publiques, mini-portails samples, `legal/`, dossiers légaux Datarade `data/{attribution,eula,privacy}/`).
   - **Strictement interdit dans `/site_out`** : `.vscode/`, `.devcontainer/`, `.dockerignore`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `docs/missions/`, tarifs ou fiches internes non publics, GeoParquet/Parquet complets, ou snapshot SSOT `full` de `geo-etl`.

## [Sorties Canoniques Exclusives (`2` cibles)]

1. **`build-public`** : génère le site public statique multi-pages EN dans `/app/data/isfyou-builder/dist/public/`, puis synchronise à sens unique vers `/site_out` (`../isfyou-site`) via `rsync --delete --exclude='.git'` après contrôle anti-fuite (`audit-public`).
2. **`build-datarade`** : génère le kit et les livrables statiques Datarade dans `/app/data/isfyou-builder/dist/datarade/` (hors dépôt public GitHub Pages).
3. Aucune autre sortie de distribution n'est autorisée.

## [Consommation Lecture Seule (`:ro`) du Couple Amont Scellé `(v1.03.01, b775-lot327.2)`]

Toute génération dans `isfyou-builder` consomme exclusivement en lecture seule (`:ro`) le couple amont scellé issu de `geo-etl` :
- **Bundle commun** : `/app/data/common/v1.03.01_b775-lot327.2/` (`common_manifest.json`, `bundle_sha256=4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489`).
- **Pin de release** : `/app/data/pins/v1.03.01/release.json` (`release_id="v1.03.01"`, `common_export_rel="common/v1.03.01_b775-lot327.2"`, `ssot_build_id="b775-lot327.2"`, `promotion_mode="PATCH_EXPORTS"`, `origin_dag="exports"`).
- **Snapshot SSOT** : `/app/data/ssot/b775-lot327.2/` (`ssot_manifest.json`, `bundle_sha256=29d25dc2ebd29e6621cb7d709cd3307d2e1c5fc83c8cfb7f795752ba2d72cee0`).
- **Interdiction de mutation** : `0` écriture dans `/app/data/common/`, `/app/data/pins/` ou `/app/data/ssot/` ; vérifications d'intégrité Fail-Fast au moment du build.

## [Sécurité Conteneur, Isolation AWS & Absence de Git ([TOOL-DEVEX-07])]

- **Hygiène conteneur minimale** : **`0` `aws-cli`**, **`0` montage `~/.aws`**, **`0` `/var/run/docker.sock`**, **`0` binaire `git`** dans le conteneur `isfyou-builder`.
- **Non-divulgation secrets AWS** : interdiction absolue pour tout agent autonome de lire, afficher, copier, exfiltrer ou journaliser `/home/ubuntu/.aws/credentials`, `~/.aws/config`, `*accessKeys*.csv`, `*credentials*.csv`, `*.pem`, `*.key` ou toute variable d'environnement `AWS_*`.
- **Interdiction mutation AWS/S3 autonome** : aucune commande AWS/S3 mutante ou destructive ne peut être exécutée par un agent ; toute synchronisation S3 reste strictement manuelle côté opérateur humain hors conteneur `isfyou-builder`.
- **Opérations Git réservées à l'hôte `geo-etl`** : ne jamais invoquer de commandes `git` dans `isfyou-builder` ; la vérification de périmètre (`check-scope`) et le commit final sont orchestrés exclusivement côté `geo-etl`.

## [Matrice SSOT Interne & Harnais Autonome ([BUILDER-DEVEX-01])]

- **Matrice SSOT interne (`docs/ssot/yaml/specs/`)** : `00_document.yaml` et `5` spécifications normatives (`BUILDER-ARCH-01`, `BUILDER-SITE-02`, `BUILDER-BUILD-03`, `BUILDER-PUB-04`, `BUILDER-DEVEX-01`), chacune plafonnée à `<= 45 L` et liée en bijection exacte aux tags `[BUILDER-*]` et aux `6` suites `tests/test_BUILDER_*.py`.
- **Harnais autonome (`[BUILDER-DEVEX-01]`)** : Makefiles modulaires `100 %` conteneur (`Makefile`, `makefiles/{00_helpers,01_build,02_publish}.mk`, `0` `docker exec`), contrat `config/agent_harness_contract.yaml`, prompts `docs/prompts/{om,inv,run}_{read,plan,write}.txt` et catalogue d'OM génériques `docs/missions/001..006_*.md`.
