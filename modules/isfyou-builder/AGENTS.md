# AGENTS.md
Complète `meta_prompt.yaml` pour `/app` (`modules/isfyou-builder`).

## Périmètres & Étanchéité [GLOBAL-ARC-31]
- `geo-etl` (ETL parente) : `OVERTURE`, `INFRA`, `ISO`, `EXPORTS` (`geo-sandbox` Stage 40), `orchestrator/` (`make batch-plan target=isfyou-builder`, `tools/batch_scheduler.py`), Git hôte. Étanchéité AST : `0` import cross-périmètre (`executors`, `geo_etl`, `modules.*`), `0` fuite `sys.path` (homonymes `config`/`core`/`tools` autorisés si locaux).
- `modules/isfyou-builder` (studio Jinja2 `/app`) : sorties `/app/data/isfyou-builder/` (`rw`), `0` duplication ETL, audits `geo-etl` ni Git parent.
- `../isfyou-site` (`/site_out`, GH Pages `isfyou.com`) : jamais dans VS Code, export sens unique. Allowlist IP : HTML/CSS/JS/assets (`CNAME`, `README.md`, `index.html`, `robots.txt`, `sitemap.xml`, `assets/`, fiches publiques, mini-portails samples, `legal/`, `data/{attribution,eula,privacy}/`). Interdits : `.vscode/`, `.devcontainer/`, `.dockerignore`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `docs/missions/`, tarifs/fiches internes, GeoParquet/Parquet complets, SSOT `full`.

## Sorties Canoniques (2 exclusives)
- `build-public` : site public EN `/app/data/isfyou-builder/dist/public/`, `audit-public`, puis `rsync --delete --exclude='.git'` -> `/site_out`.
- `build-datarade` : kit Datarade `/app/data/isfyou-builder/dist/datarade/` (hors GH Pages). Aucune autre sortie autorisée.

## Couple Amont :ro Scellé (v1.03.01, b775-lot327.2)
- Bundle : `/app/data/common/v1.03.01_b775-lot327.2/` (`common_manifest.json`, `bundle_sha256=4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489`).
- Pin : `/app/data/pins/v1.03.01/release.json` (`release_id="v1.03.01"`, `common_export_rel="common/v1.03.01_b775-lot327.2"`, `ssot_build_id="b775-lot327.2"`, `promotion_mode="PATCH_EXPORTS"`, `origin_dag="exports"`).
- SSOT : `/app/data/ssot/b775-lot327.2/` (`ssot_manifest.json`, `bundle_sha256=29d25dc2ebd29e6621cb7d709cd3307d2e1c5fc83c8cfb7f795752ba2d72cee0`).
- `0` écriture dans `/app/data/{common,pins,ssot}/` ; contrôles d'intégrité Fail-Fast au build.

## Sécurité Conteneur, AWS & Git [TOOL-DEVEX-07]
- Conteneur : `0` `aws-cli`, `0` `~/.aws`, `0` `/var/run/docker.sock`, `0` `git`.
- Secrets AWS : `0` lecture/affichage/copie/exfiltration/log de `/home/ubuntu/.aws/credentials`, `~/.aws/config`, `*accessKeys*.csv`, `*credentials*.csv`, `*.pem`, `*.key`, `AWS_*`.
- `0` mutation AWS/S3 autonome (sync S3 manuelle hors conteneur) ; `0` commande `git` ici (`check-scope` et commit côté hôte `geo-etl`).

## Matrice SSOT & Harnais [BUILDER-DEVEX-01]
- `docs/ssot/yaml/specs/` : `00_document.yaml` + 5 specs (`BUILDER-ARCH-01`, `BUILDER-SITE-02`, `BUILDER-BUILD-03`, `BUILDER-PUB-04`, `BUILDER-DEVEX-01`, `<=45L`), bijection exacte `[BUILDER-*]` <-> 6 `tests/test_BUILDER_*.py`.
- Harnais : `Makefile`, `makefiles/{00_helpers,01_build,02_publish}.mk` (`100%` conteneur, `0` `docker exec`), `config/agent_harness_contract.yaml`, `docs/prompts/{om,inv,run}_{read,plan,write}.txt`, OM `docs/missions/001..006_*.md`.
