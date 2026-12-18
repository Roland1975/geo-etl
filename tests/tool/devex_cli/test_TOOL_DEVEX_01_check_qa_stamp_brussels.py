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

        # 3. Non-Python SSOT declarative targeting on repo_root (5 families + Makefile + commercial CSV)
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
            assert t_check_qa in CheckQaTool.resolve_impacted_tests(repo_root, [mk_path])

        dedup_res = CheckQaTool.resolve_impacted_tests(repo_root, ["config/contracts/contract_build_daas_index_res12.yaml", "config/ini/global_dags.ini"])
        assert dedup_res.count(t_ini_sync) == 1 and len(dedup_res) == len(set(dedup_res))

        # 4. Zero false positives on non-matching extensions/docs and synthetic repo resilience
        for ignored_rel in (
            "README.md", "docs/guides/infra/bare_metal_and_dood.md", "config/csv/notes.txt", "config/contracts/notes.txt",
            "config/ini/notes.md", "config/templates/exports/notes.md", "makefiles/README.md", "Makefile.bak", "config/sources_catalog.yaml",
        ):
            assert CheckQaTool.resolve_impacted_tests(repo_root, [ignored_rel]) == []

        assert CheckQaTool.resolve_impacted_tests(s_repo, ["config/ini/global_dags.ini", "makefiles/00_helpers.mk"]) == []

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
