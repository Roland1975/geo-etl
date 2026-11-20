# docs/missions/04_audit_ssot_angles_morts_et_regles.md
# VERSION ID: 01
# Demande Récurrente 04 — Audit Critique du Corpus Normatif SSOT, Angles Morts & Gouvernance (`meta_prompt.yaml`)

## Contexte & Objectif
Auditer de manière critique et prospective le corpus normatif lui-même (`docs/v${VERSION}/yaml/specs/**/*.yaml`, `docs/v${VERSION}/yaml/pipeline/*.yaml`, `config/contracts/**/*.yaml`, `docs/guides/*.md`, `meta_prompt.yaml`, `docs/prompts/{inv,run}.txt`) afin d'identifier les angles morts architecturaux, les contradictions documentaires et les invariants non encore couverts par un garde-fou statique ou dynamique face au passage à l'échelle national (`toi_belgium`).

## Garde-Fous Méthodologiques Obligatoires
- **`[META-BUDGET-PREFLIGHT]`** : Lire `tmp/repo_tree.txt` en une seule passe et vérifier que chaque fichier `docs/v${VERSION}/yaml/specs/**/*.yaml` reste sous le plafond fractal `YAML_SPEC <= 45L` (cible `<= 38/45L` hors zone `NEAR`).
- **`SSOT_YAML_AND_CSV_COMPLIANCE`** : Toute évolution d'une règle dans `docs/v${VERSION}/yaml/specs/` doit être simultanément répercutée dans son `test_binding` et, le cas échéant, dans `meta_prompt.yaml` (`spec_routing_index`, `known_pitfalls`).

## Périmètre d'Inspection & Actions
1. **Détection des Angles Morts Architecturaux & Invariants Scale-Up (`toi_belgium`)** :
   - Croiser les `known_pitfalls` de `meta_prompt.yaml`, les auditeurs de `tools/mixins/audit_workspace/*.py` et l'architecture des 20 étapes du DAG pour identifier toute lacune normative sur :
     - la stabilité déterministe des tris Z-Order avant export Parquet (`[GLOBAL-ARC-50]`) ;
     - la prévention des explosions combinatoires lors des jointures spatiales ou relationnelles (`[GLOBAL-ARC-51]`) ;
     - la résilience aux états vides `0` ligne sur les territoires ruraux ou frontaliers sans transport en commun (`[GLOBAL-ARC-14]`, `[GLOBAL-ARC-38]`) ;
     - la cohérence des contrats de télémétrie Parquet (`contract_telemetry.yaml`, `[GLOBAL-ARC-46]`) et des guides techniques `docs/guides/01..23_*.md` (`[GLOBAL-ARC-4]`).
2. **Audit de Cohérence Inter-Documents (`meta_prompt.yaml` $\leftrightarrow$ `docs/prompts/*.txt` $\leftrightarrow$ `docs/guides/*.md` $\leftrightarrow$ `YAML`)** :
   - Vérifier qu'aucune directive de `meta_prompt.yaml`, `docs/prompts/inv.txt`, `docs/prompts/run.txt` ou `docs/guides/*.md` ne mentionne un mécanisme obsolète, un chemin disparu, un plafond fractal erroné ou un tag non répertorié.
   - Vérifier que chaque entrée de `spec_routing_index` et `known_pitfalls` dans `meta_prompt.yaml` pointe vers des fichiers et des règles existants et à jour.
3. **Formalisation & Durcissement des Garde-Fous** :
   - Mettre à jour *in-place* les spécifications `docs/v${VERSION}/yaml/specs/**/*.yaml`, `meta_prompt.yaml`, les guides `docs/guides/*.md` ou les auditeurs statiques `tools/mixins/audit_workspace/*.py` pour combler tout angle mort identifié.

## Tollgate de Validation & Livrable
1. Exécuter `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`, `Total OVER: 0 | NEAR >= 85%: 0`).
2. Rédiger le rapport complet (listant les angles morts détectés, les arbitrages normatifs et les garde-fous ajoutés) dans `tmp/audit_report_<om_slug>.md`.
