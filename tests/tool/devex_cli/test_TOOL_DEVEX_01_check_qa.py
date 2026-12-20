# tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py

import contextlib, io, json, os, subprocess, sys, tempfile, time
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from tests.base_test import BaseGeoETLTest
from tests.tool.batch_scheduler.mixin_batch_scheduler import _isolated_batch_env
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.base_tool import BaseCLITool
from tools.build_transit_baseline import TransitBaselineTool
from tools.check_qa import QA_STAMP_REL_PATH, CheckQaTool, main as check_qa_main
from tools.make_help import MakeHelpTool, main as make_help_main
from tools.mixins.export_validate.mixin_run_resolver import ValidationRunResolverMixin
import tools.mixins.sync_headers as sync_headers_pkg, tools.sync_headers as sync_headers_mod
from tools.qa_viewer import h3_to_geojson, main as qa_viewer_main
from tools.sync_headers import SyncHeadersTool, main as sync_headers_main
from tools.toggle_aliases import ToggleAliasesTool


class TestToolDevex01CheckQa(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-01] & [GLOBAL-ARC-27] Validates CheckQaTool 4/4 tollgate, stamp cache, --fast loop & Makefile surface."""

    def test_TOOL_DEVEX_01_check_qa_and_makefile_surface(self) -> None:
        ws = self.tmp_path / "qa_repo"
        (ws / "core").mkdir(parents=True); (ws / "tests/unit").mkdir(parents=True)
        (ws / "core/sample_mod.py").write_text("# core/sample_mod.py\n\nx: int = 'bad'\ny = 2\n", encoding="utf-8")
        (ws / "tests/unit/test_sample_mod.py").write_text("# tests/unit/test_sample_mod.py\nfrom core.sample_mod import y\n", encoding="utf-8")

        mk = lambda rc, out: MagicMock(returncode=rc, stdout=out, stderr="")
        tool = CheckQaTool(root_dir=ws)
        ok_res = [mk(0, "OK\n"), mk(0, "Zero files exceed fractal ceilings.\n"), mk(0, "Success: no issues found\n"), mk(0, "100 passed in 2.00s\n")]
        buf_ok = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=ok_res) as m_ok, contextlib.redirect_stdout(buf_ok): assert tool.execute() == 0
        assert not (ws / "tmp/last_error_report.txt").exists() and not (ws / QA_STAMP_REL_PATH).exists()
        assert m_ok.call_args_list[1].args[0][-2:] == ["tools/audit_fractal.py", "--dirty"] and "2. FRACTAL   : OK\n" in buf_ok.getvalue()
        near_res = [mk(0, "OK\n"), mk(0, "Displayed: 2 files | Total OVER: 0 | NEAR >= 85%: 2\n"), mk(0, "Success: no issues found\n"), mk(0, "100 passed in 2.00s\n")]
        buf_near = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=near_res), contextlib.redirect_stdout(buf_near): assert tool.execute() == 0
        assert "2. FRACTAL   : OK (NEAR: 2)" in buf_near.getvalue()
        fail_res = [mk(0, "OK\n"), mk(1, "Total OVER: 1\ncore/sample_mod.py [400/350L] OVER\n"), mk(1, "core/sample_mod.py:3: error: Incompatible types\n"), mk(0, "100 passed in 2.00s\n")]
        with patch("tools.check_qa.subprocess.run", side_effect=fail_res): assert tool.execute() == 1
        rep = ws / "tmp/last_error_report.txt"
        assert rep.is_file()
        rep_txt = rep.read_text(encoding="utf-8")
        assert "--- FAILED CHECK: 2. FRACTAL ---" in rep_txt and "--- FAILED CHECK: 3. MYPY ---" in rep_txt
        assert "[SOURCE CONTEXT] core/sample_mod.py:3" in rep_txt and ">> 0003 | x: int = 'bad'" in rep_txt
        custom_rep = self.tmp_path / "custom_err.txt"
        with patch("tools.check_qa.CheckQaTool", return_value=tool), patch("tools.check_qa.subprocess.run", side_effect=fail_res): assert check_qa_main(["--report-path", custom_rep.as_posix()]) == 1
        assert custom_rep.is_file()

        # 1. --fast nominal 5-step path with --no-tree, explicit --files, --k and NEAR visibility
        fast_ok = [mk(0, "OK\n"), mk(0, "Displayed: 2 files | Total OVER: 0 | NEAR >= 85%: 2\n"), mk(0, "TARGETED WORKSPACE AUDIT OK\n"), mk(0, "Success: no issues found\n"), mk(0, "1 passed in 0.25s\n")]
        buf_fast = io.StringIO()
        with patch("tools.check_qa.subprocess.run", side_effect=fast_ok) as m_run, contextlib.redirect_stdout(buf_fast):
            assert tool.execute(fast=True, files="core/sample_mod.py", k_expr="sample_mod") == 0
        cmds = [c.args[0] for c in m_run.call_args_list]
        assert len(cmds) == 5 and cmds[0][-2:] == ["tools/sync_headers.py", "--no-tree"] and cmds[1][-3:] == ["--dirty", "--files", "core/sample_mod.py"]
        assert cmds[2][-4:] == ["tools/audit_workspace.py", "--dirty", "--files", "core/sample_mod.py"] and cmds[3][-2:] == ["mypy", "core/sample_mod.py"] and cmds[4][-3:] == ["tests/", "-k", "sample_mod"]
        assert "2. FRACTAL   : OK (NEAR: 2)" in buf_fast.getvalue()

        # 1b. SyncHeadersTool sync_tree=False/True, DOC_VER_RE purge, CLI --no-tree & strict resolve_impacted_tests()
        assert not hasattr(sync_headers_mod, "DOC_VER_RE") and not hasattr(sync_headers_pkg, "DOC_VER_RE")
        assert SyncHeadersTool(root_dir=ws).execute(target_version=None, sync_tree=False) >= 0 and not (ws / "tmp/repo_tree.txt").exists()
        assert SyncHeadersTool(root_dir=ws).execute(target_version=None, sync_tree=True) >= 0 and (ws / "tmp/repo_tree.txt").is_file()
        with patch("tools.sync_headers.SyncHeadersTool") as m_sh:
            assert sync_headers_main(["--no-tree"]) == 0
            m_sh.return_value.execute.assert_called_once_with(target_version=None, sync_tree=False)
        (ws / "tests/unit/test_literal_mention.py").write_text("# tests/unit/test_literal_mention.py\nREF = 'core/sample_mod.py'\n", encoding="utf-8")
        (ws / "tools/mixins/demo_pkg").mkdir(parents=True); (ws / "tests/demo_pkg").mkdir(parents=True)
        (ws / "tools/demo_pkg.py").write_text("# tools/demo_pkg.py\nclass DemoTool: pass\n", encoding="utf-8")
        (ws / "tools/mixins/demo_pkg/mixin_part.py").write_text("# tools/mixins/demo_pkg/mixin_part.py\nclass PartMixin: pass\n", encoding="utf-8")
        (ws / "tests/demo_pkg/test_unrelated.py").write_text("# tests/demo_pkg/test_unrelated.py\nassert True\n", encoding="utf-8")
        (ws / "tests/unit/test_demo_pkg.py").write_text("# tests/unit/test_demo_pkg.py\nfrom tools.demo_pkg import DemoTool\n", encoding="utf-8")
        assert CheckQaTool.resolve_impacted_tests(ws, ["core/sample_mod.py"]) == ["tests/unit/test_sample_mod.py"]
        assert CheckQaTool.resolve_impacted_tests(ws, ["tools/mixins/demo_pkg/mixin_part.py"]) == ["tests/unit/test_demo_pkg.py"]

        # 2. --fast auto-detection via git status --porcelain & strict Fail-Fast on FRACTAL / WORKSPACE
        git_auto = [mk(0, " M core/sample_mod.py\n"), mk(0, "OK\n"), mk(0, "Total OVER: 0\n"), mk(0, "TARGETED WORKSPACE AUDIT OK\n"), mk(0, "Success: no issues found\n"), mk(0, "1 passed in 0.20s\n")]
        with patch("tools.check_qa.subprocess.run", side_effect=git_auto) as m_git: assert tool.execute(fast=True) == 0
        git_cmds = [c.args[0] for c in m_git.call_args_list]
        assert git_cmds[0] == ["git", "status", "--porcelain"] and git_cmds[3][-2:] == ["tools/audit_workspace.py", "--dirty"]
        assert git_cmds[4][-2:] == ["mypy", "core/sample_mod.py"] and "tests/unit/test_sample_mod.py" in git_cmds[5]
        rep.unlink(missing_ok=True)
        with patch("tools.check_qa.subprocess.run", side_effect=[mk(0, "OK\n"), mk(1, "Total OVER: 1\ncore/sample_mod.py [400/350L] OVER\n")]) as m_ff: assert tool.execute(fast=True, files="core/sample_mod.py", k_expr="sample_mod") == 1
        assert m_ff.call_count == 2 and rep.is_file() and "--- FAILED CHECK: 2. FRACTAL ---" in rep.read_text(encoding="utf-8")
        rep.unlink(missing_ok=True)
        with patch("tools.check_qa.subprocess.run", side_effect=[mk(0, "OK\n"), mk(0, "Total OVER: 0\n"), mk(1, "[UNUSED IMPORT] core/sample_mod.py:1: unused import 'os'\n")]) as m_wsf: assert tool.execute(fast=True, files="core/sample_mod.py", k_expr="sample_mod") == 1
        assert m_wsf.call_count == 3 and rep.is_file() and "--- FAILED CHECK: 3. WORKSPACE ---" in rep.read_text(encoding="utf-8")

        # 3. Full tmp/.check_qa_stamp.json & --use-stamp lifecycle on a real git init repository
        s_repo = self.tmp_path / "stamp_repo"; s_repo.mkdir(); real_run = subprocess.run
        for gcmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"]): real_run(gcmd, cwd=str(s_repo), check=True)
        (s_repo / ".gitignore").write_text("tmp/\n", encoding="utf-8"); (s_repo / "app.py").write_text("# app.py\nx = 1\n", encoding="utf-8")
        real_run(["git", "add", "."], cwd=str(s_repo), check=True); real_run(["git", "commit", "-q", "-m", "init"], cwd=str(s_repo), check=True)
        s_tool, stamp_p = CheckQaTool(root_dir=s_repo), s_repo / QA_STAMP_REL_PATH
        assert s_tool.check_stamp() is False
        it_ok = iter(ok_res)
        with patch("tools.check_qa.subprocess.run", side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else next(it_ok)): assert s_tool.execute() == 0
        assert stamp_p.is_file() and json.loads(stamp_p.read_text(encoding="utf-8"))["status"] == "4/4 OK"
        buf_st, t0 = io.StringIO(), time.perf_counter()
        with patch("tools.check_qa.CheckQaTool", return_value=s_tool), contextlib.redirect_stdout(buf_st): rc_st = check_qa_main(["--check-stamp"])
        assert rc_st == 0 and (time.perf_counter() - t0) < 0.2 and "[SKIP QA STAMP]" in buf_st.getvalue()
        buf_us, t1 = io.StringIO(), time.perf_counter()
        with patch("tools.check_qa.CheckQaTool", return_value=s_tool), patch("tools.check_qa.subprocess.run", side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else (_ for _ in ()).throw(AssertionError(f"QA ran on stamp hit: {cmd}"))), contextlib.redirect_stdout(buf_us): rc_us = check_qa_main(["--use-stamp"])
        assert rc_us == 0 and (time.perf_counter() - t1) < 0.2 and "[SKIP QA STAMP]" in buf_us.getvalue()
        (s_repo / "app.py").write_text("# app.py\nx = 2\n", encoding="utf-8")
        with patch("tools.check_qa.CheckQaTool", return_value=s_tool): assert check_qa_main(["--check-stamp"]) == 1
        it_us_miss = iter(ok_res)
        with patch("tools.check_qa.subprocess.run", side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else next(it_us_miss)) as m_us: assert s_tool.execute(use_stamp=True) == 0
        assert sum(1 for c in m_us.call_args_list if c.args[0] and c.args[0][0] != "git") == 4 and s_tool.check_stamp() is True
        real_run(["git", "checkout", "--", "app.py"], cwd=str(s_repo), check=True); assert s_tool.check_stamp() is False
        it_ok_rst = iter(ok_res)
        with patch("tools.check_qa.subprocess.run", side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else next(it_ok_rst)): assert s_tool.execute() == 0
        assert s_tool.check_stamp() is True
        (s_repo / "new_untracked.py").write_text("# new_untracked.py\n", encoding="utf-8"); assert s_tool.check_stamp() is False
        (s_repo / "new_untracked.py").unlink(); stamp_p.unlink()
        it_fok = iter(fast_ok)
        with patch("tools.check_qa.subprocess.run", side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else next(it_fok)): assert s_tool.execute(fast=True, files="app.py", k_expr="app") == 0
        assert not stamp_p.exists()
        it_ok2 = iter(ok_res)
        with patch("tools.check_qa.subprocess.run", side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else next(it_ok2)): assert s_tool.execute() == 0
        assert stamp_p.is_file()
        it_fail = iter(fail_res)
        with patch("tools.check_qa.subprocess.run", side_effect=lambda cmd, *a, **kw: real_run(cmd, *a, **kw) if cmd and cmd[0] == "git" else next(it_fail)): assert s_tool.execute() == 1
        assert not stamp_p.exists()

        # 4. Makefile surface: check-q (--use-stamp / force=1), check-fast, clean stamp purge & render_infra_status Stop-Loss
        repo_root = Path(__file__).resolve().parents[3]
        mk0_txt = (repo_root / "makefiles/00_helpers.mk").read_text(encoding="utf-8")
        mk_all = "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted((repo_root / "makefiles").glob("*.mk")))
        for obsolete in ("\nsession:", "\npatch:", "\nrollback:", "export-delta", "export_delta", "run_patches.py", "update-paths", "update_paths", "v1.62"): assert obsolete not in mk0_txt and obsolete not in mk_all
        for doc_target in ("check-fast", "audit-workspace", "audit-fractal", "iso-activate", "iso", "runs-migrate", "export-validate", "infra-cache-purge", "make batch-tail"): assert doc_target in mk_all
        dry_cq = real_run(["make", "-n", "check-q"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        dry_cq0 = real_run(["make", "-n", "check-q", "force=0"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        dry_cq1 = real_run(["make", "-n", "check-q", "force=1"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "tools/check_qa.py" in dry_cq and "--use-stamp" in dry_cq and "--use-stamp" in dry_cq0 and "tools/check_qa.py" in dry_cq1 and "--use-stamp" not in dry_cq1
        dry_fast = real_run(["make", "-n", "check-fast", "files=tools/check_qa.py", "k=check_qa"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--fast" in dry_fast and "--files" in dry_fast and "--k" in dry_fast
        assert "tmp/.check_qa_stamp.json" in real_run(["make", "-n", "clean"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert real_run(["make", "-n", "update-paths"], cwd=str(repo_root), capture_output=True, text=True).returncode != 0
        self.given_parquet("tb_st", {"id": "VARCHAR"}, [{"id": "'s1'"}], filename="tb_root/bhash16/transit_stop_baseline.parquet")
        st_cfg = {"global.infra_manifest_path": (self.tmp_path / "m.json").as_posix(), "global.valhalla_tiles_base_dir": (self.tmp_path / "tiles").as_posix(), "global.transit_baseline_dir": (self.tmp_path / "tb_root").as_posix()}
        st_ci = {"tiles_hash": "th16", "gtfs_bundle_hash": "bhash16", "profile_id": "be_v3", "cache_dir": self.tmp_path / "c1", "profile_cache_dir": self.tmp_path / "c2"}
        buf_inf = io.StringIO()
        with patch("tools.mixins.build_transit_baseline.mixin_infra_lifecycle.resolve_valhalla_cache_paths", return_value=st_ci), patch("tools.mixins.build_transit_baseline.mixin_infra_lifecycle.resolve_valhalla_v3_cache_paths", return_value={"osm_graph_hash": "osm16"}), patch.object(TransitBaselineTool, "check_valhalla_multimodal_health", side_effect=RuntimeError("ERR\n" + "X" * 500)), contextlib.redirect_stdout(buf_inf):
            inf_res = TransitBaselineTool.render_infra_status(st_cfg)
        inf_out = buf_inf.getvalue()
        assert inf_res["health_status"].startswith("UNHEALTHY (") and len(inf_res["health_status"]) <= 120 and inf_res["health_status"].endswith("...)") and "\n" not in inf_res["health_status"]
        assert len(inf_out.encode("utf-8")) <= 4096 and inf_res["parquets"] == 1 and "1" in inf_out and "get_duckdb_connection" not in (repo_root / "tools/mixins/build_transit_baseline/mixin_infra_lifecycle.py").read_text(encoding="utf-8")

        # 5. 100% .PHONY <-> make help parity, deprecated/underscore exclusion & canonical dry-runs
        help_txt = real_run(["make", "help"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        phony_targets = {t for mk_file in sorted((repo_root / "makefiles").glob("*.mk")) for ln in mk_file.read_text(encoding="utf-8").splitlines() if ln.startswith(".PHONY:") for t in ln.split(":", 1)[1].split()}
        assert sorted(t for t in phony_targets if t not in help_txt) == []
        deprecated_7 = ("fetch-overture", "prep-transit", "check-valhalla", "build-valhalla", "start-valhalla", "build-valhalla-isochrones", "prune-valhalla-cache")
        underscore_3 = ("audit_fractal", "export_validate", "export_validation")
        for t_excl in (*deprecated_7, *underscore_3, "update-paths", "update_paths", "activate", "etl-activate"): assert t_excl not in phony_targets
        for t_help_excl in (*deprecated_7, *underscore_3, "update-paths", "update_paths", "etl-activate"): assert t_help_excl not in help_txt
        self.assert_makefiles_english_doc_contract(repo_root)

        iso_env = _isolated_batch_env(self.tmp_path / "batch_iso")
        for make_args, expected_tokens in (
            (["iso-activate", "stages=0-52"], ("tools/toggle_aliases.py", '--dag \\"iso\\"', "--stages", 'STAGES="0-52"')),
            (["iso-activate", "stages=0-40", "dag=infra"], ("tools/toggle_aliases.py", '--dag \\"infra\\"', "--stages", 'STAGES="0-40"')),
            (["iso"], ("main.py --dag iso",)), (["etl-activate", "stages=0-52"], ("tools/toggle_aliases.py", '--dag \\"iso\\"', "--stages", 'STAGES="0-52"')),
            (["activate", "aliases=0-52"], ("tools/toggle_aliases.py", '--dag \\"iso\\"', "--stages", 'STAGES="0-52"')),
            (["doc", "run=data/runs/ISO_DEMO"], ("tools/generate_docs.py", 'RUN_DIR="data/runs/ISO_DEMO"')),
            (["doc", "r=data/runs/ISO_DEMO"], ("tools/generate_docs.py", 'RUN_DIR="data/runs/ISO_DEMO"')),
            (["export-validate"], ("tools/export_validate.py",)), (["batch-tail", "lot=76"], ('batch_scheduler.py resolve-log --id "76"',)),
            (["batch-plan", "resume=1", "lot=76"], ("batch_scheduler.py resume", '--id "76"')), (["infra-activate", "stages=0-40", "drop=2026-11-26"], ("tools/toggle_aliases.py", "--drop", "2026-11-26")),
            (["infra-sources-status"], ("tools/prepare_infra_sources.py --status",)), (["runs-migrate", "dry_run=1", "clean_strays=1"], ("tools/migrate_runs_layout.py", "--dry-run", "--clean-strays")),
        ):
            dry_cmd = real_run(["make", "-n", *make_args], cwd=str(repo_root), env=iso_env, capture_output=True, text=True, check=True).stdout
            for tok in expected_tokens: assert tok in dry_cmd, f"Missing '{tok}' in make -n {make_args}: {dry_cmd}"

        for make_args, forbidden_flags in (
            (["infra-migrate", "to_v3=0", "rollback=0", "dry_run=0"], ("--to-v3", "--rollback", "--dry-run")),
            (["prune-valhalla-cache", "all=0"], ("--prune-all",)), (["audit-workspace", "clean=0"], ("--clean",)),
            (["audit-fractal", "all=0"], ("--all",)), (["fetch-overture", "lean=0", "all=0"], ("--lean", "--all")),
            (["runs-migrate", "dry_run=0", "clean_strays=0"], ("--dry-run", "--clean-strays")),
        ):
            dry_out = real_run(["make", "-n", *make_args], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
            for flag in forbidden_flags: assert flag not in dry_out, f"Flag {flag} unexpectedly enabled for {make_args}: {dry_out}"

        # 6. Host/container portability without PYTHONPATH, export boolean eval & audit_fractal space-split --files
        no_pypath_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        for cli_rel in ("tools/prepare_infra_sources.py", "tools/migrate_infra_layout.py", "tools/toi_country_selector.py", "tools/migrate_runs_layout.py", "tools/sandbox_validator.py"):
            res_help = real_run([sys.executable, cli_rel, "--help"], cwd=str(repo_root), env=no_pypath_env, capture_output=True, text=True)
            assert res_help.returncode == 0, f"{cli_rel} --help failed without PYTHONPATH: {res_help.stderr}"
        assert [p.name for p in sorted((repo_root / "tools").glob("*.py")) if p.name not in ("__init__.py", "base_tool.py") and "sys.path" not in p.read_text(encoding="utf-8")] == []
        exp_dry = real_run(["make", "-n", "export", "tree=true", "yaml=NO", "all=NO"], cwd=str(repo_root), capture_output=True, text=True, check=True).stdout
        assert "--tree-only" in exp_dry and "--out \"tmp/repo_tree.txt\"" in exp_dry and "--include-yaml" not in exp_dry and "--all" not in exp_dry
        frac_res = real_run([sys.executable, "tools/audit_fractal.py", "--files", "tools/check_qa.py tools/sql_probe.py", "--tool", "10"], cwd=str(repo_root), env=no_pypath_env, capture_output=True, text=True)
        assert frac_res.returncode == 1 and "tools/check_qa.py" in frac_res.stdout and "tools/sql_probe.py" in frac_res.stdout

        # 7. DevEx CLI guards: anchored make_help, BaseCLITool doc, qa_viewer h3, export_validate tag & active_toi Fail-Fast
        assert MakeHelpTool(root_dir=repo_root).validate_makefile_docs() == [] and all(f"[TOOL-DEVEX-{i:02d}]" in (BaseCLITool.__doc__ or "") for i in range(1, 17))
        fk_mk = self.tmp_path / "fake_mk"; (fk_mk / "makefiles").mkdir(parents=True)
        for rel_mk in ("00_helpers.mk", "01_dag_overture.mk", "02_dag_infra.mk", "05_batch.mk"): (fk_mk / "makefiles" / rel_mk).write_text("", encoding="utf-8")
        (fk_mk / "makefiles/03_dag_iso.mk").write_text(".PHONY: activate\n# Purpose: Legacy\n# Examples:\n#   make activate\n#   make activate stages=0\nactivate:\n\t@true\n", encoding="utf-8")
        assert any("Excluded alias/deprecated target leaked in help output: activate" in i for i in MakeHelpTool(root_dir=fk_mk).validate_makefile_docs())
        with patch("tools.qa_viewer.h3", None):
            with pytest.raises(ImportError, match=r"\[TOOL-DEVEX-02\].*\[GLOBAL-ARC-27\]"): h3_to_geojson("88184a56a3fffff")
            assert qa_viewer_main(["--h3", "88184a56a3fffff"]) == 1
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-01\]"): ValidationRunResolverMixin.resolve_validation_run_dir("ISO_MISSING", runs_base_dir=self.tmp_path / "missing_runs")
        ini_dir, runs_dir, _, _ = self.setup_mock_ini_environment()
        (ini_dir / "00_global.ini").write_text("[global]\ntoi_uccle_commune = [4.31, 50.76, 4.40, 50.83]\nhalo_buffer_km = 0.0\noutput_base_dir = data/runs\n", encoding="utf-8")
        with patch("tools.mixins.toggle_aliases.mixin_stage_resolver.CONFIG", {}), pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\].*\[GLOBAL-CFG-2\]"):
            ToggleAliasesTool.generate_override_file({"ingest_overture_transit"}, self.EXECUTION_ORDER, ini_dir_name=ini_dir.as_posix(), override_dir=self.tmp_path / "ov", runs_base_dir=runs_dir)

        # 8. Portable MakeHelpTool root_dir / rules_path outside cwd=/app & Fail-Fast guards
        with tempfile.TemporaryDirectory() as ext_tmp:
            ext_mk = Path(ext_tmp)
            (ext_mk / "makefiles").mkdir(parents=True); (ext_mk / "config").mkdir(parents=True)
            (ext_mk / "makefiles/custom.mk").write_text(
                ".PHONY: demo-cmd\n# Purpose: Run custom demo\n# Examples:\n#   make demo-cmd\n#   make demo-cmd arg=1\ndemo-cmd:\n\t@true\nlegacy-alias:\n\t@true\n",
                encoding="utf-8",
            )
            loc_hr = ext_mk / "config/audit_rules.yaml"
            loc_hr.write_text("make_help:\n  makefile_sections:\n    - {file: 'makefiles/custom.mk', title: 'CUSTOM'}\n  deprecated_wrappers: ['legacy-alias']\n  underscore_aliases: []\n  extra_excluded_aliases: []\n", encoding="utf-8")
            alt_hr = ext_mk / "alt_help.yaml"
            alt_hr.write_text("make_help:\n  makefile_sections:\n    - {file: 'makefiles/custom.mk', title: 'CUSTOM'}\n  deprecated_wrappers: []\n  underscore_aliases: []\n  extra_excluded_aliases: []\n", encoding="utf-8")
            bad_hr = ext_mk / "bad_help.yaml"
            bad_hr.write_text("make_help:\n  makefile_sections: 'invalid'\n  deprecated_wrappers: []\n  underscore_aliases: []\n  extra_excluded_aliases: []\n", encoding="utf-8")
            mh_ext = MakeHelpTool(root_dir=ext_mk)
            assert mh_ext.validate_makefile_docs() == [] and "[CUSTOM]" in mh_ext.render_help() and "make demo-cmd" in mh_ext.render_help()
            assert any("legacy-alias" in i for i in mh_ext.validate_makefile_docs(rules_path=alt_hr))
            with contextlib.redirect_stdout(io.StringIO()):
                assert make_help_main(["--check", "--root-dir", ext_mk.as_posix(), "--rules-path", loc_hr.as_posix()]) == 0
                assert make_help_main(["--check", "--root-dir", ext_mk.as_posix(), "--rules-path", alt_hr.as_posix()]) == 1
            cli_mh = real_run([sys.executable, (repo_root / "tools/make_help.py").as_posix(), "--check", "--root-dir", ext_mk.as_posix(), "--rules-path", loc_hr.as_posix()], cwd=ext_tmp, env=no_pypath_env, capture_output=True, text=True)
            assert cli_mh.returncode == 0
            with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-01\]"):
                mh_ext.validate_makefile_docs(rules_path=ext_mk / "missing.yaml")
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-01\]"):
                mh_ext.render_help(rules_path=bad_hr)
