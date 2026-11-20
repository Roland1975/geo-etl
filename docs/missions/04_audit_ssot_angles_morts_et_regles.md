# docs/missions/04_audit_ssot_angles_morts_et_regles.md
# VERSION ID: 03
# Demande Récurrente 04 — Audit Critique du Corpus Normatif SSOT, Angles Morts Scale-Up & Gouvernance

## Runs Cibles & Rejeu Iso-Périmètre (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/ISO_*` par défaut) : inspection `make capsule-inspect run=<ref_run>` en phase `agy-inv`, puis rejeu iso-périmètre `make activate aliases="0-100" release=<r> dataset=<d> toi=<t> && make etl` et comparaison `make capsule-inspect run=<new_run> compare=<ref_run>` (`Delta_Rows = +0`) en phase `agy-run` (repli `uccle_churchill` uniquement si `target_runs` est vide).
<!-- <<< [TARGET_RUNS_END] -->

## Esprit & Problème à Résoudre
Challengger de manière critique le corpus normatif lui-même (`docs/v${VERSION}/yaml/**`, `config/contracts/**`, `docs/guides/*.md`, `meta_prompt.yaml`, `docs/prompts/{inv,run}.txt`) pour combler les angles morts architecturaux, supprimer les directives obsolètes et verrouiller par des garde-fous mécaniques les risques liés au passage à l'échelle nationale (`toi_belgium`).

## Invariants & Critères de Succès
- **Zéro angle mort non gardé** : Tout invariant critique identifié (stabilité des tris Z-Order `[GLOBAL-ARC-50]`, prévention des explosions combinatoires `[GLOBAL-ARC-51]`, résilience aux territoires ruraux/frontaliers `0` ligne `[GLOBAL-ARC-14]`/`[GLOBAL-ARC-38]`, contrats de télémétrie `[GLOBAL-ARC-46]`) doit être adossé à un garde-fou statique ou un test discriminant.
- **Cohérence documentaire absolue** : Aucune instruction de `meta_prompt.yaml`, `docs/prompts/*.txt` ou `docs/guides/*.md` ne doit contredire l'architecture actuelle, référencer un chemin disparu ou citer un plafond fractal périmé.

## Pistes d'Exploration (`agy-inv`)
- Confrontation croisée entre `meta_prompt.yaml` (`spec_routing_index`, `known_pitfalls`), les auditeurs AST/workspace (`tools/mixins/audit_workspace/*.py`), les 20 étapes du DAG et les guides `docs/guides/*.md` pour repérer les règles implicites non encore formalisées ou les règles formelles dépourvues de vérification automatique.

## Contraintes Non-Négociables & Tollgate
- **`[META-BUDGET-PREFLIGHT]` & `SSOT_YAML_AND_CSV_COMPLIANCE`** : Maintenir impérativement chaque fiche `docs/v${VERSION}/yaml/specs/**/*.yaml` sous `<= 38/45L` (`Total OVER: 0 | NEAR >= 85%: 0`) et synchroniser simultanément `test_binding` et `meta_prompt.yaml`.
- **Validation** : `python tools/sync_headers.py && make tree && make budget && make check-q` (`4/4 OK`), puis rapport complet dans `tmp/audit_report_<om_slug>.md`.
