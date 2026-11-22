# tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py
# VERSION ID: 01

from pathlib import Path
import subprocess
from unittest.mock import MagicMock, patch

from tests.base_test import BaseGeoETLTest
from tools.check_qa import CheckQaTool, main as check_qa_main


class TestToolDevex01CheckQa(BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates autonomous CheckQaTool 4/4 QA tollgate, error report generation & Makefile surface."""

    def test_TOOL_DEVEX_01_check_qa_and_makefile_surface(self) -> None:
        ws = self.tmp_path / "qa_repo"
        (ws / "core").mkdir(parents=True)
        sample_py = ws / "core/sample_mod.py"
        sample_py.write_text(
            "# core/sample_mod.py\n# VERSION ID: 01\nx: int = 'bad'\ny = 2\n",
            encoding="utf-8",
        )

        tool = CheckQaTool(root_dir=ws)
        ok_res = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Zero files exceed fractal ceilings.\n", stderr=""),
            MagicMock(returncode=0, stdout="Success: no issues found\n", stderr=""),
            MagicMock(returncode=0, stdout="100 passed in 2.00s\n", stderr=""),
        ]
        with patch("tools.check_qa.subprocess.run", side_effect=ok_res):
            assert tool.execute() == 0
        assert not (ws / "tmp/last_error_report.txt").exists()

        fail_res = [
            MagicMock(returncode=0, stdout="OK\n", stderr=""),
            MagicMock(returncode=0, stdout="Total OVER: 1\ncore/sample_mod.py [400/350L] OVER\n", stderr=""),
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

        repo_root = Path(__file__).resolve().parents[3]
        mk_qa = (repo_root / "makefiles/03_qa_release.mk").read_text(encoding="utf-8")
        for obsolete in ("session:", "patch:", "rollback:", "export-delta", "export_delta", "run_patches.py"):
            assert obsolete not in mk_qa
        dry = subprocess.run(["make", "-n", "check-q"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "tools/check_qa.py" in dry.stdout
