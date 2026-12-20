# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_csv_sovereignty_and_docs.py

from pathlib import Path
import tempfile
import pytest

from core.base_processor import BaseProcessor
from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin
from tools.mixins.audit_workspace.mixin_csv_sovereignty_auditor import CsvSovereigntyAuditorMixin
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin


class TestGlobalArc30CsvSovereigntyAndDocs(SsotSyncSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-30] Verifies scoped CSV column coverage, 28-CSV FK graph, AST/SQL silent-fallback bans & doc coherence."""

    def test_GLOBAL_ARC_30_csv_sovereignty_and_doc_coherence(self) -> None:
        root = Path(".")
        _, csv_extra_files, _, _, _, fk_traceability_cols = CsvSovereigntyAuditorMixin._load_csv_sovereignty_rules(root_dir=root)
        assert len(list((root / "config/csv").glob("*.csv"))) == 28 and "brands_affluence_cfg.csv" not in csv_extra_files and fk_traceability_cols == {"brands_affluence_cfg.csv": {"fallback_category"}}
        assert CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(root) == []
        assert CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(root) == []
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(root) == []
        readme_txt = (root / "README.md").read_text(encoding="utf-8")
        for tok in ("`25` Stages: `7` `iso` + `9` `infra` + `9` `overture`", "enrich_gtfs_layer_res12", "infra_audit_drop", "infra_build_transit_isochrones", "infra_build_routing_pillars", "infra_build_transit_probes", "overture_build_division_store", "overture_profile_territory_rules", "overture_build_road_network", "overture_build_morphology_store", "overture_build_habitable_origins", "overture_build_routing_targets", "overture_v3", "25-CSV SSOT", "25 CSV", "make sources-fetch", "git_forensics_routing", 'make batch-plan ids="003"', "docs/ssot/", "b<RANK>-lot<N>.<M>"):
            assert tok in readme_txt, f"Missing expected README.md token: {tok}"
        assert all(tok not in readme_txt for tok in ("| `00` | `ingest_overture_transit`", "| `10` | `build_entity_store`", "| `11` | `build_entity_clipped_store`", "| `12` | `filter_entity_store`", "| `18` | `build_road_magnets_res12`", "| `19` | `snap_facade_entities_res12`", "| `20` | `compute_local_nuisances_res12`", "| `30` | `prep_origins_res11`", "| `35` | `route_valhalla_sparse_res11`"))
        guide_files = sorted((root / "docs/guides").rglob("*.md"))
        assert len(guide_files) == 28 and all(f"docs/guides/{g.relative_to(root / 'docs/guides').as_posix()}" in readme_txt for g in guide_files)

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

        # 2) Python AST silent fallbacks & throwaway '_ = (row_cfg[...])' guard
        sim2 = self.tmp_path / "sim_py_fb"
        (sim2 / "core").mkdir(parents=True)
        (sim2 / "core/bad_csv.py").write_text(
            "def f(self, other_var):\n    cfg = self.load_cfg_csv_to_temp_table('k', 't')\n    for k, row_cfg in cfg.items():\n"
            "        a, b = row_cfg.get('x', 'def'), float(row_cfg['y'] or other_var)\n"
            "        c, d = _STRATUM_TO_LEVEL_ID.get('s', 'L0'), int(row_cfg['z'].strip() or '0')\n        _ = (row_cfg['z'],)\n"
            "        e = row_cfg['x'] if 'x' in row_cfg else ''\n        f_v = cfg[k].get('w', '0')\n        g_v = row_cfg.setdefault('u', '1')\n"
            "    h_v = [r.get('x') for r in cfg.values()]\n",
            encoding="utf-8",
        )
        py_fb_errs = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim2)
        assert len(py_fb_errs) == 9 and any("throwaway" in e for e in py_fb_errs) and any("IfExp" in e for e in py_fb_errs) and any("setdefault" in e for e in py_fb_errs), f"Got {py_fb_errs}"

        # 3) SQL TRY_CAST / COALESCE(NULLIF(TRIM(...))) / CASE WHEN on aliased & unaliased tmp_cfg_*
        sim3 = self.tmp_path / "sim_sql_fb"
        (sim3 / "core/sql/demo").mkdir(parents=True)
        (sim3 / "core/sql/demo/01_bad.sql").write_text(
            "SELECT TRY_CAST(TRIM(ps.h3_res) AS SMALLINT), COALESCE(NULLIF(TRIM(ps.ring_k), ''), '3'), CASE WHEN NULLIF(TRIM(ps.nms_k), '') IS NULL THEN '3' ELSE ps.nms_k END FROM tmp_cfg_pyramid_strata_25 ps;\n"
            "SELECT TRY_CAST(h3_res AS INT), COALESCE(NULLIF(TRIM(ring_k), ''), '3') FROM tmp_cfg_pyramid_strata_25 WHERE enabled = 'true';\n",
            encoding="utf-8",
        )
        sql_fb_errs = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim3)
        assert len(sql_fb_errs) == 5 and any("unaliased" in e for e in sql_fb_errs) and any("CASE WHEN" in e for e in sql_fb_errs), f"Got {sql_fb_errs}"

        # 4) Broken inter-CSV FK graph (ingest/build, pyramid -> routing_tuples, brands -> filter_entity_store & routing_tuples)
        sim4 = self.tmp_path / "sim_fk"
        (sim4 / "config/csv").mkdir(parents=True)
        (sim4 / "config/csv/ingest_overture_transit_cfg.csv").write_text("schema_key,contract_ref,code_entrypoint\nplaces_place,NONE,NONE\nbuildings_building,NONE,NONE\n", encoding="utf-8")
        (sim4 / "config/csv/filter_entity_store_cfg.csv").write_text("schema_key,allowed_dim1_pipe,contract_ref,code_entrypoint\nplaces_place,grocery_store|cafe|bank_or_credit_union|post_office|non_routed_bc,NONE,NONE\nbuildings_building,residential|commercial,NONE,NONE\nghost_schema,*,NONE,NONE\n", encoding="utf-8")
        (sim4 / "config/csv/poi_to_building_cat_cfg.csv").write_text("rule_id,poi_primary_cat_pattern,match_mode,building_primary_cat,enabled,contract_ref,code_entrypoint\nR1,*,DEFAULT,ghost_bld_cat,true,NONE,NONE\n", encoding="utf-8")
        (sim4 / "config/csv/brands_affluence_cfg.csv").write_text("brand_pattern,fallback_basic_category,fallback_category,contract_ref,code_entrypoint\nbpost,shipping_or_delivery_service,post_office,NONE,NONE\nfoo,ghost_cat,ghost_cat,NONE,NONE\nbnp,bank_or_credit_union,bank_credit_union,NONE,NONE\nnr,non_routed_bc,non_routed_cat,NONE,NONE\nbadnone,NONE,cafe,NONE,NONE\n", encoding="utf-8")
        (sim4 / "config/csv/routing_tuples_cfg.csv").write_text("tuple_slug,entity_role,primary_cat,secondary_cat,routing_stratum,quota_group_slug,walk_s_m,bike_s_m,tc_s_m,auto_s_m,knn_quota,knn_safety_margin,enabled,contract_ref,code_entrypoint\nnms_x,POLE,nms_x,nms_x,STRATUM_1_PROXIMITY_R11,nms_x,900:1200,600:2500,0:0,0:0,1,1,true,NONE,NONE\npoi_shipping_or_delivery_service__post_office,POI,shipping_or_delivery_service,post_office,STRATUM_2_QUARTER_R10,post,900:1200,600:2500,0:0,0:0,1,1,false,NONE,NONE\npoi_non_routed__x,POI,non_routed_bc,non_routed_cat,STRATUM_0_NON_ROUTED,nr,0:0,0:0,0:0,0:0,0,0,false,NONE,NONE\n", encoding="utf-8")
        (sim4 / "config/csv/pyramid_strata_nms_cfg.csv").write_text("pole_stratum_slug,routing_stratum,input_quota_groups_pipe,walk_s_m,bike_s_m,tc_s_m,auto_s_m,knn_quota,knn_safety_margin,enabled,contract_ref,code_entrypoint\nnms_x,STRATUM_1_PROXIMITY_R11,nms_x,900:1200,600:2500,0:0,0:0,9,1,true,NONE,NONE\n", encoding="utf-8")
        fk_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim4)
        assert not any("brands_affluence_cfg.csv: dead CSV columns" in e and "fallback_category" in e for e in fk_errs)
        assert any("FK violation filter_entity_store_cfg.schema_key" in e for e in fk_errs) and any("FK violation brands_affluence_cfg.fallback_basic_category" in e for e in fk_errs)
        assert any("FK violation pyramid_strata_nms_cfg 'nms_x'" in e for e in fk_errs) and any("FK violation poi_to_building_cat_cfg.building_primary_cat" in e for e in fk_errs)
        assert any("FK violation brands_affluence_cfg -> routing_tuples_cfg" in e and "bank_credit_union" in e and "non_routed_cat" in e and "post_office" not in e for e in fk_errs)
        assert not any("FK violation brands_affluence_cfg.fallback_basic_category" in e and "shipping_or_delivery_service" in e for e in fk_errs)
        assert any("asymmetric NONE" in e for e in fk_errs)

        # 5) Obsolete version path, removed tools, banned OFF, stale counts, ghost make target & legacy CLI
        sim5 = self.tmp_path / "sim_doc"
        (sim5 / "docs/ssot/yaml/specs").mkdir(parents=True)
        (sim5 / "docs/guides/infra").mkdir(parents=True)
        (sim5 / "docs/prompts").mkdir(parents=True)
        (sim5 / "Makefile").write_text("check-q:\n\techo ok\niso-activate:\n\techo ok\netl-activate: iso-activate\n", encoding="utf-8")
        (sim5 / "README.md").write_text("# 17-Stage DAG[cite: 1] 23 CSV 25 guides `OFF` (`21` Stages) 21 Stages 21 étapes 26 CSV 26-CSV 26/26 CSV FK 26/26 30 stages Multi-DAG 30 étapes multi-DAG 26 guides\n", encoding="utf-8")
        (sim5 / "docs/ssot/yaml/specs/demo.yaml").write_text("desc: docs/v1.62/yaml/specs/\n", encoding="utf-8")
        (sim5 / "docs/guides/infra/test_guide.md").write_text(
            'See docs/v1.57/yaml/specs/ v1.61 v1.62 and run tools/run_patches.py, make night-audit, make agy-run, make update-paths, update_paths, `make ghost-target`, make etl-activate stages="0-100", tmp/agy_logs/ or tmp/audit_report_x.md.\n',
            encoding="utf-8",
        )
        (sim5 / "docs/guides/infra/alias_ok.md").write_text(
            'Use make iso-activate stages="0-100" (alias silencieux: make etl-activate) with `26/26` and 26/26 NMS matches.\n',
            encoding="utf-8",
        )
        doc_errs = DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim5)
        for exp_ref in ("docs/v1.57/", "docs/v1.62/", "v1.61", "v1.62", "make update-paths", "update_paths", "`OFF`", "23 CSV", "25 guides", "26 CSV", "26-CSV", "26/26 CSV", "FK 26/26", "`21` Stages", "21 Stages", "21 étapes", "30 stages Multi-DAG", "30 étapes multi-DAG", "26 guides", "make ghost-target", "legacy 'make activate'/'make etl-activate'", "tools/run_patches.py", "make night-audit", "make agy-run", "tmp/agy_logs/", "tmp/audit_report_", "[cite:", "17-Stage"):
            assert any(exp_ref in e for e in doc_errs), f"Expected '{exp_ref}' in {doc_errs}"
        assert any("docs/ssot/yaml/specs/demo.yaml" in e for e in doc_errs) and not any("alias_ok.md" in e for e in doc_errs), f"Unexpected doc_errs: {doc_errs}"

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

        # 7) Duplicate PK col 0, invalid country_iso2, active_countries filtering, verbatim regexes & invalid rule_kind
        proc = BaseProcessor(self.db, config=self.config, load_spatial=False)
        dup_csv = self.tmp_path / "dup_pk.csv"
        dup_csv.write_text("rule_id,country_iso2,val\nR1,*,a\nR1,BE,b\n", encoding="utf-8")
        self.config["test.dup_csv"] = dup_csv.as_posix()
        with pytest.raises(ValueError, match="Duplicate primary key"):
            proc.load_cfg_csv_to_temp_table("test.dup_csv", "tmp_test_dup")

        bad_c_csv = self.tmp_path / "bad_country.csv"
        bad_c_csv.write_text("rule_id,country_iso2,val\nR1,bel,a\n", encoding="utf-8")
        self.config["test.bad_c_csv"] = bad_c_csv.as_posix()
        with pytest.raises(ValueError, match="Invalid country_iso2"):
            proc.load_cfg_csv_to_temp_table("test.bad_c_csv", "tmp_test_bad_c")

        lex_rows = proc.load_cfg_csv_to_temp_table(
            "overture_build_morphology_store.street_lexical_rules_cfg_csv", "tmp_test_lex_rules"
        )
        assert "PFX_STAR_RUE" in lex_rows and "SEP_BE_BILINGUAL_SPLIT" in lex_rows
        assert "PFX_FR_IMP" not in lex_rows and "SFX_DE_STRASSE" not in lex_rows
        db_cnt = self.db.execute("SELECT COUNT(*) FROM tmp_test_lex_rules WHERE country_iso2 NOT IN ('*', 'BE')").fetchone()
        assert db_cnt == (0,)
        assert lex_rows["RE_STAR_POSTCODE_CLEAN"]["token_or_regex"] == r"^[A-Za-z\-\s]+"
        assert lex_rows["RE_STAR_HOUSE_NUM_STRIP"]["token_or_regex"] == r"^\s*[0-9]+[A-Za-z]?\s+|\s+[0-9]+[A-Za-z]?\s*$"
        assert lex_rows["RE_STAR_HOUSE_NUM_EXTRACT"]["token_or_regex"] == r"(?:^|\s)([0-9]+[A-Za-z]?)(?:\s|$)"

        sim7 = self.tmp_path / "sim_bad_lex"
        (sim7 / "config/csv").mkdir(parents=True)
        (sim7 / "config/csv/street_lexical_rules_cfg.csv").write_text(
            "rule_id,country_iso2,rule_kind,token_or_regex,priority,enabled,contract_ref,code_entrypoint\n"
            "BAD_1,*,UNKNOWN_KIND,foo,10,true,road_topology_res12,NONE\n",
            encoding="utf-8",
        )
        (sim7 / "config/csv/poi_to_building_cat_cfg.csv").write_text(
            "rule_id,country_iso2,poi_primary_cat_pattern,match_mode,building_primary_cat,priority,enabled,contract_ref,code_entrypoint\n"
            "P1,*,hospital,BAD_MODE,medical,10,true,building_3d_bosa_res12,NONE\n",
            encoding="utf-8",
        )
        (sim7 / "config/csv/building_3d_rules_cfg.csv").write_text(
            "rule_id,country_iso2,rule_family,rule_key,regex_or_cats_pipe,num_val_1,num_val_2,enabled,contract_ref,code_entrypoint\n"
            "B1,*,BAD_FAMILY,k,DEFAULT,1,2,true,building_3d_bosa_res12,NONE\n",
            encoding="utf-8",
        )
        (sim7 / "config/csv/routing_tuples_cfg.csv").write_text(
            "tuple_slug,entity_role,primary_cat,routing_stratum,quota_group_slug,canonical_cat_key,is_2d_terminal_node,contract_ref,code_entrypoint\n"
            "poi_hospital__hospital,POI,hospital,STRATUM_0_DISCRETE_POLE,hospital,hospital,false,NONE,NONE\n",
            encoding="utf-8",
        )
        (sim7 / "config/csv/gtfs_sources_cfg.csv").write_text("operator_name,enabled,contract_ref,code_entrypoint\nGHOST_OP,true,NONE,NONE\nOFF_OP,false,NONE,NONE\n", encoding="utf-8")
        (sim7 / "config/csv/targets_0d_hygiene_cfg.csv").write_text(
            "rule_id,country_iso2,tuple_slug,corrob_roles_pipe,corrob_sec_cats_pipe,exclude_name_regex,include_name_regex,allow_explicit_brand,guard_in_tt_matrix,guard_in_wide_res12,enabled,contract_ref,code_entrypoint\n"
            "H1,*,ghost_slug,NONE,NONE,NONE,foo,maybe,true,true,true,targets_0d_point_res11,NONE\n",
            encoding="utf-8",
        )
        (sim7 / "config/csv/wide_isochrone_tuples_cfg.csv").write_text("tuple_slug,routing_stratum,quota_group_slug,macro_feature_group,contract_ref,code_entrypoint\npoi_hospital__hospital,STRATUM_0_DISCRETE_POLE,hospital,macro_cat_ghost,NONE,NONE\n", encoding="utf-8")
        (sim7 / "config/csv/macro_feature_groups_cfg.csv").write_text("macro_feature_group,country_iso2,walk_contours_min_m,bike_contours_min_m,tc_contours_min_m,auto_contours_min_m,enabled,contract_ref,code_entrypoint\nmacro_cat_park,*,OFF,OFF,OFF,OFF,maybe,NONE,NONE\n", encoding="utf-8")
        (sim7 / "config/csv/division_levels_cfg.csv").write_text("rule_id,country_iso2,region_scope,hierarchy_level,parent_subtypes_pipe,fallback_to_level,is_extra_provincial_fallback,contract_ref,code_entrypoint\nL1,*,ALL,1,ANY,0,maybe,NONE,NONE\n", encoding="utf-8")
        (sim7 / "config/csv/brands_affluence_cfg.csv").write_text("brand_pattern,country_iso2,enabled,contract_ref,code_entrypoint\n<DEFAULT_NEUTRAL>,*,true,NONE,NONE\n", encoding="utf-8")
        lex_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim7)
        assert any("invalid rule_kind" in e for e in lex_errs) and any("invalid match_mode" in e for e in lex_errs) and any("missing enabled DEFAULT" in e for e in lex_errs)
        assert any("invalid rule_family" in e for e in lex_errs) and any("building_3d_rules_cfg.csv: forbidden DEFAULT sentinel" in e for e in lex_errs) and any("FK violation targets_0d_hygiene_cfg.tuple_slug" in e for e in lex_errs)
        assert any("targets_0d_hygiene_cfg.csv: invalid boolean value" in e for e in lex_errs) and any("FK violation wide_isochrone_tuples_cfg.macro_feature_group" in e for e in lex_errs)
        assert any("macro_feature_groups_cfg.csv: invalid enabled boolean" in e for e in lex_errs) and any("macro_feature_groups_cfg.csv: forbidden OFF contour sentinel" in e for e in lex_errs)
        assert any("division_levels_cfg.csv: missing country_iso2 or invalid is_extra_provincial_fallback" in e for e in lex_errs) and any("division_levels_cfg.csv: forbidden ALL/ANY sentinel" in e for e in lex_errs)
        assert any("division_levels_cfg.csv: invalid enabled boolean" in e for e in lex_errs) and any("brands_affluence_cfg.csv: forbidden <DEFAULT_NEUTRAL>" in e for e in lex_errs)
        assert any("FK violation gtfs_sources_cfg.operator_name" in e and "GHOST_OP" in e and "OFF_OP" not in e for e in lex_errs)

        poi_rows = proc.load_cfg_csv_to_temp_table("overture_build_morphology_store.poi_to_building_cat_cfg_csv", "tmp_test_poi_bld")
        b3d_rows = proc.load_cfg_csv_to_temp_table("overture_build_morphology_store.building_3d_rules_cfg_csv", "tmp_test_b3d_rules")
        hyg_rows = proc.load_cfg_csv_to_temp_table("prep_targets_0d_point.targets_0d_hygiene_cfg_csv", "tmp_test_hyg_0d")
        mg_rows = proc.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.macro_feature_groups_cfg_csv", "tmp_test_mg_52")
        assert len(poi_rows) == 55 and "P2B_STAR_DEFAULT" in poi_rows and "P2B_STAR_SFX_PLACE_OF_WORSHIP" in poi_rows
        assert len(b3d_rows) == 20 and "B3D_BE_UNIT_EXCLUDE_BOX" in b3d_rows and "B3D_STAR_MORPHO_MIXED_OFFSET" in b3d_rows and b3d_rows["B3D_STAR_DEF_FLOORS_RES"]["regex_or_cats_pipe"] == "*"
        assert len(hyg_rows) == 6 and "HYG_HOSPITAL_BE" in hyg_rows and "HYG_HOSPITAL_FR" not in hyg_rows and "HYG_TOWN_HALL_DE" not in hyg_rows and "HYG_GROCERY_LU" not in hyg_rows
        assert len(mg_rows) == 9 and "macro_cat_highway_access" in mg_rows and "macro_cat_urban_core" in mg_rows
        self.verify_dynamic_csv_footprint_scenarios()

        # 8) Portable CsvSovereigntyAuditorMixin root_dir / rules_path outside cwd=/app & Fail-Fast guards
        with tempfile.TemporaryDirectory() as ext_tmp:
            ext_c = Path(ext_tmp)
            for sub in ("config/csv", "core"): (ext_c / sub).mkdir(parents=True, exist_ok=True)
            (ext_c / "core/src_reader.py").write_text("COLS = ('ref_id', 'kind', 'crs', 'flag')\n", encoding="utf-8")
            (ext_c / "config/csv/tgt_cfg.csv").write_text("id,enabled,contract_ref,code_entrypoint\nok,true,NONE,NONE\n", encoding="utf-8")
            (ext_c / "config/csv/src_cfg.csv").write_text(
                "ref_id,kind,crs,flag,trace_col,enabled,contract_ref,code_entrypoint\n"
                "ghost,Z,EPSG:9999,maybe,t1,true,NONE,NONE\n",
                encoding="utf-8",
            )
            (ext_c / "config/audit_rules.yaml").write_text(
                "csv_sovereignty:\n  transverse_consumers: {}\n  extra_files:\n    src_cfg.csv: ['core/src_reader.py']\n"
                "  simple_fk_rules:\n    - {src_csv: 'src_cfg.csv', src_col: 'ref_id', tgt_csv: 'tgt_cfg.csv', tgt_col: 'id', extra: [], label: 'src->tgt'}\n"
                "  enum_rules:\n    - {csv: 'src_cfg.csv', col: 'kind', allowed: ['A', 'B'], to_upper: true, msg: 'bad kind'}\n"
                "    - {csv: 'src_cfg.csv', col: 'crs', allowed: 'ALLOWED_METRIC_CRS', to_upper: false, msg: 'bad crs'}\n"
                "  bool_rules:\n    - {csv: 'src_cfg.csv', cols: ['flag'], msg: 'bad flag'}\n"
                "  fk_traceability_cols:\n    src_cfg.csv: ['trace_col']\n",
                encoding="utf-8",
            )
            alt_cr = ext_c / "alt_csv_rules.yaml"
            alt_cr.write_text("csv_sovereignty:\n  transverse_consumers: {}\n  extra_files:\n    src_cfg.csv: ['core/src_reader.py']\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n", encoding="utf-8")
            bad_cr = ext_c / "bad_csv_rules.yaml"
            bad_cr.write_text("csv_sovereignty:\n  transverse_consumers: 'bad'\n  extra_files: {}\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n", encoding="utf-8")
            loc_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c)
            assert any("FK violation src->tgt" in e for e in loc_errs) and any("bad kind" in e for e in loc_errs)
            assert any("bad crs" in e for e in loc_errs) and any("bad flag" in e for e in loc_errs)
            assert not any("src_cfg.csv: dead CSV columns" in e for e in loc_errs)
            alt_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c, rules_path=alt_cr)
            assert any("src_cfg.csv: dead CSV columns ['trace_col']" in e for e in alt_errs) and not any("FK violation src->tgt" in e for e in alt_errs)
            with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-30\]"):
                CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c / "empty_sub", rules_path=ext_c / "missing.yaml")
            with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-30\]"):
                CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c, rules_path=bad_cr)
