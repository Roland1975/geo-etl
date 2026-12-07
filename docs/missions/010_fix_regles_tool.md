# docs/missions/010_fix_regles_tool.md
# Mission 010 [READ_ONLY_PLAN] — Audit Normatif des Règles d'Outillage (`TOOL-*`)
<!-- MODE: READ_ONLY_PLAN | MUTATIONS: FORBIDDEN | DELIVERABLE: final_report.md -->
<!-- OM_TEMPLATE: om_plan -->

## Contexte
- **Finalité** : Auditer exhaustivement l'ensemble du répertoire `docs/ssot/yaml/specs/tool/TOOL_*.yaml` (résolu dynamiquement : `TOOL-AUDIT-00` et `TOOL-DEVEX-01`..`TOOL-DEVEX-11` ainsi que toute future spécification) en bijection avec `core/audit/*.py`, `tools/*.py`, `tools/mixins/**/*.py`, `makefiles/*.mk` et `tests/tool/**`.
- **Couverture V3 & DevEx** : Intègre explicitement `docs/ssot/yaml/specs/tool/TOOL_DEVEX_11.yaml` (`tools/audit_dead_refs.py`, `tools/audit_parquet_meta.py`, `tools/diff_brands_stratum.py`), l'outillage OM `tools/om_manager.py` (`tools/mixins/om_manager/mixin_om_scaffold.py`, `tools/mixins/om_manager/mixin_om_linter.py`) et `makefiles/05_batch.mk` (`[TOOL-DEVEX-07]`).
- **Frontières explicites** : Distinct de `006_fix_surface_cli_makefile_et_contrat_cqrs.md` (maintenance opérationnelle directe surface CLI / Time Capsules `[GLOBAL-ARC-4]` / contrat CQRS `[GLOBAL-ARC-34]`), de `007_audit_agy_forensics_et_guardrails.md` (forensique PTY/batch) et de `013_audit_ergonomie_agents_outils_et_empreinte_tokens.md` (FinOps tokens/ROI).

## Faits & Mesures
- **Sondes d'outillage & conformité** : Relever en lecture seule `make budget`, `make audit-workspace`, `make audit-dead-refs`, `make om-lint` et confronter `tmp/repo_tree.txt` (`make tree`) aux specs `docs/ssot/yaml/specs/tool/TOOL_*.yaml`.
- **Plafonds fractals** : Vérifier les budgets `TOOL`, `TEST` et `YAML_SPEC` résolus dynamiquement depuis `config/ini/global_dags.ini` (`[fractal_limits]`).

## Rapports Sources
- N/A (mission générique récurrente — consulter les derniers rapports sous `data/batches/` via `make batch-status` ou `make batch-export-reports`).

## Objectif & Invariants
- **Mode strict `READ_ONLY_PLAN` (`[TOOL-DEVEX-07]`)** : `0` mutation Git, `0` exécution `make etl`, respect strict des plafonds fractals `TOOL`, `TEST` et `YAML_SPEC` résolus depuis `config/ini/global_dags.ini`.
- **Livrable `AUTO_PLAN_MANIFEST`** : Persister la matrice normative `tool/` dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`) avec un bloc `AUTO_PLAN_MANIFEST` valide (`auto_spawn_read_only_contract` de `meta_prompt.yaml` : découpage 1-à-N sous-lots `WRITE_COMMIT` atomiques `<= 12` fichiers hors `docs/`, `1` axe technique/lot, `0 OVER`, `0 NEAR`, `requires_etl_replay: true`, propagation des runs de référence dans `validation_cmd`).

## Pistes d'Exploration
1. **Recensement Dynamique des Specs `docs/ssot/yaml/specs/tool/TOOL_*.yaml` (`TOOL-AUDIT-00`, `TOOL-DEVEX-01`..`TOOL-DEVEX-11`)** :
   - Parcourir chaque spécification active — y compris `docs/ssot/yaml/specs/tool/TOOL_DEVEX_11.yaml` (`make audit-dead-refs`, `make audit-parquet-meta`, `make diff-brands-stratum`, `tools/audit_dead_refs.py`, `tools/audit_parquet_meta.py`, `tools/diff_brands_stratum.py`, `tests/tool/devex_cli/test_TOOL_DEVEX_11_v3_diagnostics.py`) — et vérifier l'alignement exact entre `description`, `perimeters`, `implementation`, `test_binding` et les modules correspondants (`core/audit/*.py`, `tools/*.py`, `makefiles/*.mk`).
   - Contrôler l'alignement `[TOOL-DEVEX-07]` sur `tools/om_manager.py` (`tools/mixins/om_manager/mixin_om_scaffold.py`, `tools/mixins/om_manager/mixin_om_linter.py`, `make om-read`, `make om-plan`, `make om-write`, `make om-lint`) et `makefiles/05_batch.mk`.
2. **Orthogonalité AST & Gouvernance des Mixins (`[GLOBAL-ARC-31]`)** :
   - Contrôler que chaque fichier `tools/mixins/**/*.py` respecte `1` classe `*Mixin`, `0` classe de base, `0` attribut `: Callable` (usage de `cls: Any`), `0` fonction libre top-level, `1 <= count(def) <= 4` sans `def` imbriqué, et que chaque sous-package figure dans `EXPECTED_MIXIN_SUBDIRS` (`tools/mixins/audit_workspace/mixin_stray_scanner.py`).
3. **Couverture `tests/tool/**` & Cas Fail-Fast (`[GLOBAL-ARC-27]`, `[GLOBAL-ARC-30]`)** :
   - Vérifier que chaque fichier de `tests/tool/**/test_*.py` est référencé dans le `test_binding` de sa spécification `TOOL_*.yaml`, valide les cas d'erreur Fail-Fast tagués et respecte les plafonds fractals de `config/ini/global_dags.ini` (`[fractal_limits]`).

## Validation
- `git status --short && make budget && make audit-workspace && make audit-dead-refs`
- Vérifier la présence de la matrice normative `tool/` et du bloc `AUTO_PLAN_MANIFEST` valide dans `${STEP_DIR}/final_report.md` (en-tête `<!-- ${STEP_DIR}/final_report.md -->`).

## Runs Cibles & Périmètre d'Inspection (`[TOOL-DEVEX-04]`)
<!-- >>> [TARGET_RUNS_START] -->
- Résolution automatique lors de `make batch-plan` (`runs="run1,run2"` ou dernier run `data/runs/iso/ISO_*` par défaut) : inspection en lecture seule (`make capsule-inspect`, `make impact`, `make budget`) en phases `inv` et `run`, `0` mutation Git & `0` exécution `make etl` en phase parent, et propagation des runs de référence ainsi que des commandes de rejeu/comparaison (`Delta_Rows = +0`) dans `validation_cmd` des sous-lots `WRITE_COMMIT` (`AUTO_PLAN_MANIFEST`).
<!-- <<< [TARGET_RUNS_END] -->
