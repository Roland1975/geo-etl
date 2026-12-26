# tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa_stamp_brussels.py

import ast
from contextlib import redirect_stdout
from datetime import datetime
import io
import json
import os
from pathlib import Path
import re
import subprocess
from typing import List, Tuple
from unittest.mock import MagicMock, patch

from core.utils.utils_logging_cli import BRUSSELS_TZ
from tests.base_test import BaseGeoETLTest
from tools.check_qa import QA_STAMP_REL_PATH, CheckQaTool


class TestToolDevex01CheckQaStampBrussels(BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates Europe/Brussels timestamp and PID-scoped atomic tmp write for tmp/.check_qa_stamp.json."""

    def test_TOOL_DEVEX_01_check_qa_stamp_brussels(self) -> None:
        # 1. Source hygiene: no datetime/timezone import, no timezone.utc, fractal line count <= 210
        repo_root = Path(__file__).resolve().parents[3]
        src_path = repo_root / "tools/check_qa.py"
        src_txt = src_path.read_text(encoding="utf-8")
        assert len(src_txt.splitlines()) <= 210
        assert "timezone.utc" not in src_txt
        tree = ast.parse(src_txt)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(alias.name != "datetime" for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "datetime"

        # 2. Real git init repo: verify Europe/Brussels timestamp format & PID-scoped atomic os.replace
        s_repo = self.tmp_path / "stamp_brussels_repo"
        s_repo.mkdir()
        real_run = subprocess.run
        for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"]):
            real_run(gcmd, cwd=str(s_repo), check=True)
        (s_repo / ".gitignore").write_text("tmp/\n", encoding="utf-8")
        (s_repo / "app.py").write_text("# app.py\nx = 1\n", encoding="utf-8")
        real_run(["git", "add", "."], cwd=str(s_repo), check=True)
        real_run(["git", "commit", "-q", "-m", "init"], cwd=str(s_repo), check=True)

        fixed_cet = datetime(2026, 12, 12, 18, 30, 45, tzinfo=BRUSSELS_TZ)
        ok_res = iter([
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Zero files exceed fractal ceilings.\n", stderr=""),
            MagicMock(returncode=0, stdout="Success: no issues found\n", stderr=""),
            MagicMock(returncode=0, stdout="100 passed in 2.00s\n", stderr=""),
        ])
        real_replace = os.replace
        replace_calls: List[Tuple[Path, Path]] = []

        def _spy_replace(src: os.PathLike[str] | str, dst: os.PathLike[str] | str) -> None:
            replace_calls.append((Path(src), Path(dst)))
            real_replace(src, dst)

        s_tool = CheckQaTool(root_dir=s_repo)
        stamp_p = s_repo / QA_STAMP_REL_PATH
        with (
            patch("tools.check_qa.now_brussels", return_value=fixed_cet),
            patch("tools.check_qa.os.replace", side_effect=_spy_replace),
            patch(
                "tools.check_qa.subprocess.run",
                side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else next(ok_res),
            ),
        ):
            assert s_tool.execute() == 0

        assert len(replace_calls) == 1
        src_tmp, dst_final = replace_calls[0]
        assert src_tmp.name == f".check_qa_stamp.json.tmp.{os.getpid()}"
        assert dst_final == stamp_p
        assert stamp_p.is_file()

        doc = json.loads(stamp_p.read_text(encoding="utf-8"))
        assert doc["status"] == "4/4 OK"
        assert doc["stamped_at"] == "2026-12-12 18:30:45"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", doc["stamped_at"]) is not None
        assert "Z" not in doc["stamped_at"]
        assert list((s_repo / "tmp").glob("*.tmp.*")) == []
        assert s_tool.check_stamp() is True

        # 3. Non-Python SSOT declarative targeting on repo_root (22 declarative rules incl. 8 root/sandbox/prompt rules)
        t_csv_sov = "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_csv_sovereignty_and_docs.py"
        t_csv_fp = "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_canonical_footprint_cascade.py"
        t_exp01 = "tests/reg/exports/test_REG_EXP_01_commercial_exports_invariants.py"
        t_yaml = "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_yaml_syntax.py"
        t_ini_sync = "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_pipeline_ini_sync.py"
        t_h3_sch = "tests/reg/h3_contracts/test_REG_H3_SCH_03_magnet_and_wide_res12_contracts.py"
        t_ini_no_cmt = "tests/global_arc/config/test_GLOBAL_ARC_25_physical_ini_no_inline_comments.py"
        t_exp03_sql = "tests/reg/exports/test_REG_EXP_03_datarade_business_sql.py"
        t_exp03_kit = "tests/reg/exports/test_REG_EXP_03_portal_kits_playbooks_and_svg.py"
        t_check_qa = "tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py"
        t_perim = "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_perimeters_sync.py"
        t_bind = "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_test_binding_sync.py"
        t_gen_om = "tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_generic_missions_coherence.py"
        t_ssot_fr = "tests/tool/agent_governance/test_TOOL_DEVEX_04_ssot_and_fractal_limits.py"
        t_aws_iso = "tests/tool/agent_governance/test_TOOL_DEVEX_07_aws_cli_and_agy_isolation.py"
        t_ag_ops = "tests/tool/agent_governance/test_TOOL_DEVEX_17_agentic_ops_and_meta_prompt.py"
        t_mp_par = "tests/tool/agent_governance/test_TOOL_DEVEX_17_meta_prompt_ground_truth_parity.py"
        t_pub_ssot = "tests/tool/devex_cli/test_TOOL_DEVEX_17_publish_ssot.py"
        t_mro = "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_mixin_mro_integrity.py"
        t_mod_iso = "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_modules_isolation.py"
        t_orc_iso = "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_monorepo_orchestrator_isolation.py"
        t_ws_int = "tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_31_workspace_integrity.py"
        t_exp04 = "tests/reg/exports/test_REG_EXP_04_sandbox_validator_gates.py"
        t_arc42 = "tests/global_arc/scale_up/test_GLOBAL_ARC_42_asymmetric_worker_ram.py"
        t_val10 = "tests/reg/valhalla/test_REG_VAL_10_valhalla_gtfs_invariants.py"

        res_csv = CheckQaTool.resolve_impacted_tests(repo_root, ["config/csv/routing_tuples_cfg.csv"])
        assert {t_csv_sov, t_csv_fp}.issubset(res_csv) and t_exp01 not in res_csv

        res_comm_csv = CheckQaTool.resolve_impacted_tests(repo_root, ["config/csv/commercial_portal_routing_cfg.csv"])
        assert {t_csv_sov, t_csv_fp, t_exp01}.issubset(res_comm_csv)

        for c_path in ("config/contracts/contract_build_daas_index_res12.yaml", "config/contracts/ingest_overture_transit/01_addresses_address.yaml"):
            assert {t_yaml, t_ini_sync, t_h3_sch}.issubset(CheckQaTool.resolve_impacted_tests(repo_root, [c_path]))

        for i_path in ("config/ini/global_dags.ini", "config/ini/iso_compute_tt_matrix_res12.ini"):
            assert {t_ini_no_cmt, t_ini_sync}.issubset(CheckQaTool.resolve_impacted_tests(repo_root, [i_path]))

        for tpl_path in ("config/templates/exports/datarade_business_sql_templates.yaml", "config/templates/exports/playbooks_and_legal_templates.yaml"):
            assert {t_yaml, t_exp03_sql, t_exp03_kit}.issubset(CheckQaTool.resolve_impacted_tests(repo_root, [tpl_path]))

        for mk_path in ("makefiles/00_helpers.mk", "makefiles/04_dag_exports.mk", "Makefile"):
            assert set(CheckQaTool.resolve_impacted_tests(repo_root, [mk_path])) == {t_check_qa, t_orc_iso, t_aws_iso}

        for sp_path in ("docs/ssot/yaml/specs/tool/TOOL_DEVEX_01.yaml", "docs/ssot/yaml/specs/global_arc/GLOBAL_ARC_28.yaml"):
            assert {t_yaml, t_perim, t_bind}.issubset(CheckQaTool.resolve_impacted_tests(repo_root, [sp_path]))
        assert {t_yaml, t_ini_sync}.issubset(CheckQaTool.resolve_impacted_tests(repo_root, ["docs/ssot/yaml/pipeline/build_daas_index_res12.yaml"]))
        assert t_gen_om in CheckQaTool.resolve_impacted_tests(repo_root, ["docs/missions/015_plan_medium_suite_tests_couverture_et_rapidite.md"])
        for root_f, exp_set in (
            ("docs/prompts/run_write.txt", {t_ssot_fr, t_ag_ops, t_mp_par}),
            ("meta_prompt.yaml", {t_ssot_fr, t_ag_ops, t_mp_par}),
            ("config/agent_harness_contract.yaml", {t_yaml, t_aws_iso, t_ag_ops}),
            ("AGENTS.md", {t_exp01, t_ssot_fr, t_aws_iso, t_ag_ops}),
            ("mypy.ini", {t_mro, t_mod_iso, t_orc_iso}),
            (".gitignore", {t_mod_iso, t_orc_iso}),
            ("config/audit_rules.yaml", {t_yaml, t_ws_int, t_check_qa}),
            ("Dockerfile.sandbox", {t_exp04}),
            ("requirements-sandbox.txt", {t_exp04}),
            ("docker-compose.yml", {t_arc42, t_exp04, t_val10, t_mod_iso}),
            (".dockerignore", {t_mod_iso}),
            ("docs/ssot/prompt_initio.txt", {t_ssot_fr, t_pub_ssot}),
        ):
            assert set(CheckQaTool.resolve_impacted_tests(repo_root, [root_f])) == exp_set

        dedup_res = CheckQaTool.resolve_impacted_tests(repo_root, ["config/contracts/contract_build_daas_index_res12.yaml", "config/ini/global_dags.ini"])
        assert dedup_res.count(t_ini_sync) == 1 and len(dedup_res) == len(set(dedup_res))
        dedup_ssot = CheckQaTool.resolve_impacted_tests(repo_root, ["docs/ssot/yaml/specs/tool/TOOL_DEVEX_01.yaml", "docs/ssot/yaml/pipeline/build_daas_index_res12.yaml"])
        assert dedup_ssot.count(t_yaml) == 1 and len(dedup_ssot) == len(set(dedup_ssot))
        dedup_mono = CheckQaTool.resolve_impacted_tests(repo_root, ["mypy.ini", ".gitignore"])
        assert dedup_mono.count(t_mod_iso) == 1 and dedup_mono.count(t_orc_iso) == 1 and len(dedup_mono) == len(set(dedup_mono))
        dedup_sbx = CheckQaTool.resolve_impacted_tests(repo_root, ["Dockerfile.sandbox", "requirements-sandbox.txt", "docker-compose.yml"])
        assert dedup_sbx.count(t_exp04) == 1 and len(dedup_sbx) == len(set(dedup_sbx))

        # 4. Zero false positives on non-matching extensions/docs and synthetic repo resilience
        for ignored_rel in (
            "README.md", "docs/guides/infra/bare_metal_and_dood.md", "config/csv/notes.txt", "config/contracts/notes.txt",
            "config/ini/notes.md", "config/templates/exports/notes.md", "makefiles/README.md", "Makefile.bak", "config/sources_catalog.yaml",
            "docs/ssot/yaml/specs/notes.txt", "docs/ssot/yaml/pipeline/notes.txt", "docs/missions/618_oneshot.md",
            "docs/missions/_archive/001_old.md", "docs/missions/015_notes.txt", "docs/prompts/README.md",
            "meta_prompt.yaml.bak", "docs/meta_prompt.yaml", "mypy.ini.bak", "docs/.gitignore", "config/audit_rules.yaml.bak",
            "Dockerfile.sandbox.bak", "requirements-sandbox.txt.bak", "docker-compose.yml.bak", "docs/.dockerignore", ".dockerignore.bak", "docs/prompt_initio.txt",
        ):
            assert CheckQaTool.resolve_impacted_tests(repo_root, [ignored_rel]) == []

        assert CheckQaTool.resolve_impacted_tests(
            s_repo, [
                "config/ini/global_dags.ini", "makefiles/00_helpers.mk", "docs/ssot/yaml/specs/tool/TOOL_DEVEX_01.yaml",
                "docs/missions/015_plan_medium_suite_tests_couverture_et_rapidite.md", "docs/prompts/run_write.txt", "meta_prompt.yaml",
                "mypy.ini", ".gitignore", "config/audit_rules.yaml", "Dockerfile.sandbox", "requirements-sandbox.txt", "docker-compose.yml", ".dockerignore", "docs/ssot/prompt_initio.txt",
            ],
        ) == []

        # 5. Fast loop integration on non-Python INI target: MYPY skipped, PYTEST executed with targeted governance tests
        fast_cmds: List[List[str]] = []
        fast_res = iter([
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Zero files exceed fractal ceilings.\n", stderr=""),
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="2 passed in 0.27s\n", stderr=""),
        ])

        def _spy_fast_run(cmd: List[str], *a: object, **kw: object) -> MagicMock:
            fast_cmds.append(list(cmd))
            return next(fast_res)

        out_buf = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=_spy_fast_run), redirect_stdout(out_buf):
            assert CheckQaTool(root_dir=repo_root).execute(fast=True, files="config/ini/global_dags.ini") == 0
        out_txt = out_buf.getvalue()
        assert "4. MYPY      : SKIP (no modified .py files)" in out_txt
        assert "5. PYTEST    : 2 passed in 0.27s" in out_txt
        assert len(fast_cmds) == 4 and "pytest" in fast_cmds[-1]
        assert t_ini_no_cmt in fast_cmds[-1] and t_ini_sync in fast_cmds[-1]
