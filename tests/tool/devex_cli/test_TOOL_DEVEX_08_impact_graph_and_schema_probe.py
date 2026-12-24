# tests/tool/devex_cli/test_TOOL_DEVEX_08_impact_graph_and_schema_probe.py

import contextlib, io, subprocess, unittest.mock
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
import pytest, yaml

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_dag_routing import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tests.tool.devex_cli.mixin_devex_cli import DevexCliSuiteMixin
from tools.base_tool import BaseCLITool
from tools.impact_graph import ImpactGraphTool
from tools.make_help import MakeHelpTool
from tools.schema_probe import SchemaProbeTool


class TestToolDevex08ImpactGraphAndSchemaProbe(DevexCliSuiteMixin, BaseGeoETLTest):
    """[TOOL-DEVEX-08] Validates ImpactGraphTool (path/symbol/tag, MRO, <=4096 B truncation) & Multi-DAG SchemaProbeTool."""

    def test_TOOL_DEVEX_08_impact_graph_and_schema_probe(self) -> None:
        assert issubclass(ImpactGraphTool, BaseCLITool) and len(ImpactGraphTool.__mro__) >= 4
        assert issubclass(SchemaProbeTool, BaseCLITool)

        repo_root = Path(__file__).resolve().parents[3]
        impact = ImpactGraphTool(root_dir=repo_root)
        n_specs_repo = sum(1 for sf in (repo_root / "docs/ssot/yaml/specs").rglob("*.yaml") if sf.name != "00_document.yaml")
        with unittest.mock.patch.object(impact, "scan_python_ast_index", wraps=impact.scan_python_ast_index) as spy_ast, \
                unittest.mock.patch("tools.impact_graph.yaml.safe_load", wraps=yaml.safe_load) as spy_yaml:
            for bad_t in ("   ", "NonExistentSymbolXYZ999", "TOOL-DEVEX-999", "batch.nonexistent_key_xyz", " , ", "ImpactGraphTool,NonExistentXYZ999"):
                with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\]"):
                    impact.execute(target=bad_t)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\]"):
                impact.execute(target="tools/check_qa.py", max_bytes=128)
            with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\].*Ambiguous.*__init__\.py.*,"):
                impact.execute(target="__init__.py")
            for miss_p in ("tools/nonexistent_probe_xyz.py", "nonexistent_short_xyz.py", "./nonexistent_root_xyz.py"):
                with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-08\]"):
                    impact.execute(target=miss_p)
            buf_file = io.StringIO()
            with contextlib.redirect_stdout(buf_file):
                res_file = impact.execute(target="tools/check_qa.py")
            with contextlib.redirect_stdout(io.StringIO()):
                res_sym = impact.execute(target="InspectCapsuleTool")
                res_mix = impact.execute(target="tools/mixins/impact_graph/mixin_ssot_impact_resolver.py")
                res_tag8 = impact.execute(target="TOOL-DEVEX-08")
                res_tag7 = impact.execute(target="TOOL-DEVEX-07")
                res_tsym = impact.execute(target="TestToolDevex08ImpactGraphAndSchemaProbe")
                res_base = impact.execute(target="BaseCLITool")
                res_ta = impact.execute(target="TOOL-AUDIT-00")
                res_tag46 = impact.execute(target="[GLOBAL-ARC-46]", max_bytes=512)
                res_ini = impact.execute(target="batch.max_timeout_sec")
                res_ini_sql = impact.execute(target="backprop_tt_edges_res12.max_edge_tt_sec")
                res_ini_dot = impact.execute(target="dags.iso.prefix")
                res_multi = impact.execute(target="ImpactGraphTool,AuditDeadRefsTool")
                res_m512 = impact.execute(target="ImpactGraphTool,AuditDeadRefsTool", max_bytes=512)
                res_mk = impact.execute(target="makefiles/00_helpers.mk")
                res_mkt = impact.execute(target="audit-dead-refs")
                res_c, res_y = impact.execute(target="BUSINESS_SQL_DOC_FILENAME"), impact.execute(target="REG_EXP_03.yaml")
                res_bm, res_bmk = impact.execute(target="mixin_datarade_business_sql.py"), impact.execute(target="00_helpers.mk")
        assert spy_ast.call_count == 1 and spy_yaml.call_count == n_specs_repo
        out_file = buf_file.getvalue()
        for hdr in ("[TARGET]", "[PYTHON CALLERS & MIXINS]", "[SQL & CONFIG/CONTRACTS]", "[SSOT SPECS & PIPELINE]", "[TESTS & CHECK-FAST CMD]"):
            assert hdr in out_file
        assert res_file["target"]["kind"] == "path" and "make check-fast k=" in res_file["check_fast_cmd"]
        assert res_file["bytes"] <= 4096 and len(res_file["report"].encode("utf-8")) <= 4096
        assert "makefiles/00_helpers.mk" in res_file["sql_config"]["makefiles"]
        assert res_file["tests"][0] == "tests/tool/devex_cli/test_TOOL_DEVEX_01_check_qa.py" and "TOOL_DEVEX_01_check_qa" in res_file["check_fast_cmd"]
        assert "GLOBAL_ARC_27" not in res_file["check_fast_cmd"] or res_file["check_fast_cmd"].index("TOOL_DEVEX_01_check_qa") < res_file["check_fast_cmd"].index("GLOBAL_ARC_27")
        assert res_file["def_linenos"]["tools/check_qa.py"]["CheckQaTool"] >= 1 and res_file["def_linenos"]["tools/check_qa.py"]["QA_STAMP_REL_PATH"] >= 1 and "defs: CheckQaTool:" in res_file["report"]
        assert res_sym["target"]["kind"] == "symbol" and "tools/inspect_capsule.py" in res_sym["target"]["files"]
        assert "tools/schema_probe.py" in res_sym["python"]["importers"] and any("test_TOOL_DEVEX_06_capsule_forensics_and_sql_probe.py" in t for t in res_sym["tests"])
        assert res_sym["def_linenos"]["tools/inspect_capsule.py"]["InspectCapsuleTool"] >= 1
        assert "def: InspectCapsuleTool -> tools/inspect_capsule.py:" in res_sym["report"] and res_sym["bytes"] <= 4096
        assert res_mix["tests"][0] == "tests/tool/devex_cli/test_TOOL_DEVEX_08_impact_graph_and_schema_probe.py"
        assert "TOOL_DEVEX_08_impact_graph_and_schema_probe" in res_mix["check_fast_cmd"] and res_mix["bytes"] <= 4096

        assert res_tag8["target"]["kind"] == "tag" and res_tag8["bytes"] <= 4096 and res_tag8["truncated"] is False
        assert any("TOOL_DEVEX_08.yaml" in s for s in res_tag8["ssot"]["specs"]) and any("test_TOOL_DEVEX_08_impact_graph_and_schema_probe.py" in t for t in res_tag8["tests"])
        assert all("AuditFractalTool" not in h and "LiveStatusTool" not in h and not h.startswith("Test") for h in res_tag8["python"]["hierarchy"])
        assert "tools/audit_fractal.py" not in res_tag8["python"]["importers"] and any("ImpactGraphTool(" in h for h in res_tag8["python"]["hierarchy"])
        assert res_tag7["target"]["kind"] == "tag" and res_tag7["bytes"] <= 4096
        assert all(not h.startswith("Test") for h in res_tag7["python"]["hierarchy"]) and any("LiveStatusTool(" in h for h in res_tag7["python"]["hierarchy"])
        assert any("test_TOOL_DEVEX_07_" in t for t in res_tag7["tests"])
        assert res_tsym["target"]["kind"] == "symbol" and any(h.startswith("TestToolDevex08ImpactGraphAndSchemaProbe(") for h in res_tsym["python"]["hierarchy"])
        assert any("AuditFractalTool(" in h for h in res_base["python"]["hierarchy"])
        assert res_ta["bytes"] <= 4096 and "spec: TOOL-AUDIT-00" in res_ta["report"] and "test_TOOL_AUDIT_00_dual_file_vertical_ascii.py" in res_ta["report"]
        assert res_tag46["target"]["kind"] == "tag" and len(res_tag46["report"].encode("utf-8")) <= 512 and res_tag46["truncated"] is True and "truncated)" in res_tag46["report"]

        assert res_ini["target"]["kind"] == "ini_key" and res_ini["bytes"] <= 4096
        assert "config/ini/global_dags.ini" in res_ini["target"]["files"] and "config/ini/global_dags.ini" in res_ini["sql_config"]["ini"]
        assert res_ini["def_linenos"]["config/ini/global_dags.ini"]["batch.max_timeout_sec"] >= 1
        assert "def: batch.max_timeout_sec -> config/ini/global_dags.ini:" in res_ini["report"]
        assert "tools/metrics_forecast.py" in res_ini["python"]["callers"] and "tools/mixins/metrics_forecast/mixin_metrics_plotter.py" in res_ini["python"]["callers"]
        assert any("test_TOOL_DEVEX_09_metrics_summary_and_forecast.py" in t for t in res_ini["tests"])
        assert "docs/ssot/yaml/pipeline/pre_flight.yaml" in res_ini["ssot"]["pipelines"]
        assert res_ini_sql["target"]["kind"] == "ini_key" and res_ini_sql["bytes"] <= 4096
        assert any("02_backprop_res12_edges.sql" in s for s in res_ini_sql["sql_config"]["sql"])
        assert res_ini_dot["target"]["kind"] == "ini_key" and "config/ini/global_dags.ini" in res_ini_dot["target"]["files"] and res_ini_dot["bytes"] <= 4096

        assert res_multi["target"]["kind"] == "multi" and len(res_multi["targets"]) == 2
        assert res_multi["def_linenos"]["tools/impact_graph.py"]["ImpactGraphTool"] >= 1 and res_multi["def_linenos"]["tools/audit_dead_refs.py"]["AuditDeadRefsTool"] >= 1
        assert res_multi["bytes"] <= 4096 and any("test_TOOL_DEVEX_08_" in t for t in res_multi["tests"]) and any("test_TOOL_DEVEX_11_" in t for t in res_multi["tests"])
        assert res_m512["bytes"] <= 512 and res_m512["truncated"] is True and "truncated)" in res_m512["report"]
        assert res_mk["target"]["kind"] == "path" and res_mk["bytes"] <= 4096 and "impact" in res_mk["def_linenos"]["makefiles/00_helpers.mk"] and "audit-dead-refs" in res_mk["def_linenos"]["makefiles/00_helpers.mk"]
        assert "tools/impact_graph.py" in res_mk["python"]["callers"] and "tools/make_help.py" in res_mk["python"]["callers"] and "Makefile" in res_mk["sql_config"]["makefiles"]
        assert res_mkt["target"]["kind"] == "makefile_target" and res_mkt["bytes"] <= 4096 and "def: audit-dead-refs -> makefiles/00_helpers.mk:" in res_mkt["report"]
        assert "tools/audit_dead_refs.py" in res_mkt["python"]["callers"] and any("TOOL_DEVEX_11.yaml" in s for s in res_mkt["ssot"]["specs"]) and "Makefile" in res_mkt["sql_config"]["makefiles"]
        bsql_p = "core/mixins/exp_assemble_portal_kits_and_map/mixin_datarade_business_sql.py"
        assert res_c["target"]["kind"] == "symbol" and bsql_p in res_c["target"]["files"] and res_c["def_linenos"][bsql_p]["BUSINESS_SQL_DOC_FILENAME"] >= 1 and f"def: BUSINESS_SQL_DOC_FILENAME -> {bsql_p}:" in res_c["report"] and res_c["python"]["importers"] and res_c["python"]["callers"] and res_c["bytes"] <= 4096
        assert res_y["target"]["kind"] == "path" and res_y["target"]["canonical"] == "docs/ssot/yaml/specs/reg/REG_EXP_03.yaml" and any("test_REG_EXP_03_datarade_business_sql.py" in t for t in res_y["tests"]) and res_y["bytes"] <= 4096
        assert res_bm["target"]["kind"] == "path" and res_bm["target"]["canonical"] == bsql_p and {"DataradeBusinessSqlMixin", "BUSINESS_SQL_DOC_FILENAME"} <= set(res_bm["def_linenos"][bsql_p]) and res_bmk["target"]["canonical"] == "makefiles/00_helpers.mk" and "impact" in res_bmk["def_linenos"]["makefiles/00_helpers.mk"]
        c_root = self.tmp_path / "const_repo"
        (c_root / "tools").mkdir(parents=True, exist_ok=True); (c_root / "docs/ssot/yaml/specs").mkdir(parents=True, exist_ok=True)
        (c_root / "tools/mod.py").write_text("ALPHA_CONST, BETA_CONST = 1, 2\nGAMMA_CONST: int = 3\n", encoding="utf-8")
        (c_root / "tools/use_attr.py").write_text("from tools import mod\nX = mod.ALPHA_CONST\ndef f():\n    GAMMA_CONST = 9\n", encoding="utf-8")
        (c_root / "tools/use_name.py").write_text("from tools.mod import GAMMA_CONST\nY = GAMMA_CONST\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            ra, rg = (c_imp := ImpactGraphTool(root_dir=c_root)).execute(target="ALPHA_CONST"), c_imp.execute(target="GAMMA_CONST")
            (c_root / "tools/use_new.py").write_text("from tools.mod import ALPHA_CONST\nZ = ALPHA_CONST\n", encoding="utf-8")
            ra_ref = c_imp.execute(target="ALPHA_CONST", refresh_index=True)
        assert ra["def_linenos"]["tools/mod.py"]["ALPHA_CONST"] == 1 and ra["python"]["callers"] == ["tools/use_attr.py"] and rg["def_linenos"]["tools/mod.py"]["GAMMA_CONST"] == 2 and rg["python"]["callers"] == ["tools/use_name.py"]
        assert "tools/use_new.py" in ra_ref["python"]["callers"]

        runs_root = self.tmp_path / "runs"
        iso_run = runs_root / "ISO_20261123T120000_2026-10-21.0_uccle_churchill_uccle_churchill"
        infra_run = runs_root / "INFRA_20261123T115000_2026-09-09_20261002_uccle_churchill"

        iso_stg_dir = iso_run / get_stage_dir_name(self.config, "prep_targets_0d_point", dag_name="iso")
        iso_rep_dir = iso_stg_dir / "reports"
        iso_rep_dir.mkdir(parents=True, exist_ok=True)
        orig_rows = [{"entity_id": f"'p_{i}'", "target_res11": 626625352842559487 + i, "target_res9": 617618153587777535, "target_res8": 613114553960407039} for i in range(3)]
        pq_orig = self.given_parquet("tbl_probe_t0d", ParquetContractValidator.get_targets_0d_point_res11_contract(), orig_rows, filename="t0d_probe.parquet")
        (iso_stg_dir / "targets_0d_point_res11.parquet").write_bytes(pq_orig.read_bytes())
        pq.write_table(pa.table({"metric": [f"m_{i}" for i in range(7)], "val": list(range(7))}), iso_rep_dir / "audit_demo.parquet", compression="zstd")
        (iso_rep_dir / "01_report_targets_0d_point.txt").write_text(f"=== REPORT ===\n| [WARN] synthetic probe warning{' ' * 260}| WARN   |\n", encoding="utf-8")
        (iso_stg_dir / "audit_samples_prep_targets_0d_point.txt").write_text("[ERROR] FAKE_SAMPLE root level must be ignored\n", encoding="utf-8")
        (iso_rep_dir / "audit_samples_nested.txt").write_text("[ERROR] FAKE_SAMPLE nested must be ignored\n", encoding="utf-8")

        infra_stg_dir = infra_run / get_stage_dir_name(self.config, "infra_build_isochrones_res9", dag_name="infra")
        infra_stg_dir.mkdir(parents=True, exist_ok=True)
        iso_r9_rows = [{"origin_h3": 617618153587777535, "origin_res": 9, "target_res9": 617618153587777535, "mode": "'walk'", "min_contour_min": 10}]
        pq_iso = self.given_parquet("tbl_probe_iso9", ParquetContractValidator.get_valhalla_isochrones_res9_contract(), iso_r9_rows, filename="iso9_probe.parquet")
        (infra_stg_dir / "valhalla_isochrones_res9.parquet").write_bytes(pq_iso.read_bytes())

        probe = SchemaProbeTool(root_dir=self.tmp_path, config=self.config)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\]"):
            probe.execute(stage_id="   ", runs_base_dir=runs_root)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\]"):
            probe.execute(stage_id="prep_targets_0d_point", runs_base_dir=runs_root, max_bytes=128)
        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-52\]"):
            probe.execute(stage_id="prep_targets_0d_point", dag_name="invalid_dag", runs_base_dir=runs_root)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\]"):
            probe.execute(stage_id="unknown_stage_xyz", runs_base_dir=runs_root)
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-08\]"):
            probe.execute(stage_id="build_daas_index_res12", run_override=iso_run.name, runs_base_dir=runs_root)

        buf_iso = io.StringIO()
        with contextlib.redirect_stdout(buf_iso):
            res_iso = probe.execute(stage_id="prep_targets_0d_point", runs_base_dir=runs_root)
        out_iso = buf_iso.getvalue()
        for hdr in ("[PROBE TARGET]", "[DATA PARQUETS]", "[AUDIT PARQUETS]", "[REPORT TXT ALERTS]"):
            assert hdr in out_iso
        assert res_iso["dag"] == "iso" and len(res_iso["data_parquets"]) == 1
        assert res_iso["data_parquets"][0]["rows"] == 3 and res_iso["data_parquets"][0]["row_groups"] >= 1
        assert any(c[0] == "target_res11" for c in res_iso["data_parquets"][0]["columns"])
        assert len(res_iso["audit_parquets"]) == 1 and res_iso["audit_parquets"][0]["rows"] == 7 and len(res_iso["audit_parquets"][0]["sample_rows"]) == 5
        assert len(res_iso["alerts"]) == 1 and "[WARN] synthetic probe warning | WARN |" in res_iso["alerts"][0]
        assert "  " not in res_iso["alerts"][0] and all(len(ln) < 260 for ln in out_iso.splitlines() if "alert:" in ln)
        assert "FAKE_SAMPLE" not in out_iso and res_iso["bytes"] <= 4096

        with contextlib.redirect_stdout(io.StringIO()):
            res_trunc = probe.execute(stage_id="prep_targets_0d_point", runs_base_dir=runs_root, max_bytes=512)
            res_inf = probe.execute(stage_id="infra_build_isochrones_res9", dag_name="infra", runs_base_dir=runs_root)
        assert len(res_trunc["report"].encode("utf-8")) <= 512 and res_trunc["truncated"] is True and "truncated)" in res_trunc["report"]
        assert res_inf["dag"] == "infra" and len(res_inf["data_parquets"]) == 1 and res_inf["data_parquets"][0]["rows"] == 1 and res_inf["bytes"] <= 4096

        wide_stg_dir = iso_run / get_stage_dir_name(self.config, "build_wide_feature_table_res12", dag_name="iso")
        wide_stg_dir.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({f"col_feature_{i:03d}_very_long_name_for_wide_table": [i] for i in range(32)}), wide_stg_dir / "wide_feature_bool_res12.parquet", compression="zstd")
        buf_wide = io.StringIO()
        with contextlib.redirect_stdout(buf_wide):
            res_wide = probe.execute(stage_id="build_wide_feature_table_res12", run_override=iso_run.name, runs_base_dir=runs_root)
        out_wide = buf_wide.getvalue()
        assert res_wide["bytes"] <= 4096 and len(res_wide["data_parquets"][0]["columns"]) == 32
        assert "[PROBE TARGET]\n  - run=" in out_wide and "[DATA PARQUETS]\n  - wide_feature_bool_res12.parquet" in out_wide and "more cols)" in out_wide

        with contextlib.redirect_stdout(io.StringIO()):
            res_num31 = probe.execute(stage_id="31", runs_base_dir=runs_root)
            res_num52 = probe.execute(stage_id="52", run_override=iso_run.name, runs_base_dir=runs_root)
            res_num40 = probe.execute(stage_id="40", dag_name="infra", runs_base_dir=runs_root)
            res_num040 = probe.execute(stage_id="040", dag_name="infra", runs_base_dir=runs_root)
        assert res_num31["stage_id"] == "prep_targets_0d_point" and res_num31["dag"] == "iso" and res_num31["data_parquets"] == res_iso["data_parquets"]
        assert res_num52["stage_id"] == "build_wide_feature_table_res12" and res_num52["dag"] == "iso" and res_num52["data_parquets"] == res_wide["data_parquets"]
        assert res_num40["stage_id"] == res_num040["stage_id"] == "infra_build_isochrones_res9" and res_num40["dag"] == res_num040["dag"] == "infra"
        assert res_num40["data_parquets"] == res_num040["data_parquets"] == res_inf["data_parquets"]
        assert probe._resolve_stage_id_and_dag("05", None) == ("infra_prep_gtfs", "infra")
        with pytest.raises(FileNotFoundError, match=r"\[TOOL-DEVEX-08\].*infra_prep_gtfs"):
            probe.execute(stage_id="05", runs_base_dir=runs_root)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\].*Ambiguous numeric stage '40'") as exc_amb:
            probe.execute(stage_id="40", runs_base_dir=runs_root)
        assert all(tok in str(exc_amb.value) for tok in ("infra:infra_build_isochrones_res9", "overture:overture_profile_territory_rules", "exports:exp_validate_sandbox_and_publish"))
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\]"):
            probe.execute(stage_id="999", runs_base_dir=runs_root)
        with pytest.raises(ValueError, match=r"\[TOOL-DEVEX-08\]"):
            probe.execute(stage_id="999", dag_name="iso", runs_base_dir=runs_root)

        dry_imp = subprocess.run(["make", "-n", "impact", "target=tools/check_qa.py"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "tools/impact_graph.py" in dry_imp.stdout and "--target" in dry_imp.stdout
        dry_prb = subprocess.run(["make", "-n", "schema-probe", "dag=infra", "stage=infra_build_isochrones_res9"], cwd=str(repo_root), capture_output=True, text=True, check=True)
        assert "tools/schema_probe.py" in dry_prb.stdout and "--dag" in dry_prb.stdout
        help_txt = MakeHelpTool(root_dir=repo_root).render_help()
        assert "make impact" in help_txt and "make schema-probe" in help_txt

        ssot_root = self.tmp_path / "ssot_impact_sim"
        (ssot_root / "docs/ssot/yaml/specs/tool").mkdir(parents=True, exist_ok=True)
        (ssot_root / "docs/ssot/yaml/pipeline").mkdir(parents=True, exist_ok=True)
        (ssot_root / "docs/ssot/yaml/specs/tool/TOOL_MOCK.yaml").write_text("# docs/ssot/yaml/specs/tool/TOOL_MOCK.yaml\nspecifications:\n  - id: \"TOOL-MOCK-01\"\n    perimeters: [\"mock_stage\"]\n    implementation: \"tools/mock.py\"\n    test_binding: \"test_mock.py\"\n", encoding="utf-8")
        (ssot_root / "docs/ssot/yaml/pipeline/mock_stage.yaml").write_text("# docs/ssot/yaml/pipeline/mock_stage.yaml\nsteps:\n  - id: \"mock_stage\"\n", encoding="utf-8")
        tok = {"all_files": ["tools/mock.py"], "stage_ids": ["mock_stage"], "tags": ["TOOL-MOCK-01"], "kind": "tag", "canonical": "TOOL-MOCK-01"}
        for ver_arg in ("ssot", "b212-lot144.2"):
            res_s = ImpactGraphTool.resolve_ssot_specs_and_pipeline(ssot_root, ver_arg, tok)
            assert any("docs/ssot/yaml/specs/tool/TOOL_MOCK.yaml" in s for s in res_s["specs"]) and "docs/ssot/yaml/pipeline/mock_stage.yaml" in res_s["pipelines"]
