# isfyou-builder

Studio statique Jinja2 autonome (`modules/isfyou-builder`, monté dans `/app`) dédié à la génération déterministe du portail public `isfyou.com` et du kit éditorial Datarade à partir d'un couple amont scellé en lecture seule (`:ro`).

---

## 1. Architecture 3 Périmètres (`[GLOBAL-ARC-31]`)

Le monorepo impose une séparation stricte entre trois périmètres :

1. **`geo-etl` (usine ETL privée parente)** :
   - Conserve exclusivement les pipelines `OVERTURE`, `INFRA`, `ISO` et `EXPORTS` (`geo-sandbox` Stage 40), l'orchestration multi-cibles et l'ensemble des opérations Git côté hôte.
2. **`modules/isfyou-builder` (studio statique Jinja2 privé autonome dans `/app`)** :
   - Opère exclusivement dans son périmètre (`modules/isfyou-builder/`) et produit ses artefacts dans `data/isfyou-builder/` (`rw`).
   - **Étanchéité AST stricte (`[BUILDER-ARCH-01]`)** : `0` import cross-périmètre (`0` import `executors`, `geo_etl`, `modules.*`, `pyarrow`, `duckdb`, etc.) et `0` mutation de `sys.path`.
3. **`../isfyou-site` (`/site_out`, dépôt public GitHub Pages `isfyou.com`)** :
   - Jamais ouvert dans VS Code ; reçoit strictement les pages statiques publiques exportées à sens unique via `rsync --delete --exclude=.git` après passage de l'audit de confinement IP (`make audit-public`).

---

## 2. Couple Amont Scellé (`:ro`) & Sorties Canoniques

### Couple amont actif (`v1.03.01`, `b775-lot327.2`)

Toute génération consomme exclusivement en lecture seule (`:ro`) le triangle amont scellé issu de `geo-etl` (`promotion_mode=PATCH_EXPORTS`, `origin_dag=exports`, `drop_date=2026-12-09`, `gtfs_operators_count=13`, `0` mutation dans `data/pins/`, `data/common/` ou `data/ssot/`) :

| Artefact `:ro` | Chemin dans `/app` | Empreinte / Volume vérifié Fail-Fast |
| :--- | :--- | :--- |
| Pin de release | `data/pins/v1.03.01/release.json` | `schema_version=release_pin_v1`, `status=RELEASE`, `release_id=v1.03.01`, `ssot_build_id=b775-lot327.2` |
| Bundle commun | `data/common/v1.03.01_b775-lot327.2/common_manifest.json` | `14` fichiers vérifiés (taille + SHA-256), `bundle_sha256=4d548e71ce4eb4da22831cea5fafb0e554376b0152ba21d57c94073f7ab11489` |
| Snapshot SSOT | `data/ssot/b775-lot327.2/ssot_manifest.json` | `139` fichiers, `bundle_sha256=29d25dc2ebd29e6621cb7d709cd3307d2e1c5fc83c8cfb7f795752ba2d72cee0` |

### 2 sorties canoniques exclusives (`[BUILDER-BUILD-03]`)

1. **`build-public`** -> `data/isfyou-builder/dist/public/` : portail public statique multi-pages EN destiné à `isfyou.com` (`/site_out`).
2. **`build-datarade`** -> `data/isfyou-builder/dist/datarade/v1.03.01_b775-lot327.2/` : kit éditorial statique Datarade scellé par `datarade_editorial_manifest.json` (hors dépôt public GitHub Pages).

---

## 3. Quickstart `Makefile` (100 % conteneur `/app`)

Toutes les cibles exposées par `make help` s'exécutent directement dans le conteneur `isfyou-builder` :

| Cible | Rôle |
| :--- | :--- |
| `make help` | Affiche les cibles disponibles du `Makefile`. |
| `make build-public [json=0\|1]` | Reconstruit atomiquement `data/isfyou-builder/dist/public/` (portail EN `isfyou.com`). |
| `make build-datarade [json=0\|1]` | Génère et scelle le kit éditorial Datarade dans `data/isfyou-builder/dist/datarade/`. |
| `make build-all [json=0\|1]` | Exécute les deux cibles canoniques (`build-public` puis `build-datarade`). |
| `make audit-public [src=dir]` | Exécute l'audit IP, contenu et liens relatifs sur `dist/public/` sans `rsync`. |
| `make publish-public [apply=0\|1]` | Audite puis synchronise `dist/public/` vers `/site_out` (`apply=0` dry-run par défaut, `apply=1` live apply). |
| `make mypy` | Exécute l'analyse statique de typage `mypy`. |
| `make test [k=expr]` | Exécute la suite de tests `pytest` (filtrage optionnel `k=`). |
| `make check-q` | Exécute le tollgate QA complet (`mypy` + `pytest`). |
| `make tree` | Génère l'arbre déterministe du module dans `tmp/repo_tree.txt`. |
| `make clean` | Purge les caches Python, `mypy` et `pytest` (préserve les artefacts générés). |

---

## 4. Sécurité Conteneur (`[TOOL-DEVEX-07]`)

Le conteneur `isfyou-builder` applique une hygiène minimale stricte :
- **`0` binaire Git** : le contrôle de périmètre (`check-scope`) et les commits sont orchestrés exclusivement côté hôte.
- **`0` outil cloud/S3** et **`0` montage de secrets** dans le conteneur.
- **`0` socket Docker** : aucune commande de contrôle conteneur depuis l'intérieur de `/app`.

---

## 5. Guides Opérateur & Gouvernance

### Guides `docs/guides/`
- [GUIDE_PUBLIC_PORTAL.md](docs/guides/GUIDE_PUBLIC_PORTAL.md) — Cycle complet du portail public EN `isfyou.com` (`build-public`, mini-portails, `42` SVG `v1.03.01`, réécriture relative 5 niveaux, dossiers légaux Datarade, `audit-public` et `publish-public`).
- [GUIDE_DATARADE_EDITORIAL_KIT.md](docs/guides/GUIDE_DATARADE_EDITORIAL_KIT.md) — Validation Fail-Fast du triangle `:ro`, génération `build-datarade`, structure des `173` fichiers scellés et staging atomique avec `datarade_editorial_manifest.json`.
- [GUIDE_DEVEX_QA_AND_HARNESS.md](docs/guides/GUIDE_DEVEX_QA_AND_HARNESS.md) — Harnais conteneur DevEx, `11` cibles Makefile, tollgate QA `make check-q`, matrice SSOT `BUILDER-*`, catalogue des `6` OM génériques `001..006` et orchestration multi-cibles côté hôte.

### Gouvernance & SSOT Interne
- [AGENTS.md](AGENTS.md) — Règles métier, étanchéité monorepo, confinement IP et sécurité conteneur.
- [meta_prompt.yaml](meta_prompt.yaml) — Contrat de collaboration IA, plafonds fractals et chemins canoniques.
- [docs/ssot/yaml/specs/](docs/ssot/yaml/specs/) — Matrice SSOT interne (`00_document.yaml` et `5` spécifications normatives : `BUILDER-ARCH-01`, `BUILDER-SITE-02`, `BUILDER-BUILD-03`, `BUILDER-PUB-04`, `BUILDER-DEVEX-01`).
