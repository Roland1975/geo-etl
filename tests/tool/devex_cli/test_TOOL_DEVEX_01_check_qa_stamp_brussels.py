# tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa_stamp_brussels.py

import ast
from datetime import datetime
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
