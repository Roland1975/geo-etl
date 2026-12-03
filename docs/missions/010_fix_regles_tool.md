# docs/missions/010_fix_regles_tool.md
# Mission 010 [READ_ONLY_PLAN] — Audit Normatif des Règles d'Outillage (`TOOL-*`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make impact`, `make budget`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->

## Intention & Périmètre Dédié
- **Finalité** : Auditer exhaustivement l'ensemble du répertoire `docs/v${VERSION}/yaml/specs/tool/TOOL_*.yaml` (résolu dynamiquement : `TOOL-AUDIT-*` et tous les `TOOL-DEVEX-*` actifs, y compris `[TOOL-DEVEX-09]`, `[TOOL-DEVEX-10]` et toute future spécification) en bijection avec `core/audit/*.py`, `tools/*.py`, `tools/mixins/**/*.py`, `makefiles/*.mk` et `tests/tool/**`.
- **Frontières explicites** : Distinct de `006_fix_surface_cli_makefile_et_contrat_cqrs.md` (maintenance opérationnelle directe surface CLI / Time Capsules `[GLOBAL-ARC-4]` / contrat CQRS `[GLOBAL-ARC-34]`), de `007_audit_agy_forensics_et_guardrails.md` (forensique PTY/batch) et de `013_audit_ergonomie_agents_outils_et_empreinte_tokens.md` (FinOps tokens/ROI).

## Axes d'Exploration Dynamiques (SSOT)
1. **Recensement Dynamique des Specs `docs/v${VERSION}/yaml/specs/tool/TOOL_*.yaml`** :
   - Parcourir chaque spécification active (`TOOL-AUDIT-00`, `TOOL-DEVEX-01`..`TOOL-DEVEX-10` et suivantes) et vérifier l'alignement exact entre `description`, `perimeters`, `implementation`, `test_binding` et les modules correspondants (`core/audit/*.py`, `tools/*.py`, `makefiles/*.mk`).
2. **Orthogonalité AST & Gouvernance des Mixins (`[GLOBAL-ARC-31]`)** :
   - Contrôler que chaque fichier `tools/mixins/**/*.py` respecte `1` classe `*Mixin`, `0` classe de base, `0` attribut `: Callable` (usage de `cls: Any`), `0` fonction libre top-level, `1 <= count(def) <= 4` sans `def` imbriqué, et que chaque sous-package figure dans `EXPECTED_MIXIN_SUBDIRS` (`tools/mixins/audit_workspace/mixin_stray_scanner.py`).
3. **Couverture `tests/tool/**` & Cas Fail-Fast** :
   - Vérifier que chaque fichier de `tests/tool/**/test_*.py` est référencé dans le `test_binding` de sa spécification `TOOL_*.yaml`, valide les cas d'erreur Fail-Fast tagués (`[GLOBAL-ARC-27]`) et respecte les plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).

## Règles de Découpage & Livrable
- **Mode strict `READ_ONLY_PLAN`** (`[TOOL-DEVEX-07]`) : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals `TOOL`, `TEST` et `YAML_SPEC` résolus depuis `config/ini/global_dags.ini`.
- **Rapport & Manifeste** : Persister la matrice normative `tool/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).
