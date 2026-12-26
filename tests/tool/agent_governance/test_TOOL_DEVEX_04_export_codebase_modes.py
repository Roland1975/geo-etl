# tests/tool/agent_governance/test_TOOL_DEVEX_04_export_codebase_modes.py

import ast, os, subprocess, sys
from pathlib import Path
import pytest

from core.utils.utils_dag_routing import get_all_dag_stage_ids
from core.utils.utils_logging_cli import get_latest_doc_version
from tests.base_test import BaseGeoETLTest
from tools.audit_dead_refs import AuditDeadRefsTool
from tools.audit_workspace import AuditWorkspaceTool
from tools.export_codebase import EXCLUDED_DIRS, ExportCodebaseTool, build_active_exclusions, collect_filtered_files, export_codebase, get_physical_files, should_skip_export_file, sync_repo_tree
from tools.mixins.audit_fractal.mixin_workspace_scanner import SKIP_DIRS, WorkspaceScannerMixin
from tools.mixins.export_codebase import ExportAstSummarizerMixin, ExportStructuredSummarizerMixin
from tools.mixins.export_codebase.mixin_ast_summarizer import _MAX_INLINE_AST_LINE, _MAX_TAGS_PER_GROUP
from tools.mixins.export_codebase.mixin_section_writer import _DEFAULT_FRACTAL_CEILINGS
from tools.mixins.export_codebase.mixin_structured_summarizer import _MAX_INI_DEPS
from tools.mixins.impact_graph.mixin_python_ast_impact import _BASENAME_SKIP_DIRS, PythonAstImpactMixin
from tools.mixins.sync_headers.mixin_header_synchronizer import EXCLUDED_DIRS as HDR_EXCLUDED_DIRS
from tools.sync_headers import VERSION_LINE_RE, sync_all_headers, validate_file_header


class TestToolDevex04ExportCodebaseModes(BaseGeoETLTest):
    """[TOOL-DEVEX-04] & [GLOBAL-ARC-31] Validates Lean, YAML, Full, --tree-only, and --incl / --excl modes of export_codebase.py."""

    def test_TOOL_DEVEX_04_export_codebase_modes_and_header_validation(self) -> None:
        lean_excl = build_active_exclusions("", include_yaml=False, include_all=False)
        assert all(should_skip_export_file(p, [], lean_excl, []) is True for p in ("tools/templates/pipeline.html.j2", "README.md", "docs/guides/infra/bare_metal_and_dood.md", "docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", "config/contracts/contract_build_daas_index_res12.yaml"))
        assert should_skip_export_file("core/engine.py", [], lean_excl, []) is False
        yaml_excl = build_active_exclusions("", include_yaml=True, include_all=False)
        assert should_skip_export_file("tools/templates/pipeline.html.j2", [], yaml_excl, []) is True and should_skip_export_file("docs/v1.21/yaml/specs/global_arc/GLOBAL_ARC_01.yaml", [], yaml_excl, []) is False
        all_excl = build_active_exclusions("", include_yaml=False, include_all=True)
        assert should_skip_export_file("tools/templates/pipeline.html.j2", [], all_excl, []) is False and should_skip_export_file("README.md", [], all_excl, []) is False
        inc_pats = ["core/engine.py", "tests/reg/*"]
        assert ExportCodebaseTool._matches_any_pattern("core/engine.py", inc_pats) is True and should_skip_export_file("core/engine.py", inc_pats, lean_excl, []) is False
        assert ExportCodebaseTool._matches_any_pattern("tests/reg/wide_tables/test_REG_WIDE_01_wide_res12_and_query.py", inc_pats) is True and should_skip_export_file("tests/reg/wide_tables/test_REG_WIDE_01_wide_res12_and_query.py", inc_pats, lean_excl, []) is False
        assert ExportCodebaseTool._matches_any_pattern("executors/base_executor.py", inc_pats) is False and should_skip_export_file("executors/base_executor.py", inc_pats, lean_excl, []) is True

        with pytest.raises(ValueError, match="Fail-Fast Header Violation"): validate_file_header("core/dummy.py", "import os\nprint('missing header')\n")
        validate_file_header("core/dummy.py", "# core/dummy.py\nx = 1\n")
        with pytest.raises(ValueError, match="Obsolete VERSION ID Header Violation"): validate_file_header("core/dummy.py", "# core/dummy.py\n# VERSION ID: 01\nx = 1\n")
        with pytest.raises(ValueError, match="Obsolete VERSION ID Header Violation"): validate_file_header("core/dummy.py", "# core/dummy.py\nx = 1\n# VERSION ID: 02\n")

        ver = get_latest_doc_version()
        default_export_path = self.tmp_path / f"export_geo-etl_full_{ver}.txt"
        export_codebase(ver, inc_str="core/engine.py", out_path=str(default_export_path))
        export_txt = default_export_path.read_text(encoding="utf-8")
        assert f"{'=' * 40}\nFILE :" not in export_txt and "# core/engine.py\n" in export_txt and "# core/engine.py\n# VERSION ID:" not in export_txt
        assert not any(VERSION_LINE_RE.match(ln.strip()) for ln in export_txt.splitlines())

        tree_out = Path("tmp/repo_tree.txt") if Path("tmp/repo_tree.txt").is_file() else (self.tmp_path / "repo_tree_all.txt")
        if not tree_out.is_file():
            export_codebase(ver, include_all=True, tree_only=True, out_path=str(tree_out))
        tree_txt = tree_out.read_text(encoding="utf-8")
        assert tree_txt.splitlines()[1] == "GEO ETL REPOSITORY TREE EXPORT" and "— BUILD:" not in tree_txt and "— VERSION:" not in tree_txt
        assert all(tok in tree_txt for tok in ("[PROJECT DIRECTORY TREE]", "FORMAT: <filepath> [NL/MAXL!NEAR | def=N/MAX]", f"docs/{ver}/yaml/", "docs/architecture/COMMERCIAL_EXPORTS_CHARTER.md ", "config/contracts/", "config/csv/", "core/engine.py [", "class ExportCodebaseTool(", "def execute(", "creates=[", "params=[", "spec_id=", "contracts=[", "stage_id=", "sections=[", "rows=", "cols(", "tests/", "def test_", "targets=[", "config/ini/iso_compute_tt_matrix_res12.ini ["))
        ini_dep_lines = [ln for ln in tree_txt.splitlines() if ln.startswith("config/ini/") and "depends_on=[" in ln]
        expected_stage_inis = len(get_all_dag_stage_ids(self.get_prod_config()))
        assert len(ini_dep_lines) == expected_stage_inis, f"Expected {expected_stage_inis} stage INIs with depends_on=, got {len(ini_dep_lines)}"
        rt_line = next(ln for ln in tree_txt.splitlines() if ln.startswith("config/csv/routing_tuples_cfg.csv "))
        pyr_line = next(ln for ln in tree_txt.splitlines() if ln.startswith("config/csv/pyramid_strata_nms_cfg.csv "))
        s50_line = next(ln for ln in tree_txt.splitlines() if ln.startswith("core/sql/overture_build_morphology_store/02a_ov_snapping_and_3d.sql "))
        assert "cols(24)=[" in rt_line and ",+18]" in rt_line and "cols(24)=[" in pyr_line and ",+18]" in pyr_line and "params=[" in s50_line and "creates=[" in s50_line
        t_lines, tree_bytes = tree_out.read_text(encoding="utf-8").splitlines(keepends=True), len(tree_txt.encode("utf-8"))
        assert len(t_lines) <= 1380 and tree_bytes <= 192000 and tree_bytes <= 176000
        for st in range(0, len(t_lines), 200):
            slice_bytes = sum(len(f"{st + i + 1}: ".encode("utf-8")) + len(ln.encode("utf-8")) for i, ln in enumerate(t_lines[st : st + 200]))
            assert slice_bytes < 36000 and slice_bytes < 32000 and slice_bytes < 30000 and slice_bytes < 28500, f"Slice L{st + 1}..{st + 200} exceeded 28500 B: {slice_bytes} B"
        assert ExportAstSummarizerMixin in ExportCodebaseTool.__mro__ and ExportStructuredSummarizerMixin in ExportCodebaseTool.__mro__
        t_plain = tree_txt.splitlines()
        pcv_line = next(ln for ln in t_plain if "class ParquetContractValidator" in ln)
        assert "× get_*_contract()" in pcv_line and len(pcv_line) < 500
        assert ",+" in next(ln for ln in t_plain if "class ExportCodebaseTool(" in ln) and ";+" in next(ln for ln in t_plain if "class BaseCLITool:" in ln)
        tel_idx = next(i for i, ln in enumerate(t_plain) if ln.startswith("core/telemetry_docker.py "))
        assert ";+6 defs" in t_plain[tel_idx + 1]
        uex_line = next(ln for ln in t_plain if ln.startswith("core/utils/utils_execution.py "))
        uex_pkg_line = next(ln for ln in t_plain if ln.startswith("core/utils/execution/__init__.py "))
        usp_line = next(ln for ln in t_plain if ln.startswith("core/udfs/udfs_spatial.py "))
        assert "exports(" not in uex_line and "exports=[" not in uex_line and "exports(" in uex_pkg_line and ",+" in uex_pkg_line and "exports(" in usp_line and ",+" in usp_line
        tt_ini_line = next(ln for ln in t_plain if ln.startswith("config/ini/iso_compute_tt_matrix_res12.ini "))
        assert "depends_on=[enrich_gtfs_layer_res12,build_daas_index_res12,+3]" in tt_ini_line and "sections=[" not in tt_ini_line
        tt_keys_part = tt_ini_line.split("keys=[", 1)[1]
        assert all(bp not in tt_keys_part for bp in ("enabled", "executor", "depends_on"))
        sp17_line = next(ln for ln in t_plain if ln.startswith(f"docs/{ver}/yaml/specs/tool/TOOL_DEVEX_17.yaml "))
        spv11_line = next(ln for ln in t_plain if ln.startswith(f"docs/{ver}/yaml/specs/reg/REG_VAL_11.yaml "))
        assert ",+" in sp17_line and sp17_line.endswith("]") and sp17_line.split("test_binding=[", 1)[1].count(",") == 1
        assert ",+" in spv11_line and spv11_line.endswith("]") and spv11_line.split("test_binding=[", 1)[1].count(",") == 1
        assert "core/mixins/enrich_gtfs_layer_res12/__init__.py [" not in tree_txt and "tools/mixins/generate_docs/__init__.py [" not in tree_txt and "core/mixins/build_wide_feature_table_res12/__init__.py [" in tree_txt
        assert "creates=[]" not in tree_txt and "params=[]" not in tree_txt
        t_exact = next(ln for ln in t_plain if ln.startswith("tests/global_arc/anti_deadlock/test_GLOBAL_ARC_39_no_sql_in_pure_udfs.py "))
        t_ext = next(ln for ln in t_plain if ln.startswith("tests/tool/agent_governance/test_TOOL_DEVEX_04_export_codebase_modes.py "))
        assert " - " not in t_exact and "- +and_header_validation" in t_ext and "def execute(7)" in tree_txt and "def get_duckdb_connection(5)" in tree_txt
        gtfs_sql_line = next(ln for ln in t_plain if ln.startswith("core/sql/enrich_gtfs_layer_res12/01_gtfs_snapping_and_nuisances.sql "))
        bp_sql_line = next(ln for ln in t_plain if ln.startswith("core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql "))
        eng_line = next(ln for ln in t_plain if ln.startswith("core/engine.py "))
        assert "creates=[" in gtfs_sql_line and "creates=[]" not in gtfs_sql_line and "creates=[tmp_bp_res11_edges,{out_edges_table}]" in bp_sql_line and "creates=[]" not in bp_sql_line
        bt_line = next(ln for ln in t_plain if ln.startswith("tools/base_tool.py "))
        assert _MAX_INLINE_AST_LINE == 180 and _MAX_TAGS_PER_GROUP == 6 and _MAX_INI_DEPS == 2 and "TOOL-DEVEX-01,02,03,04,05,06,+11" in bt_line
        assert "tags=[GLOBAL-ARC-1,10,23,25,27,42]" in eng_line and ",+" not in eng_line.split("tags=[", 1)[1].split("]", 1)[0] and not any("tags=[" in ln for ln in t_plain if ln.startswith(("tests/", "core/sql/")) or "/mixins/" in ln.split(" ", 1)[0])
        assert all(any("tags=[" in ln for ln in t_plain if ln.startswith(pfx)) for pfx in ("config/", "core/audit/", "core/udfs/", "core/utils/", "core/logic_", "executors/", "tools/", "main.py ", "makefiles/", "docker-compose.yml "))
        m07_line = next(ln for ln in t_plain if ln.startswith("docs/missions/007_plan_medium_agy_forensics_et_guardrails.md "))
        m01_line = next(ln for ln in t_plain if ln.startswith("docs/missions/001_plan_high_synchronisation_missions_generiques.md "))
        m06_line = next(ln for ln in t_plain if ln.startswith("docs/missions/006_plan_medium_surface_cli_makefile_et_contrat_cqrs.md "))
        m24_line = next(ln for ln in t_plain if ln.startswith("docs/missions/024_read_medium_audit_couverture_et_fraicheur_guides.md "))
        assert "[READ_ONLY_PLAN]" in m07_line and "[READ_ONLY_PLAN]" in m01_line and "[READ_ONLY_PLAN]" in m06_line and "[READ_ONLY]" in m24_line and not any("— docs/missions/" in ln for ln in t_plain if ln.startswith("docs/missions/"))
        mk_line, sh_line = next(ln for ln in t_plain if ln.startswith("Makefile ")), next(ln for ln in t_plain if ln.startswith("tools/release.sh "))
        dc_line, mp_line, rq_line = next(ln for ln in t_plain if ln.startswith("docker-compose.yml ")), next(ln for ln in t_plain if ln.startswith("mypy.ini ")), next(ln for ln in t_plain if ln.startswith("requirements.txt "))
        ce_line, mk00_line = next(ln for ln in t_plain if ln.startswith("config/contracts/contract_overture_build_morphology_store.yaml ")), next(ln for ln in t_plain if ln.startswith("makefiles/00_helpers.mk "))
        assert "includes=[" in mk_line and "targets=[]" not in tree_txt and "vars=[" in sh_line and "vars=[]" not in tree_txt
        assert "services=[" in dc_line and "sections=[" in mp_line and "pkgs=" in rq_line and "contracts=[" in ce_line and ",+" in ce_line and "targets=[" in mk00_line and ",+" in mk00_line

        ceilings = ExportCodebaseTool._resolve_fractal_ceilings()
        assert ceilings["TEST"] == 300
        for d_sub in ("tools", "tests", "core/sql/dummy"): (self.tmp_path / d_sub).mkdir(parents=True, exist_ok=True)
        for rel_d, txt_d in (("tools/dummy_near.py", "# tools/dummy_near.py\n" + "x = 1\n" * 212), ("tools/dummy_ok.py", "# tools/dummy_ok.py\n" + "x = 1\n" * 211), ("tests/dummy_near.py", "# tests/dummy_near.py\n" + "x = 1\n" * 254), ("tests/dummy_ok.py", "# tests/dummy_ok.py\n" + "x = 1\n" * 253), ("core/sql/dummy/01_near.sql", "-- core/sql/dummy/01_near.sql\n-- [GLOBAL-ARC-10]\n" + "SELECT 1;\n" * 100)):
            (self.tmp_path / rel_d).write_text(txt_d, encoding="utf-8")
        near_py, ok_py = ExportCodebaseTool.summarize_repo_file_ast("tools/dummy_near.py", ceilings, root_dir=self.tmp_path)[0], ExportCodebaseTool.summarize_repo_file_ast("tools/dummy_ok.py", ceilings, root_dir=self.tmp_path)[0]
        near_tst, ok_tst = ExportCodebaseTool.summarize_repo_file_ast("tests/dummy_near.py", ceilings, root_dir=self.tmp_path)[0], ExportCodebaseTool.summarize_repo_file_ast("tests/dummy_ok.py", ceilings, root_dir=self.tmp_path)[0]
        near_sql = ExportCodebaseTool.summarize_repo_file_ast("core/sql/dummy/01_near.sql", ceilings, root_dir=self.tmp_path)[0]
        assert "[213/250L!NEAR | def=0/-]" in near_py and "[212/250L | def=0/-]" in ok_py and "!NEAR" not in ok_py and "[255/300L!NEAR | def=0/-]" in near_tst and "[254/300L | def=0/-]" in ok_tst and "!NEAR" not in ok_tst and "[102/120L!NEAR]" in near_sql and "tags=[" not in near_sql
        assert "core/__init__.py [" not in tree_txt and "tools/mixins/export_codebase/__init__.py [" in tree_txt and "# core/engine.py\n" not in tree_txt and "VERSION ID:" not in tree_txt
        tpl_raw = Path(f"docs/{ver}/prompt_initio.txt").read_text(encoding="utf-8")
        assert len(tpl_raw.splitlines()) <= 35 and len(tpl_raw.encode("utf-8")) < 3500

        flt_out = self.tmp_path / "repo_tree_flt.txt"
        export_codebase(ver, inc_str="core/sql,config/csv", tree_only=True, out_path=str(flt_out))
        flt_txt = flt_out.read_text(encoding="utf-8")
        assert "core/sql/" in flt_txt and "config/csv/" in flt_txt and "core/engine.py" not in flt_txt
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"): export_codebase(ver, inc_str="nonexistent_dir_xyz/*", tree_only=True, out_path=str(flt_out))
        bid_out, ssot_out, ext_bid = self.tmp_path / "export_build_id.txt", self.tmp_path / "export_ssot.txt", "b0766-lot325.0__geo-etl__20261223T153409"
        export_codebase("b212-lot144.2", inc_str="core/engine.py", out_path=str(bid_out))
        export_codebase(ext_bid, inc_str="core/engine.py", out_path=str(self.tmp_path / "export_ext_bid.txt"))
        export_codebase("ssot", inc_str="core/engine.py", out_path=str(ssot_out))
        assert "# core/engine.py\n" in bid_out.read_text(encoding="utf-8") and "# core/engine.py\n" in (self.tmp_path / "export_ext_bid.txt").read_text(encoding="utf-8") and "# core/engine.py\n" in ssot_out.read_text(encoding="utf-8")
        t_b1, t_b2, t_bext = self.tmp_path / "tree_b1.txt", self.tmp_path / "tree_b2.txt", self.tmp_path / "tree_bext.txt"
        export_codebase("b212-lot144.2", inc_str="core/engine.py", tree_only=True, out_path=str(t_b1))
        export_codebase("b999-lot999.9", inc_str="core/engine.py", tree_only=True, out_path=str(t_b2))
        export_codebase(ext_bid, inc_str="core/engine.py", tree_only=True, out_path=str(t_bext))
        assert t_b1.read_bytes() == t_b2.read_bytes() == t_bext.read_bytes() and "b212-lot144.2" not in t_b1.read_text(encoding="utf-8") and "b999-lot999.9" not in t_b2.read_text(encoding="utf-8") and ext_bid not in t_bext.read_text(encoding="utf-8")
        for bad_ver in ("1.62", "bad_ver", "b42-lot12.3x", "b123456-lot1.0", "b0766-lot325.0__BAD__20261223T153409", "b0766-lot325.0__geo-etl__20261223"):
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-04\]"): export_codebase(bad_ver, inc_str="core/engine.py", out_path=str(bid_out))
        (self.tmp_path / "docs/ssot/yaml/specs/tool").mkdir(parents=True, exist_ok=True); (self.tmp_path / "docs/ssot/yaml/pipeline").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "docs/ssot/yaml/specs/tool/MOCK_SPEC.yaml").write_text("# docs/ssot/yaml/specs/tool/MOCK_SPEC.yaml\nspecifications:\n  - id: \"TOOL-MOCK-01\"\n    perimeters: [\"DEVEX\"]\n    test_binding: \"test_mock.py\"\n", encoding="utf-8")
        (self.tmp_path / "docs/ssot/yaml/pipeline/mock_stage.yaml").write_text("# docs/ssot/yaml/pipeline/mock_stage.yaml\nsteps:\n  - id: \"mock_stage\"\n    qa_role: \"mock\"\n    ini_keys: []\n", encoding="utf-8")
        ssot_sp = ExportCodebaseTool.summarize_repo_file_ast("docs/ssot/yaml/specs/tool/MOCK_SPEC.yaml", ceilings, root_dir=self.tmp_path)[0]
        ssot_pl = ExportCodebaseTool.summarize_repo_file_ast("docs/ssot/yaml/pipeline/mock_stage.yaml", ceilings, root_dir=self.tmp_path)[0]
        assert "[5/45L]" in ssot_sp and "spec_id=TOOL-MOCK-01" in ssot_sp and "test_binding=[test_mock.py]" in ssot_sp and ",+" not in ssot_sp and "stage_id=mock_stage" in ssot_pl
        assert "perimeters=" not in ssot_sp and " p=" not in ssot_sp and "qa_role=mock" in ssot_pl
        (self.tmp_path / "docs/ssot/yaml/specs/tool/MOCK_SPEC2.yaml").write_text("# docs/ssot/yaml/specs/tool/MOCK_SPEC2.yaml\nspecifications:\n  - id: \"TOOL-MOCK-02\"\n    perimeters: [\"DEVEX\", \"GLOBAL\"]\n    test_binding: \"test_mock.py\"\n", encoding="utf-8")
        (self.tmp_path / "docs/ssot/yaml/pipeline/mock_same.yaml").write_text("# docs/ssot/yaml/pipeline/mock_same.yaml\nsteps:\n  - id: \"mock_same\"\n    qa_role: \"mock_same\"\n    ini_keys: []\n", encoding="utf-8")
        (self.tmp_path / "config/ini").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "config/ini/mock_stage.ini").write_text("; config/ini/mock_stage.ini\n[mock_stage]\nenabled = true\nexecutor = exec_mock\ndepends_on = [\"s0\"]\nalpha = 1\nbeta = 2\ngamma = 3\ndelta = 4\n", encoding="utf-8")
        (self.tmp_path / "docs/missions").mkdir(parents=True, exist_ok=True)
        (self.tmp_path / "docs/missions/049_demo.md").write_text("<!-- MODE: WRITE_COMMIT -->\n# Mission 049 [WRITE_COMMIT] — A very long descriptive mission title exceeding thirty nine chars\n", encoding="utf-8")
        (self.tmp_path / "tools/demo_cls.py").write_text("# tools/demo_cls.py\nclass PubCls:\n    def __init__(self) -> None: pass\n    def _helper(self) -> None: pass\n    def run(self, x: int) -> int: return x\nclass PrivOnly:\n    def __init__(self) -> None: pass\n    def _only_priv(self) -> None: pass\n", encoding="utf-8")
        (self.tmp_path / "tests/test_TOOL_MOCK_01_alpha_beta.py").write_text("# tests/test_TOOL_MOCK_01_alpha_beta.py\nclass T:\n    def test_TOOL_MOCK_01_gamma_delta(self) -> None: pass\n", encoding="utf-8")
        ssot_sp2 = ExportCodebaseTool.summarize_repo_file_ast("docs/ssot/yaml/specs/tool/MOCK_SPEC2.yaml", ceilings, root_dir=self.tmp_path)[0]
        ssot_pl_same = ExportCodebaseTool.summarize_repo_file_ast("docs/ssot/yaml/pipeline/mock_same.yaml", ceilings, root_dir=self.tmp_path)[0]
        ini_sum = ExportCodebaseTool.summarize_repo_file_ast("config/ini/mock_stage.ini", ceilings, root_dir=self.tmp_path)[0]
        md_sum = ExportCodebaseTool.summarize_repo_file_ast("docs/missions/049_demo.md", ceilings, root_dir=self.tmp_path)[0]
        cls_sum = "\n".join(ExportCodebaseTool.summarize_repo_file_ast("tools/demo_cls.py", ceilings, root_dir=self.tmp_path))
        tst_sum = ExportCodebaseTool.summarize_repo_file_ast("tests/test_TOOL_MOCK_01_alpha_beta.py", ceilings, root_dir=self.tmp_path)[0]
        assert " p=2 " in ssot_sp2 and "qa_role=" not in ssot_pl_same and "keys=[alpha,beta,gamma,+1]" in ini_sum
        assert "[WRITE_COMMIT] — A very long descriptive mission titl..." in md_sum and "Mission 049" not in md_sum
        assert "class PubCls: def run(1)" in cls_sum and "__init__" not in cls_sum and "_helper" not in cls_sum and "class PrivOnly: def _only_priv()" in cls_sum and "- ~gamma_delta" in tst_sum
        (self.tmp_path / "config/ini/mock_many_deps.ini").write_text("; config/ini/mock_many_deps.ini\n[mock_many_deps]\ndepends_on = [\"s0\", \"s1\", \"s2\", \"s3\"]\n", encoding="utf-8")
        (self.tmp_path / "config/ini/mock_empty_deps.ini").write_text("; config/ini/mock_empty_deps.ini\n[mock_empty_deps]\ndepends_on = []\n", encoding="utf-8")
        (self.tmp_path / "tools/demo_tags_wrap.py").write_text("# tools/demo_tags_wrap.py\n# " + " ".join(f"[TOOL-MOCK-0{i}]" for i in range(1, 9)) + "\nclass VeryLongDemoClassNameForInlineWrapCheck:\n    def very_long_method_name_forcing_two_lines_over_180_chars(self, a: int, b: int) -> int: return a + b\n", encoding="utf-8")
        assert "depends_on=[s0,s1,+2]" in ExportCodebaseTool.summarize_repo_file_ast("config/ini/mock_many_deps.ini", ceilings, root_dir=self.tmp_path)[0] and "depends_on=[]" in ExportCodebaseTool.summarize_repo_file_ast("config/ini/mock_empty_deps.ini", ceilings, root_dir=self.tmp_path)[0]
        wrap_lines = ExportCodebaseTool.summarize_repo_file_ast("tools/demo_tags_wrap.py", ceilings, root_dir=self.tmp_path)
        assert len(wrap_lines) == 2 and "tags=[TOOL-MOCK-01,02,03,04,05,06,+2]" in wrap_lines[0] and len(wrap_lines[0]) + 3 + len(wrap_lines[1].strip()) > _MAX_INLINE_AST_LINE
        tool_specs = sorted(Path(f"docs/{ver}/yaml/specs/tool").glob("TOOL_*.yaml"))
        assert tool_specs and all(sp.stat().st_size < 46080 for sp in tool_specs) and Path(f"docs/{ver}/yaml/specs/tool/TOOL_DEVEX_07.yaml").stat().st_size <= 28000

        repo_root, clean_env = Path(__file__).resolve().parents[3], {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        ext_root = self.tmp_path / "ext_portability"; ext_root.mkdir()
        assert not ext_root.resolve().is_relative_to(repo_root.resolve())
        ext_repo, ext_cwd = ext_root / "ext_repo", ext_root / "ext_cwd"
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
            "docs/architecture/ARCH_DOC.md": "# docs/architecture/ARCH_DOC.md\nArchitecture charter.\n",
            "docs/architecture/ignored.txt": "ignored\n",
            "tools/sample_tool.py": "# tools/stale_name.py\ndef run_demo() -> int:\n    return 1\n",
        }
        for rel_f, content in ext_files.items():
            (ext_repo / rel_f).parent.mkdir(parents=True, exist_ok=True); (ext_repo / rel_f).write_text(content, encoding="utf-8")
        phys_ext = get_physical_files("ssot", root_dir=ext_repo)
        assert "tools/sample_tool.py" in phys_ext and "docs/architecture/ARCH_DOC.md" in phys_ext and "docs/architecture/ignored.txt" not in phys_ext and "core/mixins/demo/__init__.py" not in phys_ext and "core/engine.py" not in phys_ext and collect_filtered_files("ssot", include_all=True, root_dir=ext_repo)[0] == phys_ext
        assert ExportCodebaseTool._resolve_fractal_ceilings(root_dir=ext_repo)["TOOL"] == 200 and ExportCodebaseTool._resolve_fractal_ceilings(root_dir=ext_cwd) == _DEFAULT_FRACTAL_CEILINGS
        api_tree_path = export_codebase(include_all=True, tree_only=True, root_dir=ext_repo)
        assert api_tree_path == ext_repo / "tmp/repo_tree.txt" and (ext_repo / "tools/sample_tool.py").read_text(encoding="utf-8").startswith("# tools/sample_tool.py\n")
        api_full_path = export_codebase(include_yaml=True, include_all=True, root_dir=ext_repo)
        ext_named_full = export_codebase(ext_bid, inc_str="tools/sample_tool.py", root_dir=ext_repo)
        assert ext_named_full.name == f"export_geo-etl_full_{ext_bid}.txt" and ext_named_full.is_file()
        full_ext_txt = api_full_path.read_text(encoding="utf-8")
        assert api_full_path.parent == ext_repo / "tmp" and all(t in full_ext_txt for t in ("External Portable Repo", "TOOL-MOCK-01", "def run_demo()", "External prompt body."))
        cli_out_root, cli_out_cwd, script_p = ext_cwd / "tree_root_dir.txt", ext_cwd / "tree_cwd.txt", (repo_root / "tools/export_codebase.py").as_posix()
        p_root = subprocess.run([sys.executable, script_p, "--root-dir", ext_repo.as_posix(), "--all", "--tree-only", "--out", cli_out_root.as_posix()], cwd=ext_cwd.as_posix(), env=clean_env, capture_output=True, text=True)
        p_cwd = subprocess.run([sys.executable, script_p, "--all", "--tree-only", "--out", cli_out_cwd.as_posix()], cwd=ext_repo.as_posix(), env=clean_env, capture_output=True, text=True)
        assert p_root.returncode == 0 and p_cwd.returncode == 0 and cli_out_root.read_bytes() == cli_out_cwd.read_bytes() == api_tree_path.read_bytes()
        ext_tree_txt = api_tree_path.read_text(encoding="utf-8"); ext_lines = ext_tree_txt.splitlines()
        assert "/app" not in ext_tree_txt and "core/engine.py" not in ext_tree_txt and "core/mixins/demo/__init__.py" not in ext_tree_txt and "docs/architecture/ARCH_DOC.md " in ext_tree_txt and "docs/architecture/ignored.txt" not in ext_tree_txt
        good_arch = ext_repo / "docs/architecture/ARCH_DOC.md"
        assert AuditWorkspaceTool.collect_line_and_header_issues(ext_repo, [], 350, 120, 300, 250, 60, 45)[2] == [] and AuditWorkspaceTool.collect_targeted_line_and_header_issues(ext_repo, [good_arch], _DEFAULT_FRACTAL_CEILINGS)[1] == []
        bad_arch = ext_repo / "docs/architecture/bad_arch.md"
        bad_arch.write_text("# docs/architecture/wrong.md\nBad header.\n", encoding="utf-8")
        assert any("docs/architecture/bad_arch.md" in e for e in AuditWorkspaceTool.collect_line_and_header_issues(ext_repo, [], 350, 120, 300, 250, 60, 45)[2]) and any("docs/architecture/bad_arch.md" in e for e in AuditWorkspaceTool.collect_targeted_line_and_header_issues(ext_repo, [bad_arch], _DEFAULT_FRACTAL_CEILINGS)[1])
        bad_arch.unlink()
        c_demo, m_demo = next(ln for ln in ext_lines if ln.startswith("config/contracts/contract_demo.yaml ")), next(ln for ln in ext_lines if ln.startswith("makefiles/00_helpers.mk "))
        s_demo, u_demo = next(ln for ln in ext_lines if ln.startswith("tools/sample_tool.py ")), next(ln for ln in ext_lines if ln.startswith("core/utils/utils_demo.py "))
        assert "contracts=[" in c_demo and ",+2]" in c_demo and "targets=[" in m_demo and ",+2]" in m_demo and "/200L" in s_demo and "[2/350L | def=0/0]" in u_demo and "exports" not in u_demo

        assert "modules" in EXCLUDED_DIRS and "modules" in HDR_EXCLUDED_DIRS and "modules" in SKIP_DIRS and "modules" in _BASENAME_SKIP_DIRS
        for rel_m, body_m in (("config/settings.py", "# config/settings.py\nCONFIG = {}\n"), ("modules/demo_mod/config/settings.py", "# wrong/header.py\ndef mod_orphan() -> int:\n    return 1\n"), ("modules/demo_mod/bad.yaml", ":::bad:\n  - [\n"), ("tools/modules/ignored_dead.py", "# tools/modules/ignored_dead.py\ndef nested_mod_orphan() -> int:\n    return 1\n")):
            (ext_repo / rel_m).parent.mkdir(parents=True, exist_ok=True); (ext_repo / rel_m).write_text(body_m, encoding="utf-8")
        assert not any("modules/" in p for p in get_physical_files("ssot", root_dir=ext_repo)) and "modules/" not in sync_repo_tree(ext_repo).read_text(encoding="utf-8")
        sync_all_headers(root_dir=ext_repo)
        assert (ext_repo / "modules/demo_mod/config/settings.py").read_text(encoding="utf-8").startswith("# wrong/header.py\n")
        assert not any("modules/" in r[1] for r in WorkspaceScannerMixin.scan_workspace_metrics(ext_repo, _DEFAULT_FRACTAL_CEILINGS, _DEFAULT_FRACTAL_CEILINGS, include_all=True))
        assert WorkspaceScannerMixin.scan_workspace_metrics(ext_repo, _DEFAULT_FRACTAL_CEILINGS, _DEFAULT_FRACTAL_CEILINGS, files_filter=["modules/demo_mod/config/settings.py"]) == []
        assert AuditWorkspaceTool(root_dir=ext_repo).execute(files_filter=["modules/demo_mod/bad.yaml"]) == 0
        assert AuditWorkspaceTool.collect_line_and_header_issues(ext_repo, [ext_repo / "modules/demo_mod/config/settings.py"], 350, 120, 300, 250, 60, 45)[2] == []
        assert not any("modules" in x for x in AuditDeadRefsTool(root_dir=ext_repo).execute(scope="py")["dead_py"])
        assert PythonAstImpactMixin.resolve_impact_target(ext_repo, "settings.py", PythonAstImpactMixin.scan_python_ast_index(ext_repo))["canonical"] == "config/settings.py"

        part_repo, mod_repo = ext_root / "part_ini", ext_root / "standalone_mod"
        (part_repo / "config/ini").mkdir(parents=True); (part_repo / "config/ini/global_dags.ini").write_text("; config/ini/global_dags.ini\n[global]\nfractal_max_lines_tools = 180\n", encoding="utf-8")
        part_c = ExportCodebaseTool._resolve_fractal_ceilings(root_dir=part_repo)
        assert part_c["TOOL"] == 180 and part_c["PROD"] == 350 and part_c["YAML_SPEC"] == 45
        sw_tree = ast.parse((repo_root / "tools/mixins/export_codebase/mixin_section_writer.py").read_text(encoding="utf-8"))
        assert not any((isinstance(n, ast.ImportFrom) and n.module == "config.settings") or (isinstance(n, ast.Import) and any(a.name == "config.settings" for a in n.names)) for n in ast.walk(sw_tree))
        (mod_repo / "pkg/mixins").mkdir(parents=True)
        (mod_repo / "pkg/__init__.py").write_text("# pkg/__init__.py\n# [BUILDER-ARCH-01]\n", encoding="utf-8")
        (mod_repo / "pkg/builder.py").write_text("# pkg/builder.py\n# [BUILDER-ARCH-01] [BUILDER-SITE-02] [UTF-8] [ISO-8601]\ndef build_site() -> int:\n    return 1\n", encoding="utf-8")
        (mod_repo / "pkg/mixins/mixin_demo.py").write_text("# pkg/mixins/mixin_demo.py\n# [BUILDER-ARCH-01]\nclass DemoMixin:\n    def run(self) -> int:\n        return 1\n", encoding="utf-8")
        mod_tree_lines = export_codebase(include_all=True, tree_only=True, root_dir=mod_repo).read_text(encoding="utf-8").splitlines()
        init_ln, bldr_ln, mix_ln = next(ln for ln in mod_tree_lines if ln.startswith("pkg/__init__.py ")), next(ln for ln in mod_tree_lines if ln.startswith("pkg/builder.py ")), next(ln for ln in mod_tree_lines if ln.startswith("pkg/mixins/mixin_demo.py "))
        assert "tags=[BUILDER-ARCH-01]" in init_ln and "tags=[BUILDER-ARCH-01;BUILDER-SITE-02]" in bldr_ln and "UTF-8" not in bldr_ln and "ISO-8601" not in bldr_ln and "tags=[" not in mix_ln and "class DemoMixin:" in mix_ln
