# tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py

import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.check_qa import CheckQaTool, main as check_qa_main


class TestToolDevex01CheckQa(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates autonomous CheckQaTool 4/4 QA tollgate, --fast Fail-Fast loop & Makefile surface."""

    def test_TOOL_DEVEX_01_check_qa_and_makefile_surface(self) -> None:
        ws = self.tmp_path / "qa_repo"
        (ws / "core").mkdir(parents=True)
        (ws / "tests/unit").mkdir(parents=True)
        sample_py = ws / "core/sample_mod.py"
        sample_py.write_text("# core/sample_mod.py\n\nx: int = 'bad'\ny = 2\n", encoding="utf-8")
        sample_test = ws / "tests/unit/test_sample_mod.py"
        sample_test.write_text("# tests/unit/test_sample_mod.py\nfrom core.sample_mod import y\n", encoding="utf-8")

        tool = CheckQaTool(root_dir=ws)
        ok_res = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Zero files exceed fractal ceilings.\n", stderr=""),
            MagicMock(returncode=0, stdout="Success: no issues found\n", stderr=""),
            MagicMock(returncode=0, stdout="100 passed in 2.00s\n", stderr=""),
        ]
        buf_ok = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=ok_res) as m_ok, contextlib.redirect_stdout(buf_ok):
            assert tool.execute() == 0
        assert not (ws / "tmp/last_error_report.txt").exists()
        assert m_ok.call_args_list[1].args[0][-2:] == ["tools/audit_fractal.py", "--dirty"]
        assert "2. FRACTAL   : OK\n" in buf_ok.getvalue()

        near_res = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Displayed: 2 files | Total OVER: 0 | NEAR >= 85%: 2\n", stderr=""),
            MagicMock(returncode=0, stdout="Success: no issues found\n", stderr=""),
            MagicMock(returncode=0, stdout="100 passed in 2.00s\n", stderr=""),
        ]
        buf_near = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=near_res), contextlib.redirect_stdout(buf_near):
            assert tool.execute() == 0
        assert "2. FRACTAL   : OK (NEAR: 2)" in buf_near.getvalue()

        fail_res = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=1, stdout="Total OVER: 1\ncore/sample_mod.py [400/350L] OVER\n", stderr=""),
            MagicMock(returncode=1, stdout="core/sample_mod.py:3: error: Incompatible types\n", stderr=""),
            MagicMock(returncode=0, stdout="100 passed in 2.00s\n", stderr=""),
        ]
        with patch("tools.check_qa.subprocess.run", side_effect=fail_res):
            assert tool.execute() == 1

        rep = ws / "tmp/last_error_report.txt"
        assert rep.is_file()
        rep_txt = rep.read_text(encoding="utf-8")
        assert "--- FAILED CHECK: 2. FRACTAL ---" in rep_txt
        assert "--- FAILED CHECK: 3. MYPY ---" in rep_txt
        assert "[SOURCE CONTEXT] core/sample_mod.py:3" in rep_txt
        assert ">> 0003 | x: int = 'bad'" in rep_txt

        custom_rep = self.tmp_path / "custom_err.txt"
        with patch("tools.check_qa.CheckQaTool", return_value=tool), patch("tools.check_qa.subprocess.run", side_effect=fail_res):
            assert check_qa_main(["--report-path", custom_rep.as_posix()]) == 1
        assert custom_rep.is_file()

        # 1. --fast nominal 5-step path with explicit --files, --k and NEAR visibility
        fast_ok = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Displayed: 2 files | Total OVER: 0 | NEAR >= 85%: 2\n", stderr=""),
            MagicMock(returncode=0, stdout="TARGETED WORKSPACE AUDIT OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Success: no issues found\n", stderr=""),
            MagicMock(returncode=0, stdout="1 passed in 0.25s\n", stderr=""),
        ]
        buf_fast = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=fast_ok) as m_run, contextlib.redirect_stdout(buf_fast):
            assert tool.execute(fast=True, files="core/sample_mod.py", k_expr="sample_mod") == 0
        cmds = [c.args[0] for c in m_run.call_args_list]
        assert len(cmds) == 5
        assert "tools/sync_headers.py" in cmds[0]
        assert cmds[1][-3:] == ["--dirty", "--files", "core/sample_mod.py"]
        assert cmds[2][-4:] == ["tools/audit_workspace.py", "--dirty", "--files", "core/sample_mod.py"]
        assert cmds[3][-2:] == ["mypy", "core/sample_mod.py"]
        assert cmds[4][-3:] == ["tests/", "-k", "sample_mod"]
        assert "2. FRACTAL   : OK (NEAR: 2)" in buf_fast.getvalue()

        # 2. --fast auto-detection via git status --porcelain (5 steps)
        git_auto = [
            MagicMock(returncode=0, stdout=" M core/sample_mod.py\n", stderr=""),
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Total OVER: 0\n", stderr=""),
            MagicMock(returncode=0, stdout="TARGETED WORKSPACE AUDIT OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Success: no issues found\n", stderr=""),
            MagicMock(returncode=0, stdout="1 passed in 0.20s\n", stderr=""),
        ]
        with patch("tools.check_qa.subprocess.run", side_effect=git_auto) as m_git:
            assert tool.execute(fast=True) == 0
        git_cmds = [c.args[0] for c in m_git.call_args_list]
        assert git_cmds[0] == ["git", "status", "--porcelain"]
        assert git_cmds[3][-2:] == ["tools/audit_workspace.py", "--dirty"]
        assert git_cmds[4][-2:] == ["mypy", "core/sample_mod.py"]
        assert "tests/unit/test_sample_mod.py" in git_cmds[5]

        # 3. --fast strict Fail-Fast: stops immediately on 2. FRACTAL and 3. WORKSPACE failures
        rep.unlink(missing_ok=True)
        fast_fail = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=1, stdout="Total OVER: 1\ncore/sample_mod.py [400/350L] OVER\n", stderr=""),
        ]
        with patch("tools.check_qa.subprocess.run", side_effect=fast_fail) as m_ff:
            assert tool.execute(fast=True, files="core/sample_mod.py", k_expr="sample_mod") == 1
        assert m_ff.call_count == 2
        assert rep.is_file() and "--- FAILED CHECK: 2. FRACTAL ---" in rep.read_text(encoding="utf-8")

        rep.unlink(missing_ok=True)
        ws_fail = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Total OVER: 0\n", stderr=""),
            MagicMock(returncode=1, stdout="[UNUSED IMPORT] core/sample_mod.py:1: unused import 'os'\n", stderr=""),
        ]
        with patch("tools.check_qa.subprocess.run", side_effect=ws_fail) as m_wsf:
            assert tool.execute(fast=True, files="core/sample_mod.py", k_expr="sample_mod") == 1
        assert m_wsf.call_count == 3
        assert rep.is_file() and "--- FAILED CHECK: 3. WORKSPACE ---" in rep.read_text(encoding="utf-8")

        # 4. Makefile surface: check-q, check-fast & make help documentation
        repo_root = Path(__file__).resolve().parents[3]
        mk_all = "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted((repo_root / "makefiles").glob("*.mk")))
        for obsolete in ("\nsession:", "\npatch:", "\nrollback:", "export-delta", "export_delta", "run_patches.py"):
            assert obsolete not in mk_all
        for doc_target in ("check-fast", "audit-workspace", "audit-fractal", "iso-activate", "iso", "runs-migrate", "export-validate", "update-paths", "infra-cache-purge", "make batch-tail"):
            assert doc_target in mk_all
        dry = subprocess.run(["make", "-n", "check-q"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "tools/check_qa.py" in dry.stdout
        dry_fast = subprocess.run(["make", "-n", "check-fast", "files=tools/check_qa.py", "k=check_qa"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "--fast" in dry_fast.stdout and "--files" in dry_fast.stdout and "--k" in dry_fast.stdout

        # 5. 100% .PHONY <-> make help parity, deprecated/underscore exclusion & canonical dry-runs
        help_txt = subprocess.run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        phony_targets = set()
        for mk_file in sorted((repo_root / "makefiles").glob("*.mk")):
            for line in mk_file.read_text(encoding="utf-8").splitlines():
                if line.startswith(".PHONY:"):
                    phony_targets.update(line.split(":", 1)[1].split())
        missing_from_help = sorted(t for t in phony_targets if t not in help_txt)
        assert missing_from_help == [], f"Undocumented .PHONY targets in make help: {missing_from_help}"
        deprecated_7 = ("fetch-overture", "prep-transit", "check-valhalla", "build-valhalla", "start-valhalla", "build-valhalla-isochrones", "prune-valhalla-cache")
        underscore_4 = ("audit_fractal", "export_validate", "export_validation", "update_paths")
        for t_excl in (*deprecated_7, *underscore_4, "activate", "etl-activate"):
            assert t_excl not in phony_targets, f"Excluded alias/deprecated target found in .PHONY: {t_excl}"
        for t_help_excl in (*deprecated_7, *underscore_4, "etl-activate"):
            assert t_help_excl not in help_txt, f"Excluded alias/deprecated target found in make help: {t_help_excl}"
        self.assert_makefiles_english_doc_contract(repo_root)

        iso_env = _isolated_batch_env(self.tmp_path / "batch_iso")
        for make_args, expected_tokens in (
            (["iso-activate", "stages=0-52"], ("tools/toggle_aliases.py", '--dag \\"iso\\"', "--stages", 'STAGES="0-52"')),
            (["iso-activate", "stages=0-40", "dag=infra"], ("tools/toggle_aliases.py", '--dag \\"infra\\"', "--stages", 'STAGES="0-40"')),
            (["iso"], ("main.py --dag iso",)),
            (["etl-activate", "stages=0-52"], ("tools/toggle_aliases.py", '--dag \\"iso\\"', "--stages", 'STAGES="0-52"')),
            (["activate", "aliases=0-52"], ("tools/toggle_aliases.py", '--dag \\"iso\\"', "--stages", 'STAGES="0-52"')),
            (["doc", "run=data/runs/ISO_DEMO"], ("tools/generate_docs.py", 'RUN_DIR="data/runs/ISO_DEMO"')),
            (["doc", "r=data/runs/ISO_DEMO"], ("tools/generate_docs.py", 'RUN_DIR="data/runs/ISO_DEMO"')),
            (["export-validate"], ("tools/export_validate.py",)),
            (["update-paths", "v=v1.62"], ("docs/v1.62",)),
            (["batch-tail", "lot=76"], ('batch_scheduler.py resolve-log --id "76"',)),
            (["batch-plan", "resume=1", "lot=76"], ("batch_scheduler.py resume", '--id "76"')),
            (["infra-activate", "stages=0-40", "drop=2026-11-26"], ("tools/toggle_aliases.py", "--drop", "2026-11-26")),
            (["infra-sources-status"], ("tools/prepare_infra_sources.py --status",)),
            (["runs-migrate", "dry_run=1", "clean_strays=1"], ("tools/migrate_runs_layout.py", "--dry-run", "--clean-strays")),
        ):
            dry_cmd = subprocess.run(["make", "-n", *make_args], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
            for tok in expected_tokens:
                assert tok in dry_cmd, f"Missing '{tok}' in make -n {make_args}: {dry_cmd}"

        for make_args, forbidden_flags in (
            (["infra-migrate", "to_v3=0", "rollback=0", "dry_run=0"], ("--to-v3", "--rollback", "--dry-run")),
            (["prune-valhalla-cache", "all=0"], ("--prune-all",)),
            (["audit-workspace", "clean=0"], ("--clean",)),
            (["audit-fractal", "all=0"], ("--all",)),
            (["fetch-overture", "lean=0", "all=0"], ("--lean", "--all")),
            (["runs-migrate", "dry_run=0", "clean_strays=0"], ("--dry-run", "--clean-strays")),
        ):
            dry_out = subprocess.run(["make", "-n", *make_args], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            for flag in forbidden_flags:
                assert flag not in dry_out, f"Flag {flag} unexpectedly enabled for {make_args}: {dry_out}"

        # 6. Host/container portability without PYTHONPATH, export boolean eval & audit_fractal space-split --files
        no_pypath_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        for cli_rel in ("tools/prepare_infra_sources.py", "tools/migrate_infra_layout.py", "tools/toi_country_selector.py", "tools/migrate_runs_layout.py"):
            res_help = subprocess.run([sys.executable, cli_rel, "--help"], cwd=str(repo_root), env=no_pypath_env, capture_output=True, text=True)
            assert res_help.returncode == 0, f"{cli_rel} --help failed without PYTHONPATH: {res_help.stderr}"
        exp_dry = subprocess.run(["make", "-n", "export", "tree=true", "yaml=NO", "all=NO"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--tree-only" in exp_dry and "--out \"tmp/repo_tree.txt\"" in exp_dry
        assert "--include-yaml" not in exp_dry and "--all" not in exp_dry
        frac_res = subprocess.run(
            [sys.executable, "tools/audit_fractal.py", "--files", "tools/check_qa.py tools/sql_probe.py", "--tool", "10"],
            cwd=str(repo_root), env=no_pypath_env, capture_output=True, text=True,
        )
        assert frac_res.returncode == 1 and "tools/check_qa.py" in frac_res.stdout and "tools/sql_probe.py" in frac_res.stdout
