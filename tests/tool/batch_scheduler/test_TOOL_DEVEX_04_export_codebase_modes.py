# tests/tool/batch_scheduler/test_TOOL_DEVEX_04_export_codebase_modes.py

import os, subprocess, sys, tempfile
from pathlib import Path
import pytest

from config.settings import load_config
from core.utils.utils_dag_routing import get_all_dag_stage_ids
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tools.export_codebase import ExportCodebaseTool, build_active_exclusions, collect_filtered_files, export_codebase, get_physical_files, should_skip_export_file
from tools.mixins.export_codebase import ExportAstSummarizerMixin, ExportStructuredSummarizerMixin
from tools.sync_headers import VERSION_LINE_RE, validate_file_header


class TestToolDevex04ExportCodebaseModes(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates Lean, YAML, Full, --tree-only, and --incl / --excl modes of export_codebase.py."""

    def test_TOOL_DEVEX_04_export_codebase_modes_and_header_validation(self) -> None:
        lean_excl = build_active_exclusions("", include_yaml=False, include_all=False)
        assert should_skip_export_file("tools/templates/pipeline.html.j2", [], lean_excl, []) is True
        assert should_skip_export_file("README.md", [], lean_excl, []) is True
        assert should_skip_export_file("docs/guides/infra/bare_metal_and_dood.md", [], lean_excl, []) is True
        assert should_skip_export_file("docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", [], lean_excl, []) is True
        assert should_skip_export_file("config/contracts/contract_build_daas_index_res12.yaml", [], lean_excl, []) is True
        assert should_skip_export_file("core/engine.py", [], lean_excl, []) is False

        yaml_excl = build_active_exclusions("", include_yaml=True, include_all=False)
        assert should_skip_export_file("tools/templates/pipeline.html.j2", [], yaml_excl, []) is True
        assert should_skip_export_file("docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", [], yaml_excl, []) is False

        all_excl = build_active_exclusions("", include_yaml=False, include_all=True)
        assert should_skip_export_file("tools/templates/pipeline.html.j2", [], all_excl, []) is False
        assert should_skip_export_file("README.md", [], all_excl, []) is False

        inc_pats = ["core/engine.py", "tests/reg/*"]
        assert ExportCodebaseTool._matches_any_pattern("core/engine.py", inc_pats) is True and should_skip_export_file("core/engine.py", inc_pats, lean_excl, []) is False
        assert ExportCodebaseTool._matches_any_pattern("tests/reg/wide_tables/test_REG_WIDE_01_wide_res12_and_query.py", inc_pats) is True and should_skip_export_file("tests/reg/wide_tables/test_REG_WIDE_01_wide_res12_and_query.py", inc_pats, lean_excl, []) is False
        assert ExportCodebaseTool._matches_any_pattern("executors/base_executor.py", inc_pats) is False and should_skip_export_file("executors/base_executor.py", inc_pats, lean_excl, []) is True

        with pytest.raises(ValueError, match="Fail-Fast Header Violation"):
            validate_file_header("core/dummy.py", "import os\nprint('missing header')\n")

        validate_file_header("core/dummy.py", "# core/dummy.py\nx = 1\n")

        with pytest.raises(ValueError, match="Obsolete VERSION ID Header Violation"):
            validate_file_header("core/dummy.py", "# core/dummy.py\n# VERSION ID: 01\nx = 1\n")

        with pytest.raises(ValueError, match="Obsolete VERSION ID Header Violation"):
            validate_file_header("core/dummy.py", "# core/dummy.py\nx = 1\n# VERSION ID: 02\n")

        ver = get_latest_doc_version()
        default_export_path = self.tmp_path / f"export_geo-etl_full_{ver}.txt"
        export_codebase(ver, inc_str="core/engine.py", out_path=str(default_export_path))
        export_txt = default_export_path.read_text(encoding="utf-8")
        assert f"{'=' * 40}\nFILE :" not in export_txt
        assert "# core/engine.py\n" in export_txt
        assert "# core/engine.py\n# VERSION ID:" not in export_txt
        assert not any(VERSION_LINE_RE.match(ln.strip()) for ln in export_txt.splitlines())

        tree_out = Path("tmp/repo_tree.txt") if Path("tmp/repo_tree.txt").is_file() else (self.tmp_path / "repo_tree_all.txt")
        if not tree_out.is_file():
            export_codebase(ver, include_all=True, tree_only=True, out_path=str(tree_out))
        tree_txt = tree_out.read_text(encoding="utf-8")
        assert tree_txt.splitlines()[1] == "GEO ETL REPOSITORY TREE EXPORT"
        assert "— BUILD:" not in tree_txt and "— VERSION:" not in tree_txt
        assert "[PROJECT DIRECTORY TREE]" in tree_txt
        assert "FORMAT: <filepath> [NL/MAXL!NEAR | def=N/MAX]" in tree_txt
        assert f"docs/{ver}/yaml/" in tree_txt
        assert "config/contracts/" in tree_txt
        assert "config/csv/" in tree_txt
        assert "core/engine.py [" in tree_txt
        assert "class ExportCodebaseTool(" in tree_txt and "def execute(" in tree_txt
        assert "creates=[" in tree_txt and "params=[" in tree_txt
        assert "spec_id=" in tree_txt and "contracts=[" in tree_txt and "stage_id=" in tree_txt
        assert "sections=[" in tree_txt and "rows=" in tree_txt and "cols(" in tree_txt
        assert "tests/" in tree_txt and "def test_" in tree_txt and "targets=[" in tree_txt
        assert "config/ini/iso_compute_tt_matrix_res12.ini [" in tree_txt
        ini_dep_lines = [ln for ln in tree_txt.splitlines() if ln.startswith("config/ini/") and "depends_on=[" in ln]
        expected_stage_inis = len(get_all_dag_stage_ids(load_config(apply_override=False)))
        assert len(ini_dep_lines) == expected_stage_inis, (
            f"Expected {expected_stage_inis} stage INIs across registered DAGs with depends_on=, got {len(ini_dep_lines)}"
        )
        rt_line = next(ln for ln in tree_txt.splitlines() if ln.startswith("config/csv/routing_tuples_cfg.csv "))
        pyr_line = next(ln for ln in tree_txt.splitlines() if ln.startswith("config/csv/pyramid_strata_nms_cfg.csv "))
        assert "cols(24)=[" in rt_line and ",+18]" in rt_line
        assert "cols(24)=[" in pyr_line and ",+18]" in pyr_line
        s50_line = next(ln for ln in tree_txt.splitlines() if ln.startswith("core/sql/overture_build_morphology_store/02a_ov_snapping_and_3d.sql "))
        assert "params=[" in s50_line and "creates=[" in s50_line
        t_lines = tree_out.read_text(encoding="utf-8").splitlines(keepends=True)
        tree_bytes = len(tree_txt.encode("utf-8"))
        assert len(t_lines) <= 1380, f"tmp/repo_tree.txt exceeded 1380 lines: {len(t_lines)} L"
        assert tree_bytes <= 192000, f"tmp/repo_tree.txt exceeded 192000 B: {tree_bytes} B"
        for st in range(0, len(t_lines), 200):
            slice_bytes = sum(len(f"{st + i + 1}: ".encode("utf-8")) + len(ln.encode("utf-8")) for i, ln in enumerate(t_lines[st : st + 200]))
            assert slice_bytes < 36000, f"Slice L{st + 1}..{st + 200} exceeded 36000 B: {slice_bytes} B"
        assert ExportAstSummarizerMixin in ExportCodebaseTool.__mro__
        assert ExportStructuredSummarizerMixin in ExportCodebaseTool.__mro__
        t_plain = tree_txt.splitlines()
        pcv_line = next(ln for ln in t_plain if "class ParquetContractValidator" in ln)
        assert "× get_*_contract()" in pcv_line and len(pcv_line) < 500
        assert ",+" in next(ln for ln in t_plain if "class ExportCodebaseTool(" in ln) and ";+" in next(ln for ln in t_plain if "class BatchSchedulerTool(" in ln)
        tel_idx = next(i for i, ln in enumerate(t_plain) if ln.startswith("core/telemetry_docker.py "))
        assert ";+5 defs" in t_plain[tel_idx + 1]
        uex_line = next(ln for ln in t_plain if ln.startswith("core/utils/utils_execution.py "))
        uex_pkg_line = next(ln for ln in t_plain if ln.startswith("core/utils/execution/__init__.py "))
        usp_line = next(ln for ln in t_plain if ln.startswith("core/udfs/udfs_spatial.py "))
        assert "exports(" not in uex_line and "exports=[" not in uex_line
        assert "exports(" in uex_pkg_line and ",+" in uex_pkg_line
        assert "exports(" in usp_line and ",+" in usp_line
        tt_ini_line = next(ln for ln in t_plain if ln.startswith("config/ini/iso_compute_tt_matrix_res12.ini "))
        assert "depends_on=[" in tt_ini_line and "sections=[" not in tt_ini_line
        sp07_line = next(ln for ln in t_plain if ln.startswith(f"docs/{ver}/yaml/specs/tool/TOOL_DEVEX_07.yaml "))
        spv11_line = next(ln for ln in t_plain if ln.startswith(f"docs/{ver}/yaml/specs/reg/REG_VAL_11.yaml "))
        assert ",+" in sp07_line and sp07_line.endswith("]") and sp07_line.split("test_binding=[", 1)[1].count(",") == 1
        assert ",+" in spv11_line and spv11_line.endswith("]") and spv11_line.split("test_binding=[", 1)[1].count(",") == 1
        assert "core/mixins/enrich_gtfs_layer_res12/__init__.py [" not in tree_txt
        assert "tools/mixins/generate_docs/__init__.py [" not in tree_txt
        assert "core/mixins/build_wide_feature_table_res12/__init__.py [" in tree_txt
        assert "creates=[]" not in tree_txt and "params=[]" not in tree_txt
        t_exact = next(ln for ln in t_plain if ln.startswith("tests/global_arc/anti_deadlock/test_GLOBAL_ARC_39_no_sql_in_pure_udfs.py "))
        t_ext = next(ln for ln in t_plain if ln.startswith("tests/tool/batch_scheduler/test_TOOL_DEVEX_04_export_codebase_modes.py "))
        assert " - " not in t_exact and "- +and_header_validation" in t_ext
        assert "def execute(7)" in tree_txt and "def get_duckdb_connection(5)" in tree_txt
        gtfs_sql_line = next(ln for ln in t_plain if ln.startswith("core/sql/enrich_gtfs_layer_res12/01_gtfs_snapping_and_nuisances.sql "))
        bp_sql_line = next(ln for ln in t_plain if ln.startswith("core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql "))
        eng_line = next(ln for ln in t_plain if ln.startswith("core/engine.py "))
        assert "creates=[" in gtfs_sql_line and "creates=[]" not in gtfs_sql_line
        assert "creates=[tmp_bp_res11_edges,{out_edges_table}]" in bp_sql_line and "creates=[]" not in bp_sql_line
        assert "tags=[GLOBAL-ARC-1,10,23,25,27,42]" in eng_line
        assert not any("tags=[" in ln for ln in t_plain if ln.startswith("tests/"))
        assert all(any("tags=[" in ln for ln in t_plain if ln.startswith(pfx)) for pfx in ("config/", "core/", "executors/", "tools/", "main.py "))
        m07_line = next(ln for ln in t_plain if ln.startswith("docs/missions/007_plan_medium_agy_forensics_et_guardrails.md "))
        m01_line = next(ln for ln in t_plain if ln.startswith("docs/missions/001_plan_medium_hygiene_dette_technique_et_fractales.md "))
        m06_line = next(ln for ln in t_plain if ln.startswith("docs/missions/006_write_medium_surface_cli_makefile_et_contrat_cqrs.md "))
        assert "[READ_ONLY_PLAN]" in m07_line and "[READ_ONLY_PLAN]" in m01_line and "[WRITE_COMMIT]" in m06_line
        assert not any("— docs/missions/" in ln for ln in t_plain if ln.startswith("docs/missions/"))
        mk_line = next(ln for ln in t_plain if ln.startswith("Makefile "))
        sh_line = next(ln for ln in t_plain if ln.startswith("tools/release.sh "))
        dc_line = next(ln for ln in t_plain if ln.startswith("docker-compose.yml "))
        mp_line = next(ln for ln in t_plain if ln.startswith("mypy.ini "))
        rq_line = next(ln for ln in t_plain if ln.startswith("requirements.txt "))
        ce_line = next(ln for ln in t_plain if ln.startswith("config/contracts/contract_overture_build_morphology_store.yaml "))
        mk00_line = next(ln for ln in t_plain if ln.startswith("makefiles/00_helpers.mk "))
        assert "includes=[" in mk_line and "targets=[]" not in tree_txt
        assert "vars=[" in sh_line and "vars=[]" not in tree_txt
        assert "services=[" in dc_line and "sections=[" in mp_line and "pkgs=" in rq_line
        assert "contracts=[" in ce_line and ",+" in ce_line
        assert "targets=[" in mk00_line and ",+" in mk00_line
        ceilings = ExportCodebaseTool._resolve_fractal_ceilings()
        assert ceilings["TEST"] == 300
        (self.tmp_path / "tools").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "tests").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "core/sql/dummy").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "tools/dummy_near.py").write_text("# tools/dummy_near.py\n" + "x = 1\n" * 212, encoding="utf-8")
        (self.tmp_path / "tools/dummy_ok.py").write_text("# tools/dummy_ok.py\n" + "x = 1\n" * 211, encoding="utf-8")
        (self.tmp_path / "tests/dummy_near.py").write_text("# tests/dummy_near.py\n" + "x = 1\n" * 254, encoding="utf-8")
        (self.tmp_path / "tests/dummy_ok.py").write_text("# tests/dummy_ok.py\n" + "x = 1\n" * 253, encoding="utf-8")
        (self.tmp_path / "core/sql/dummy/01_near.sql").write_text("-- core/sql/dummy/01_near.sql\n" + "SELECT 1;\n" * 101, encoding="utf-8")
        near_py = ExportCodebaseTool.summarize_repo_file_ast("tools/dummy_near.py", ceilings, root_dir=self.tmp_path)[0]
        ok_py = ExportCodebaseTool.summarize_repo_file_ast("tools/dummy_ok.py", ceilings, root_dir=self.tmp_path)[0]
        near_tst = ExportCodebaseTool.summarize_repo_file_ast("tests/dummy_near.py", ceilings, root_dir=self.tmp_path)[0]
        ok_tst = ExportCodebaseTool.summarize_repo_file_ast("tests/dummy_ok.py", ceilings, root_dir=self.tmp_path)[0]
        near_sql = ExportCodebaseTool.summarize_repo_file_ast("core/sql/dummy/01_near.sql", ceilings, root_dir=self.tmp_path)[0]
        assert "[213/250L!NEAR | def=0/-]" in near_py
        assert "[212/250L | def=0/-]" in ok_py and "!NEAR" not in ok_py
        assert "[255/300L!NEAR | def=0/-]" in near_tst
        assert "[254/300L | def=0/-]" in ok_tst and "!NEAR" not in ok_tst
        assert "[102/120L!NEAR]" in near_sql
        assert "core/__init__.py [" not in tree_txt
        assert "tools/mixins/export_codebase/__init__.py [" in tree_txt
        tpl_path = Path(f"docs/{ver}/prompt_initio.txt")
        tpl_raw = tpl_path.read_text(encoding="utf-8")
        assert len(tpl_raw.splitlines()) <= 35 and len(tpl_raw.encode("utf-8")) < 3500
        assert "# core/engine.py\n" not in tree_txt
        assert "VERSION ID:" not in tree_txt

        flt_out = self.tmp_path / "repo_tree_flt.txt"
        export_codebase(ver, inc_str="core/sql,config/csv", tree_only=True, out_path=str(flt_out))
        flt_txt = flt_out.read_text(encoding="utf-8")
        assert "core/sql/" in flt_txt and "config/csv/" in flt_txt
        assert "core/engine.py" not in flt_txt

        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
            export_codebase(ver, inc_str="nonexistent_dir_xyz/*", tree_only=True, out_path=str(flt_out))

        bid_out = self.tmp_path / "export_build_id.txt"
        ssot_out = self.tmp_path / "export_ssot.txt"
        export_codebase("b212-lot144.2", inc_str="core/engine.py", out_path=str(bid_out))
        export_codebase("ssot", inc_str="core/engine.py", out_path=str(ssot_out))
        assert "# core/engine.py\n" in bid_out.read_text(encoding="utf-8")
        assert "# core/engine.py\n" in ssot_out.read_text(encoding="utf-8")
        t_b1, t_b2 = self.tmp_path / "tree_b1.txt", self.tmp_path / "tree_b2.txt"
        export_codebase("b212-lot144.2", inc_str="core/engine.py", tree_only=True, out_path=str(t_b1))
        export_codebase("b999-lot999.9", inc_str="core/engine.py", tree_only=True, out_path=str(t_b2))
        assert t_b1.read_bytes() == t_b2.read_bytes() and "b212-lot144.2" not in t_b1.read_text(encoding="utf-8") and "b999-lot999.9" not in t_b2.read_text(encoding="utf-8")
        for bad_ver in ("1.62", "bad_ver"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"):
                export_codebase(bad_ver, inc_str="core/engine.py", out_path=str(bid_out))
        (self.tmp_path / "docs/ssot/yaml/specs/tool").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "docs/ssot/yaml/pipeline").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "docs/ssot/yaml/specs/tool/MOCK_SPEC.yaml").write_text(
            "# docs/ssot/yaml/specs/tool/MOCK_SPEC.yaml\nspecifications:\n  - id: \"TOOL-MOCK-01\"\n    perimeters: [\"DEVEX\"]\n    test_binding: \"test_mock.py\"\n",
            encoding="utf-8",
        )
        (self.tmp_path / "docs/ssot/yaml/pipeline/mock_stage.yaml").write_text(
            "# docs/ssot/yaml/pipeline/mock_stage.yaml\nsteps:\n  - id: \"mock_stage\"\n    qa_role: \"mock\"\n    ini_keys: []\n",
            encoding="utf-8",
        )
        ssot_sp = ExportCodebaseTool.summarize_repo_file_ast("docs/ssot/yaml/specs/tool/MOCK_SPEC.yaml", ceilings, root_dir=self.tmp_path)[0]
        ssot_pl = ExportCodebaseTool.summarize_repo_file_ast("docs/ssot/yaml/pipeline/mock_stage.yaml", ceilings, root_dir=self.tmp_path)[0]
        assert "[5/45L]" in ssot_sp and "spec_id=TOOL-MOCK-01" in ssot_sp and "test_binding=[test_mock.py]" in ssot_sp and ",+" not in ssot_sp
        assert "stage_id=mock_stage" in ssot_pl
        tool_specs = sorted(Path(f"docs/{ver}/yaml/specs/tool").glob("TOOL_*.yaml"))
        assert tool_specs, f"Expected TOOL_*.yaml specs under docs/{ver}/yaml/specs/tool"
        for sp in tool_specs:
            assert sp.stat().st_size < 46080, f"{sp.name} exceeds single read_file 46080 B limit ({sp.stat().st_size} B)"
        assert Path(f"docs/{ver}/yaml/specs/tool/TOOL_DEVEX_07.yaml").stat().st_size <= 28000

        repo_root, clean_env = Path(__file__).resolve().parents[3], {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with tempfile.TemporaryDirectory() as tmp_ext_s:
            ext_repo, ext_cwd = Path(tmp_ext_s) / "ext_repo", Path(tmp_ext_s) / "ext_cwd"
            ext_repo.mkdir(); ext_cwd.mkdir()
            ext_files = {
                "meta_prompt.yaml": "# meta_prompt.yaml\ndocument:\n  title: \"External Portable Repo\"\n",
                "docs/ssot/prompt_initio.txt": "# docs/ssot/prompt_initio.txt\nExternal prompt body.\n",
                "docs/ssot/yaml/specs/tool/TOOL_MOCK_01.yaml": "# docs/ssot/yaml/specs/tool/TOOL_MOCK_01.yaml\nspecifications:\n  - id: \"TOOL-MOCK-01\"\n    perimeters: [\"DEVEX\"]\n    test_binding: \"test_mock.py\"\n",
                "config/ini/global_dags.ini": "; config/ini/global_dags.ini\n[global]\nfractal_max_lines_prod = 350\nfractal_max_lines_sql_and_helpers = 120\nfractal_max_lines_tools = 200\nfractal_max_lines_test = 300\nfractal_max_lines_ini = 140\n[fractal_limits]\nmax_lines_yaml_spec = 45\nmax_lines_conftest = 60\n",
                "config/contracts/contract_demo.yaml": "# config/contracts/contract_demo.yaml\ncontracts:\n" + "".join(f"  - {{contract_id: \"c{i}\", executor: \"exec_demo\", columns: [a]}}\n" for i in range(1, 7)),
                "makefiles/00_helpers.mk": "# makefiles/00_helpers.mk\n" + "".join(f"t{i}:\n\t@true\n" for i in range(10)),
                "core/utils/utils_demo.py": "# core/utils/utils_demo.py\n__all__ = [\"alpha\", \"beta\", \"gamma\", \"delta\"]\n",
                "core/mixins/demo/__init__.py": "# core/mixins/demo/__init__.py\n__all__ = [\"DemoMixin\"]\n",
                "tools/sample_tool.py": "# tools/stale_name.py\ndef run_demo() -> int:\n    return 1\n",
            }
            for rel_f, content in ext_files.items():
                (ext_repo / rel_f).parent.mkdir(parents=True, exist_ok=True); (ext_repo / rel_f).write_text(content, encoding="utf-8")
            phys_ext = get_physical_files("ssot", root_dir=ext_repo)
            assert "tools/sample_tool.py" in phys_ext and "core/mixins/demo/__init__.py" not in phys_ext and "core/engine.py" not in phys_ext
            assert collect_filtered_files("ssot", include_all=True, root_dir=ext_repo)[0] == phys_ext
            assert ExportCodebaseTool._resolve_fractal_ceilings(root_dir=ext_repo)["TOOL"] == 200 and ExportCodebaseTool._resolve_fractal_ceilings(root_dir=ext_cwd)["TOOL"] == 250
            api_tree_path = export_codebase(include_all=True, tree_only=True, root_dir=ext_repo)
            assert api_tree_path == ext_repo / "tmp/repo_tree.txt" and (ext_repo / "tools/sample_tool.py").read_text(encoding="utf-8").startswith("# tools/sample_tool.py\n")
            api_full_path = export_codebase(include_yaml=True, include_all=True, root_dir=ext_repo)
            full_ext_txt = api_full_path.read_text(encoding="utf-8")
            assert api_full_path.parent == ext_repo / "tmp" and all(t in full_ext_txt for t in ("External Portable Repo", "TOOL-MOCK-01", "def run_demo()", "External prompt body."))
            cli_out_root, cli_out_cwd, script_p = ext_cwd / "tree_root_dir.txt", ext_cwd / "tree_cwd.txt", (repo_root / "tools/export_codebase.py").as_posix()
            p_root = subprocess.run([sys.executable, script_p, "--root-dir", ext_repo.as_posix(), "--all", "--tree-only", "--out", cli_out_root.as_posix()], cwd=ext_cwd.as_posix(), env=clean_env, capture_output=True, text=True)
            p_cwd = subprocess.run([sys.executable, script_p, "--all", "--tree-only", "--out", cli_out_cwd.as_posix()], cwd=ext_repo.as_posix(), env=clean_env, capture_output=True, text=True)
            assert p_root.returncode == 0 and p_cwd.returncode == 0 and cli_out_root.read_bytes() == cli_out_cwd.read_bytes() == api_tree_path.read_bytes()
            ext_tree_txt = api_tree_path.read_text(encoding="utf-8"); ext_lines = ext_tree_txt.splitlines()
            assert "/app" not in ext_tree_txt and "core/engine.py" not in ext_tree_txt and "core/mixins/demo/__init__.py" not in ext_tree_txt
            c_demo, m_demo = next(ln for ln in ext_lines if ln.startswith("config/contracts/contract_demo.yaml ")), next(ln for ln in ext_lines if ln.startswith("makefiles/00_helpers.mk "))
            s_demo, u_demo = next(ln for ln in ext_lines if ln.startswith("tools/sample_tool.py ")), next(ln for ln in ext_lines if ln.startswith("core/utils/utils_demo.py "))
            assert "contracts=[" in c_demo and ",+2]" in c_demo and "targets=[" in m_demo and ",+2]" in m_demo and "/200L" in s_demo and "[2/350L | def=0/0]" in u_demo and "exports" not in u_demo
