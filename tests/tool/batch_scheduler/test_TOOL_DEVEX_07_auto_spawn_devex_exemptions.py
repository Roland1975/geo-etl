# tests/tool/batch_scheduler/test_TOOL_DEVEX_07_auto_spawn_devex_exemptions.py
"""[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Validates DevEx exact-file exemptions (.gitignore, mypy.ini) and bounded docker-compose.yml module exemption in BatchAutoSpawnMixin & BatchSpawnGuardsMixin."""

import ast
from pathlib import Path
from typing import Any
import pytest
import yaml

from tests.base_test import BaseGeoETLTest
from tools.batch_scheduler import BatchSchedulerTool
from tools.mixins.batch_scheduler import AUTO_PLAN_END_MARKER, AUTO_PLAN_START_MARKER, BatchSpawnGuardsMixin
from tools.om_manager import OmManagerTool

_INFRA_VCMD = "make check-q && make infra-activate && make infra"
_COMPOSE_VCMD = "docker compose config && make check-q"


class TestToolDevex07AutoSpawnDevexExemptions(BaseGeoETLTest):
    """[TOOL-DEVEX-07] & [GLOBAL-ARC-31] Verifies SSOT parity, positive/negative auto-spawn matrices, markdown propagation, om-lint hygiene and AST line ceilings."""

    def test_TOOL_DEVEX_07_auto_spawn_devex_and_compose_exemptions(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        contract = yaml.safe_load((repo_root / "config/agent_harness_contract.yaml").read_text(encoding="utf-8"))

        # 1. SSOT parity in config/agent_harness_contract.yaml
        devex_scope = contract["dag_replay_matrix"]["scopes"]["DEVEX_ONLY"]
        assert devex_scope["exact_files"] == [
            "meta_prompt.yaml",
            "AGENTS.md",
            "config/agent_harness_contract.yaml",
            "config/audit_rules.yaml",
            ".gitignore",
            "mypy.ini",
        ]
        assert "docker-compose.yml" in devex_scope["forbid_pipeline_paths"]
        dc_exemption = contract["auto_spawn_read_only_contract"]["docker_compose_module_exemption"]
        assert dc_exemption == {
            "allowed_non_devex_files": ["docker-compose.yml"],
            "required_manifest_flag": "docker_compose_scope: module_service_only",
            "required_validation_tokens": ["docker compose config", "make check-q"],
            "forbidden_services": ["valhalla", "valhalla-2"],
        }

        tool = BatchSchedulerTool(root_dir=self.tmp_path)
        mk_manifest: Any = lambda sl, tf, rep="false", vc="make check-q", extra="": (
            f"{AUTO_PLAN_START_MARKER}\nmode: WRITE_COMMIT\nmissions:\n"
            f"  - slug: {sl}\n    title: Bounded DevEx Test\n    context_source: Audit 751\n"
            f"    objectives: [Apply bounded DevEx update]\n    target_files: {tf}\n"
            f"    ssot_specs: [TOOL-DEVEX-07]\n    requires_etl_replay: {rep}\n"
            f"{extra}"
            f"    validation_cmd: '{vc}'\n{AUTO_PLAN_END_MARKER}\n"
        )

        # 2. Positives DEVEX_ONLY on .gitignore, mypy.ini & combos + negative without make check-q
        for sl, tf in (
            ("devex_gitignore", "[.gitignore]"),
            ("devex_dot_slash_gitignore", "[./.gitignore]"),
            ("devex_mypy", "[mypy.ini]"),
            ("devex_combo", "[.gitignore, mypy.ini, tools/audit_workspace.py, docs/guides/devex_batch/a.md]"),
        ):
            parsed = tool.extract_auto_plan_manifest(mk_manifest(sl, tf, rep="false", vc="make budget && make check-q"))
            assert parsed is not None and parsed["missions"][0]["slug"] == sl
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*make check-q"):
            tool.extract_auto_plan_manifest(mk_manifest("devex_no_q", "[.gitignore, mypy.ini]", rep="false", vc="make budget"))

        # 3. Positives bounded exemption on docker-compose.yml (alone & combined with DevEx files)
        scope_line = "    docker_compose_scope: module_service_only\n"
        for sl, tf in (
            ("dc_only", "[docker-compose.yml]"),
            ("dc_dup_dot_slash", "[docker-compose.yml, ./docker-compose.yml]"),
            ("dc_with_devex", "[docker-compose.yml, .gitignore, mypy.ini, tools/a.py, docs/b.md]"),
        ):
            parsed_dc = tool.extract_auto_plan_manifest(mk_manifest(sl, tf, rep="false", vc=_COMPOSE_VCMD, extra=scope_line))
            assert parsed_dc is not None and parsed_dc["missions"][0]["docker_compose_scope"] == "module_service_only"

        # 4. Fail-Fast negative matrix [TOOL-DEVEX-07]
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*requires_etl_replay: false"):
            tool.extract_auto_plan_manifest(mk_manifest("dc_naked", "[docker-compose.yml]", rep="false", vc=_COMPOSE_VCMD))
        for bad_raw in ('"valhalla_only"', '""', "null", "true", "123"):
            bad_line = f"    docker_compose_scope: {bad_raw}\n"
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*docker_compose_scope"):
                tool.extract_auto_plan_manifest(mk_manifest("dc_bad_f", "[docker-compose.yml]", rep="false", vc=_COMPOSE_VCMD, extra=bad_line))
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*docker_compose_scope"):
                tool.extract_auto_plan_manifest(mk_manifest("dc_bad_t", "[docker-compose.yml]", rep="true", vc=_INFRA_VCMD, extra=bad_line))
        for bad_sl, bad_tf, bad_vc, err_pat in (
            ("dc_no_cfg", "[docker-compose.yml]", "make check-q", r"requires_etl_replay: false"),
            ("dc_hyphen_cfg", "[docker-compose.yml]", "docker-compose config && make check-q", r"requires_etl_replay: false"),
            ("dc_no_check_q", "[docker-compose.yml]", "docker compose config", r"make check-q"),
            ("dc_plus_core", "[docker-compose.yml, core/logic_infra_x.py]", _COMPOSE_VCMD, r"requires_etl_replay: false"),
            ("dc_plus_ini", "[docker-compose.yml, config/ini/exp_build_canonical_packs.ini]", f"make pin && make datalake-clean && {_COMPOSE_VCMD}", r"requires_etl_replay: false"),
        ):
            with pytest.raises(ValueError, match=rf"\[TOOL-DEVEX-07\].*{err_pat}"):
                tool.extract_auto_plan_manifest(mk_manifest(bad_sl, bad_tf, rep="false", vc=bad_vc, extra=scope_line))
        for bad_sl, bad_tf, bad_rep, bad_vc in (
            ("dc_scope_no_file_f", "[tools/a.py]", "false", _COMPOSE_VCMD),
            ("dc_scope_no_file_t", "[core/logic_infra_x.py]", "true", _INFRA_VCMD),
        ):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-07\].*docker_compose_scope.*docker-compose\.yml"):
                tool.extract_auto_plan_manifest(mk_manifest(bad_sl, bad_tf, rep=bad_rep, vc=bad_vc, extra=scope_line))

        # 5. Propagation in BatchSpawnGuardsMixin.render_spawned_mission_markdown() & OmManagerTool preflight lint
        base_spec: dict[str, Any] = {
            "slug": "add_module_compose_svc",
            "title": "Add Module Service to Compose",
            "context_source": "Audit 751 Section 3",
            "objectives": ["Declare isolated module service without modifying valhalla services"],
            "target_files": ["docker-compose.yml", ".gitignore"],
            "ssot_specs": ["TOOL-DEVEX-07"],
            "requires_etl_replay": False,
            "validation_cmd": _COMPOSE_VCMD,
        }
        parent_bid = "ISO_20261223_010000_lot318.0"
        parent_rep = f"data/batches/{parent_bid}/01__751_plan/final_report.md"
        (self.tmp_path / parent_rep).parent.mkdir(parents=True, exist_ok=True)
        (self.tmp_path / parent_rep).write_text("<!-- final_report.md -->\n# Plan 751\n", encoding="utf-8")
        md_plain = BatchSpawnGuardsMixin.render_spawned_mission_markdown("757", base_spec, parent_bid, parent_rep)
        md_empty = BatchSpawnGuardsMixin.render_spawned_mission_markdown("757", {**base_spec, "docker_compose_scope": ""}, parent_bid, parent_rep)
        md_none = BatchSpawnGuardsMixin.render_spawned_mission_markdown("757", {**base_spec, "docker_compose_scope": None}, parent_bid, parent_rep)
        assert md_plain == md_empty == md_none and "Docker Compose Scope" not in md_plain

        scoped_spec = {**base_spec, "docker_compose_scope": "module_service_only"}
        md_scoped = BatchSpawnGuardsMixin.render_spawned_mission_markdown("757", scoped_spec, parent_bid, parent_rep)
        expected_line = "- **Docker Compose Scope** : `module_service_only` (0 modification sur services `valhalla`/`valhalla-2`)"
        assert f"- **Requires ETL Replay** : `false`\n{expected_line}\n\n## Faits & Mesures" in md_scoped
        om_linter = OmManagerTool(root_dir=self.tmp_path)
        assert om_linter.lint_mission_text("docs/missions/757_add_module_compose_svc.md", md_scoped, preflight=True) == []
        assert om_linter.lint_mission_text("docs/missions/757_add_module_compose_svc.md", md_plain, preflight=True) == []

        # 6. AST def=4/4 and line ceilings on BatchAutoSpawnMixin & BatchSpawnGuardsMixin
        for rel_path, max_lines in (
            ("tools/mixins/batch_scheduler/mixin_batch_auto_spawn.py", 212),
            ("tools/mixins/batch_scheduler/mixin_batch_spawn_guards.py", 250),
        ):
            src = (repo_root / rel_path).read_text(encoding="utf-8")
            defs = [n.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)]
            assert len(src.splitlines()) <= max_lines, f"{rel_path} exceeds {max_lines} L ({len(src.splitlines())} L)"
            assert len(defs) == 4, f"{rel_path} expected 4 defs, got {len(defs)}: {defs}"
