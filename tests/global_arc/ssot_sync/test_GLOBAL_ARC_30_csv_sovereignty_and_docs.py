# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_csv_sovereignty_and_docs.py

from pathlib import Path

from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin
from tools.mixins.audit_workspace.mixin_csv_sovereignty_auditor import CsvSovereigntyAuditorMixin


class TestGlobalArc30CsvSovereigntyAndDocs(SsotSyncSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-30] Verifies scoped CSV column coverage, 16-CSV FK graph, AST/SQL silent-fallback bans & doc coherence."""

    def test_GLOBAL_ARC_30_csv_sovereignty_and_doc_coherence(self) -> None:
        root = Path(".")
        assert len(list((root / "config/csv").glob("*.csv"))) == 16
        assert CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(root) == []
        assert CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(root) == []
        assert CsvSovereigntyAuditorMixin.collect_doc_coherence_issues(root) == []

        # 1) Orphan CSV column must be caught even if referenced inside tools/mixins/audit_workspace/
        sim1 = self.tmp_path / "sim_orphan"
        (sim1 / "config/csv").mkdir(parents=True)
        (sim1 / "config/ini").mkdir(parents=True)
        (sim1 / "core").mkdir(parents=True)
        (sim1 / "tools/mixins/audit_workspace").mkdir(parents=True)
        (sim1 / "config/ini/stage_x.ini").write_text("[stage_x]\ncfg_csv = config/csv/demo_cfg.csv\n", encoding="utf-8")
        (sim1 / "config/csv/demo_cfg.csv").write_text(
            "pk_col,used_col,orphan_col,contract_ref,code_entrypoint\n"
            "a,1,99,NONE,core/logic_stage_x.py\n",
            encoding="utf-8",
        )
        (sim1 / "core/logic_stage_x.py").write_text(
            '"""Docstring mentioning orphan_col."""\n'
            'title = "REPORT — orphan_col summary"\n'
            "x = row_cfg['pk_col'] + row_cfg['used_col']\n",
            encoding="utf-8",
        )
        (sim1 / "tools/mixins/audit_workspace/dummy.py").write_text("ref = 'orphan_col'\n", encoding="utf-8")
        orphan_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim1)
        assert any("orphan_col" in e for e in orphan_errs), f"Expected orphan_col violation, got {orphan_errs}"

        # 2) Python AST silent fallbacks (.get(), row_cfg[...] or any_expr, row_cfg[...].strip() or any_expr)
        sim2 = self.tmp_path / "sim_py_fb"
        (sim2 / "core").mkdir(parents=True)
        (sim2 / "core/bad_csv.py").write_text(
            "def f(self, other_var):\n"
            "    cfg = self.load_cfg_csv_to_temp_table('k', 't')\n"
            "    for k, row_cfg in cfg.items():\n"
            "        a = row_cfg.get('x', 'def')\n"
            "        b = float(row_cfg['y'] or other_var)\n"
            "        c = _STRATUM_TO_LEVEL_ID.get('s', 'L0')\n"
            "        d = int(row_cfg['z'].strip() or '0')\n",
            encoding="utf-8",
        )
        py_fb_errs = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim2)
        assert len(py_fb_errs) == 4, f"Expected 4 AST fallback violations, got {py_fb_errs}"

        # 3) SQL TRY_CAST / COALESCE(NULLIF(TRIM(...))) on non-'cfg' tmp_cfg_* alias
        sim3 = self.tmp_path / "sim_sql_fb"
        (sim3 / "core/sql/demo").mkdir(parents=True)
        (sim3 / "core/sql/demo/01_bad.sql").write_text(
            "SELECT TRY_CAST(TRIM(ps.h3_res) AS SMALLINT), COALESCE(NULLIF(TRIM(ps.ring_k), ''), '3') FROM tmp_cfg_pyramid_strata_25 ps;\n",
            encoding="utf-8",
        )
        sql_fb_errs = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim3)
        assert len(sql_fb_errs) == 2 and all("ps" in e for e in sql_fb_errs), f"Got {sql_fb_errs}"

        # 4) Broken inter-CSV FK graph (ingest/build, pyramid -> routing_tuples, brands -> filter_entity_store)
        sim4 = self.tmp_path / "sim_fk"
        (sim4 / "config/csv").mkdir(parents=True)
        (sim4 / "config/csv/ingest_overture_transit_cfg.csv").write_text(
            "schema_key,contract_ref,code_entrypoint\nplaces_place,NONE,NONE\n", encoding="utf-8"
        )
        (sim4 / "config/csv/build_entity_store_cfg.csv").write_text(
            "schema_key,contract_ref,code_entrypoint\nghost_schema,NONE,NONE\n", encoding="utf-8"
        )
        (sim4 / "config/csv/filter_entity_store_cfg.csv").write_text(
            "schema_key,allowed_dim1_pipe,contract_ref,code_entrypoint\nplaces_place,grocery_store|cafe,NONE,NONE\n", encoding="utf-8"
        )
        (sim4 / "config/csv/brands_affluence_cfg.csv").write_text(
            "brand_pattern,fallback_basic_category,contract_ref,code_entrypoint\nfoo,ghost_cat,NONE,NONE\n", encoding="utf-8"
        )
        (sim4 / "config/csv/routing_tuples_cfg.csv").write_text(
            "tuple_slug,routing_stratum,quota_group_slug,walk_s_m,bike_s_m,tc_s_m,auto_s_m,knn_quota,knn_safety_margin,enabled,contract_ref,code_entrypoint\n"
            "nms_x,STRATUM_1_PROXIMITY_R11,nms_x,900:1200,600:2500,0:0,0:0,1,1,true,NONE,NONE\n", encoding="utf-8"
        )
        (sim4 / "config/csv/pyramid_strata_nms_cfg.csv").write_text(
            "pole_stratum_slug,routing_stratum,input_quota_groups_pipe,walk_s_m,bike_s_m,tc_s_m,auto_s_m,knn_quota,knn_safety_margin,enabled,contract_ref,code_entrypoint\n"
            "nms_x,STRATUM_1_PROXIMITY_R11,nms_x,900:1200,600:2500,0:0,0:0,9,1,true,NONE,NONE\n", encoding="utf-8"
        )
        fk_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim4)
        assert any("FK violation build_entity_store_cfg.schema_key" in e for e in fk_errs), f"Got {fk_errs}"
        assert any("FK violation brands_affluence_cfg.fallback_basic_category" in e for e in fk_errs), f"Got {fk_errs}"
        assert any("FK violation pyramid_strata_nms_cfg 'nms_x'" in e for e in fk_errs), f"Got {fk_errs}"

        # 5) Obsolete version path, removed tools, and stale README.md ([cite: 1], 17-Stage)
        sim5 = self.tmp_path / "sim_doc"
        (sim5 / "docs/v1.60/yaml/specs").mkdir(parents=True)
        (sim5 / "docs/guides").mkdir(parents=True)
        (sim5 / "docs/prompts").mkdir(parents=True)
        (sim5 / "README.md").write_text("# 17-Stage DAG[cite: 1]\n", encoding="utf-8")
        (sim5 / "docs/guides/01_test.md").write_text(
            "See docs/v1.57/yaml/specs/ and run tools/run_patches.py, make night-audit, make agy-run, tmp/agy_logs/ or tmp/audit_report_x.md.\n",
            encoding="utf-8",
        )
        doc_errs = CsvSovereigntyAuditorMixin.collect_doc_coherence_issues(sim5)
        for exp_ref in ("docs/v1.57/", "tools/run_patches.py", "make night-audit", "make agy-run", "tmp/agy_logs/", "tmp/audit_report_", "[cite:", "17-Stage"):
            assert any(exp_ref in e for e in doc_errs), f"Expected '{exp_ref}' in {doc_errs}"

        # 6) GTFS/Valhalla CSV FK & tools/ silent fallback detection
        sim6 = self.tmp_path / "sim_gtfs_val"
        (sim6 / "config/csv").mkdir(parents=True)
        (sim6 / "tools/demo").mkdir(parents=True)
        (sim6 / "config/csv/gtfs_sources_cfg.csv").write_text(
            "operator_name,default_stop_label,default_route_label,contract_ref,code_entrypoint\n"
            "X,bad_stop,bad_route,NONE,NONE\n", encoding="utf-8",
        )
        (sim6 / "config/csv/gtfs_route_types_cfg.csv").write_text(
            "gtfs_route_type_code,stop_label,route_label,contract_ref,code_entrypoint\n"
            "3,stop_bus,route_bus,NONE,NONE\n", encoding="utf-8",
        )
        (sim6 / "config/csv/valhalla_routing_profiles_cfg.csv").write_text(
            "mode,valhalla_costing,is_matrix_routable,contract_ref,code_entrypoint\n"
            "transit,multimodal,true,NONE,NONE\n", encoding="utf-8",
        )
        (sim6 / "tools/demo/bad_tool.py").write_text("def g(raw_row):\n    return raw_row.get('mode', 'auto')\n", encoding="utf-8")
        gv_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim6)
        assert any("gtfs_sources_cfg" in e for e in gv_errs)
        assert any("valhalla_routing_profiles_cfg.csv" in e for e in gv_errs)
        tool_fb_errs = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim6)
        assert any("bad_tool.py" in e for e in tool_fb_errs)
