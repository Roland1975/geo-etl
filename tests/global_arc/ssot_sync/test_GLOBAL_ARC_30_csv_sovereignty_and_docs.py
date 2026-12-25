# tests/global_arc/ssot_sync/test_GLOBAL_ARC_30_csv_sovereignty_and_docs.py

from pathlib import Path
from typing import Mapping
import pytest

from core.base_processor import BaseProcessor
from tests.base_test import BaseGeoETLTest
from tests.global_arc.ssot_sync.mixin_ssot_sync import SsotSyncSuiteMixin
from tools.mixins.audit_workspace.mixin_csv_sovereignty_auditor import CsvSovereigntyAuditorMixin, _CSV_LOADERS
from tools.mixins.audit_workspace.mixin_doc_coherence_auditor import DocCoherenceAuditorMixin, _GUIDE_STALE_EXEMPT_CATEGORIES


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
        for tok in ("`29` Stages: `7` `iso` + `9` `infra` + `9` `overture` + `4` `exports`", "enrich_gtfs_layer_res12", "infra_audit_drop", "infra_build_transit_isochrones", "infra_build_routing_pillars", "infra_build_transit_probes", "overture_build_division_store", "overture_profile_territory_rules", "overture_build_road_network", "overture_build_morphology_store", "overture_build_habitable_origins", "overture_build_routing_targets", "exp_build_canonical_packs", "exp_build_rollups_and_gis", "exp_assemble_portal_kits_and_map", "exp_validate_sandbox_and_publish", "config/ini/exports_dag.ini", "data/runs/{iso,infra,overture,exports}/", "overture_v3", "28-CSV SSOT", "28 CSV", "28 SSOT CSV tables", "make sources-fetch", "git_forensics_routing", 'make batch-plan ids="003"', "docs/ssot/", "b<RANK>-lot<N>.<M>"):
            assert tok in readme_txt, f"Missing expected README.md token: {tok}"
        for stale_tok in ("`25` Stages", "25-CSV", "25 CSV", "25 SSOT CSV", "data/runs/{iso,infra,overture}/"):
            assert stale_tok not in readme_txt, f"Unexpected stale README.md token: {stale_tok}"
        assert all(tok not in readme_txt for tok in ("| `00` | `ingest_overture_transit`", "| `10` | `build_entity_store`", "| `11` | `build_entity_clipped_store`", "| `12` | `filter_entity_store`", "| `18` | `build_road_magnets_res12`", "| `19` | `snap_facade_entities_res12`", "| `20` | `compute_local_nuisances_res12`", "| `30` | `prep_origins_res11`", "| `35` | `route_valhalla_sparse_res11`"))
        guide_files = sorted((root / "docs/guides").rglob("*.md"))
        assert len(guide_files) == 30 and all(f"docs/guides/{g.relative_to(root / 'docs/guides').as_posix()}" in readme_txt for g in guide_files)

        def _write_tree(base: Path, files: Mapping[str, str]) -> Path:
            for rel_p, body in files.items():
                dst = base / rel_p; dst.parent.mkdir(parents=True, exist_ok=True); dst.write_text(body, encoding="utf-8")
            return base

        # 1) Orphan CSV column must be caught even if referenced inside tools/mixins/audit_workspace/
        sim1 = _write_tree(self.tmp_path / "sim_orphan", {
            "config/ini/stage_x.ini": "[stage_x]\ncfg_csv = config/csv/demo_cfg.csv\n",
            "config/csv/demo_cfg.csv": "pk_col,used_col,orphan_col,contract_ref,code_entrypoint\na,1,99,NONE,core/logic_stage_x.py\n",
            "core/logic_stage_x.py": '"""Docstring mentioning orphan_col."""\ntitle = "REPORT — orphan_col summary"\nx = row_cfg[\'pk_col\'] + row_cfg[\'used_col\']\n',
            "tools/mixins/audit_workspace/dummy.py": "ref = 'orphan_col'\n",
        })
        orphan_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim1)
        assert any("orphan_col" in e for e in orphan_errs), f"Expected orphan_col violation, got {orphan_errs}"

        # 2) Python AST silent fallbacks & throwaway '_ = (row_cfg[...])' guard
        sim2 = _write_tree(self.tmp_path / "sim_py_fb", {
            "core/bad_csv.py": (
                "def f(self, other_var):\n    cfg = self.load_cfg_csv_to_temp_table('k', 't')\n    for k, row_cfg in cfg.items():\n"
                "        a, b = row_cfg.get('x', 'def'), float(row_cfg['y'] or other_var)\n"
                "        c, d = _STRATUM_TO_LEVEL_ID.get('s', 'L0'), int(row_cfg['z'].strip() or '0')\n        _ = (row_cfg['z'],)\n"
                "        e = row_cfg['x'] if 'x' in row_cfg else ''\n        f_v = cfg[k].get('w', '0')\n        g_v = row_cfg.setdefault('u', '1')\n"
                "    h_v = [r.get('x') for r in cfg.values()]\n"
            ),
        })
        py_fb_errs = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim2)
        assert len(py_fb_errs) == 9 and any("throwaway" in e for e in py_fb_errs) and any("IfExp" in e for e in py_fb_errs) and any("setdefault" in e for e in py_fb_errs), f"Got {py_fb_errs}"

        # 3) SQL TRY_CAST / COALESCE(NULLIF(TRIM(...))) / CASE WHEN on aliased & unaliased tmp_cfg_*
        sim3 = _write_tree(self.tmp_path / "sim_sql_fb", {
            "core/sql/demo/01_bad.sql": (
                "SELECT TRY_CAST(TRIM(ps.h3_res) AS SMALLINT), COALESCE(NULLIF(TRIM(ps.ring_k), ''), '3'), CASE WHEN NULLIF(TRIM(ps.nms_k), '') IS NULL THEN '3' ELSE ps.nms_k END FROM tmp_cfg_pyramid_strata_25 ps;\n"
                "SELECT TRY_CAST(h3_res AS INT), COALESCE(NULLIF(TRIM(ring_k), ''), '3') FROM tmp_cfg_pyramid_strata_25 WHERE enabled = 'true';\n"
            ),
        })
        sql_fb_errs = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim3)
        assert len(sql_fb_errs) == 5 and any("unaliased" in e for e in sql_fb_errs) and any("CASE WHEN" in e for e in sql_fb_errs), f"Got {sql_fb_errs}"

        # 4) Broken inter-CSV FK graph (ingest/build, pyramid -> routing_tuples, brands -> filter_entity_store & routing_tuples)
        sim4 = _write_tree(self.tmp_path / "sim_fk", {
            "config/csv/ingest_overture_transit_cfg.csv": "schema_key,contract_ref,code_entrypoint\nplaces_place,NONE,NONE\nbuildings_building,NONE,NONE\n",
            "config/csv/filter_entity_store_cfg.csv": "schema_key,allowed_dim1_pipe,contract_ref,code_entrypoint\nplaces_place,grocery_store|cafe|bank_or_credit_union|post_office|non_routed_bc,NONE,NONE\nbuildings_building,residential|commercial,NONE,NONE\nghost_schema,*,NONE,NONE\n",
            "config/csv/poi_to_building_cat_cfg.csv": "rule_id,poi_primary_cat_pattern,match_mode,building_primary_cat,enabled,contract_ref,code_entrypoint\nR1,*,DEFAULT,ghost_bld_cat,true,NONE,NONE\n",
            "config/csv/brands_affluence_cfg.csv": "brand_pattern,fallback_basic_category,fallback_category,contract_ref,code_entrypoint\nbpost,shipping_or_delivery_service,post_office,NONE,NONE\nfoo,ghost_cat,ghost_cat,NONE,NONE\nbnp,bank_or_credit_union,bank_credit_union,NONE,NONE\nnr,non_routed_bc,non_routed_cat,NONE,NONE\nbadnone,NONE,cafe,NONE,NONE\n",
            "config/csv/routing_tuples_cfg.csv": "tuple_slug,entity_role,primary_cat,secondary_cat,routing_stratum,quota_group_slug,walk_s_m,bike_s_m,tc_s_m,auto_s_m,knn_quota,knn_safety_margin,enabled,contract_ref,code_entrypoint\nnms_x,POLE,nms_x,nms_x,STRATUM_1_PROXIMITY_R11,nms_x,900:1200,600:2500,0:0,0:0,1,1,true,NONE,NONE\npoi_shipping_or_delivery_service__post_office,POI,shipping_or_delivery_service,post_office,STRATUM_2_QUARTER_R10,post,900:1200,600:2500,0:0,0:0,1,1,false,NONE,NONE\npoi_non_routed__x,POI,non_routed_bc,non_routed_cat,STRATUM_0_NON_ROUTED,nr,0:0,0:0,0:0,0:0,0,0,false,NONE,NONE\n",
            "config/csv/pyramid_strata_nms_cfg.csv": "pole_stratum_slug,routing_stratum,input_quota_groups_pipe,walk_s_m,bike_s_m,tc_s_m,auto_s_m,knn_quota,knn_safety_margin,enabled,contract_ref,code_entrypoint\nnms_x,STRATUM_1_PROXIMITY_R11,nms_x,900:1200,600:2500,0:0,0:0,9,1,true,NONE,NONE\n",
        })
        fk_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim4)
        assert not any("brands_affluence_cfg.csv: dead CSV columns" in e and "fallback_category" in e for e in fk_errs)
        assert any("FK violation filter_entity_store_cfg.schema_key" in e for e in fk_errs) and any("FK violation brands_affluence_cfg.fallback_basic_category" in e for e in fk_errs)
        assert any("FK violation pyramid_strata_nms_cfg 'nms_x'" in e for e in fk_errs) and any("FK violation poi_to_building_cat_cfg.building_primary_cat" in e for e in fk_errs)
        assert any("FK violation brands_affluence_cfg -> routing_tuples_cfg" in e and "bank_credit_union" in e and "non_routed_cat" in e and "post_office" not in e for e in fk_errs)
        assert not any("FK violation brands_affluence_cfg.fallback_basic_category" in e and "shipping_or_delivery_service" in e for e in fk_errs) and any("asymmetric NONE" in e for e in fk_errs)

        # 5) Obsolete version path, removed tools, banned OFF, stale counts, ghost make target & legacy CLI
        sim5 = _write_tree(self.tmp_path / "sim_doc", {
            "Makefile": "check-q:\n\techo ok\niso-activate:\n\techo ok\netl-activate: iso-activate\n",
            "README.md": "# 17-Stage DAG[cite: 1] 23 CSV 25 guides `OFF` (`21` Stages) 21 Stages 21 étapes 26 CSV 26-CSV 26/26 CSV FK 26/26 30 stages Multi-DAG 30 étapes multi-DAG 26 guides\n",
            "docs/ssot/yaml/specs/demo.yaml": "desc: docs/v1.62/yaml/specs/\n",
            "docs/guides/infra/test_guide.md": 'See docs/v1.57/yaml/specs/ v1.61 v1.62 and run tools/run_patches.py, make night-audit, make agy-run, make update-paths, update_paths, `make ghost-target`, make etl-activate stages="0-100", tmp/agy_logs/ or tmp/audit_report_x.md.\n',
            "docs/guides/infra/alias_ok.md": 'Use make iso-activate stages="0-100" (alias silencieux: make etl-activate) with `26/26` and 26/26 NMS matches.\n',
        })
        (sim5 / "docs/prompts").mkdir(parents=True, exist_ok=True)
        doc_errs = DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim5)
        for exp_ref in ("docs/v1.57/", "docs/v1.62/", "v1.61", "v1.62", "make update-paths", "update_paths", "`OFF`", "23 CSV", "25 guides", "26 CSV", "26-CSV", "26/26 CSV", "FK 26/26", "`21` Stages", "21 Stages", "21 étapes", "30 stages Multi-DAG", "30 étapes multi-DAG", "26 guides", "make ghost-target", "legacy 'make activate'/'make etl-activate'", "tools/run_patches.py", "make night-audit", "make agy-run", "tmp/agy_logs/", "tmp/audit_report_", "[cite:", "17-Stage"):
            assert any(exp_ref in e for e in doc_errs), f"Expected '{exp_ref}' in {doc_errs}"
        assert any("docs/ssot/yaml/specs/demo.yaml" in e for e in doc_errs) and not any("alias_ok.md" in e for e in doc_errs), f"Unexpected doc_errs: {doc_errs}"

        # 6) GTFS/Valhalla CSV FK & tools/ silent fallback detection
        sim6 = _write_tree(self.tmp_path / "sim_gtfs_val", {
            "config/csv/gtfs_sources_cfg.csv": "operator_name,default_stop_label,default_route_label,contract_ref,code_entrypoint\nX,bad_stop,bad_route,NONE,NONE\n",
            "config/csv/gtfs_route_types_cfg.csv": "gtfs_route_type_code,stop_label,route_label,contract_ref,code_entrypoint\n3,stop_bus,route_bus,NONE,NONE\n",
            "config/csv/valhalla_routing_profiles_cfg.csv": "mode,valhalla_costing,is_matrix_routable,contract_ref,code_entrypoint\ntransit,multimodal,true,NONE,NONE\n",
            "tools/demo/bad_tool.py": "def g(raw_row):\n    return raw_row.get('mode', 'auto')\n",
        })
        gv_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim6)
        assert any("gtfs_sources_cfg" in e for e in gv_errs) and any("valhalla_routing_profiles_cfg.csv" in e for e in gv_errs)
        assert any("bad_tool.py" in e for e in CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim6))

        # 7) Duplicate PK col 0, invalid country_iso2, active_countries filtering, verbatim regexes & invalid rule_kind
        proc = BaseProcessor(self.db, config=self.config, load_spatial=False)
        for fname, key, body, tmp_t, err_rx in (
            ("dup_pk.csv", "test.dup_csv", "rule_id,country_iso2,val\nR1,*,a\nR1,BE,b\n", "tmp_test_dup", "Duplicate primary key"),
            ("bad_country.csv", "test.bad_c_csv", "rule_id,country_iso2,val\nR1,bel,a\n", "tmp_test_bad_c", "Invalid country_iso2"),
        ):
            fp = self.tmp_path / fname; fp.write_text(body, encoding="utf-8"); self.config[key] = fp.as_posix()
            with pytest.raises(ValueError, match=err_rx): proc.load_cfg_csv_to_temp_table(key, tmp_t)

        lex_rows = proc.load_cfg_csv_to_temp_table("overture_build_morphology_store.street_lexical_rules_cfg_csv", "tmp_test_lex_rules")
        assert "PFX_STAR_RUE" in lex_rows and "SEP_BE_BILINGUAL_SPLIT" in lex_rows and "PFX_FR_IMP" not in lex_rows and "SFX_DE_STRASSE" not in lex_rows
        assert self.db.execute("SELECT COUNT(*) FROM tmp_test_lex_rules WHERE country_iso2 NOT IN ('*', 'BE')").fetchone() == (0,)
        assert lex_rows["RE_STAR_POSTCODE_CLEAN"]["token_or_regex"] == r"^[A-Za-z\-\s]+"
        assert lex_rows["RE_STAR_HOUSE_NUM_STRIP"]["token_or_regex"] == r"^\s*[0-9]+[A-Za-z]?\s+|\s+[0-9]+[A-Za-z]?\s*$"
        assert lex_rows["RE_STAR_HOUSE_NUM_EXTRACT"]["token_or_regex"] == r"(?:^|\s)([0-9]+[A-Za-z]?)(?:\s|$)"

        sim7 = _write_tree(self.tmp_path / "sim_bad_lex", {
            "config/csv/street_lexical_rules_cfg.csv": "rule_id,country_iso2,rule_kind,token_or_regex,priority,enabled,contract_ref,code_entrypoint\nBAD_1,*,UNKNOWN_KIND,foo,10,true,road_topology_res12,NONE\n",
            "config/csv/poi_to_building_cat_cfg.csv": "rule_id,country_iso2,poi_primary_cat_pattern,match_mode,building_primary_cat,priority,enabled,contract_ref,code_entrypoint\nP1,*,hospital,BAD_MODE,medical,10,true,building_3d_bosa_res12,NONE\n",
            "config/csv/building_3d_rules_cfg.csv": "rule_id,country_iso2,rule_family,rule_key,regex_or_cats_pipe,num_val_1,num_val_2,enabled,contract_ref,code_entrypoint\nB1,*,BAD_FAMILY,k,DEFAULT,1,2,true,building_3d_bosa_res12,NONE\n",
            "config/csv/routing_tuples_cfg.csv": "tuple_slug,entity_role,primary_cat,routing_stratum,quota_group_slug,canonical_cat_key,is_2d_terminal_node,contract_ref,code_entrypoint\npoi_hospital__hospital,POI,hospital,STRATUM_0_DISCRETE_POLE,hospital,hospital,false,NONE,NONE\n",
            "config/csv/gtfs_sources_cfg.csv": "operator_name,enabled,contract_ref,code_entrypoint\nGHOST_OP,true,NONE,NONE\nOFF_OP,false,NONE,NONE\n",
            "config/csv/targets_0d_hygiene_cfg.csv": "rule_id,country_iso2,tuple_slug,corrob_roles_pipe,corrob_sec_cats_pipe,exclude_name_regex,include_name_regex,allow_explicit_brand,guard_in_tt_matrix,guard_in_wide_res12,enabled,contract_ref,code_entrypoint\nH1,*,ghost_slug,NONE,NONE,NONE,foo,maybe,true,true,true,targets_0d_point_res11,NONE\n",
            "config/csv/wide_isochrone_tuples_cfg.csv": "tuple_slug,routing_stratum,quota_group_slug,macro_feature_group,contract_ref,code_entrypoint\npoi_hospital__hospital,STRATUM_0_DISCRETE_POLE,hospital,macro_cat_ghost,NONE,NONE\n",
            "config/csv/macro_feature_groups_cfg.csv": "macro_feature_group,country_iso2,walk_contours_min_m,bike_contours_min_m,tc_contours_min_m,auto_contours_min_m,enabled,contract_ref,code_entrypoint\nmacro_cat_park,*,OFF,OFF,OFF,OFF,maybe,NONE,NONE\n",
            "config/csv/division_levels_cfg.csv": "rule_id,country_iso2,region_scope,hierarchy_level,parent_subtypes_pipe,fallback_to_level,is_extra_provincial_fallback,contract_ref,code_entrypoint\nL1,*,ALL,1,ANY,0,maybe,NONE,NONE\n",
            "config/csv/brands_affluence_cfg.csv": "brand_pattern,country_iso2,enabled,contract_ref,code_entrypoint\n<DEFAULT_NEUTRAL>,*,true,NONE,NONE\n",
        })
        lex_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim7)
        for msg_tok in ("invalid rule_kind", "invalid match_mode", "missing enabled DEFAULT", "invalid rule_family", "building_3d_rules_cfg.csv: forbidden DEFAULT sentinel", "FK violation targets_0d_hygiene_cfg.tuple_slug", "targets_0d_hygiene_cfg.csv: invalid boolean value", "FK violation wide_isochrone_tuples_cfg.macro_feature_group", "macro_feature_groups_cfg.csv: invalid enabled boolean", "macro_feature_groups_cfg.csv: forbidden OFF contour sentinel", "division_levels_cfg.csv: missing country_iso2 or invalid is_extra_provincial_fallback", "division_levels_cfg.csv: forbidden ALL/ANY sentinel", "division_levels_cfg.csv: invalid enabled boolean", "brands_affluence_cfg.csv: forbidden <DEFAULT_NEUTRAL>"):
            assert any(msg_tok in e for e in lex_errs)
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
        ext_c = _write_tree(self.tmp_path / "ext_csv_sov", {
            "core/src_reader.py": "COLS = ('ref_id', 'kind', 'crs', 'flag')\n",
            "config/csv/tgt_cfg.csv": "id,enabled,contract_ref,code_entrypoint\nok,true,NONE,NONE\n",
            "config/csv/src_cfg.csv": "ref_id,kind,crs,flag,trace_col,enabled,contract_ref,code_entrypoint\nghost,Z,EPSG:9999,maybe,t1,true,NONE,NONE\n",
            "config/audit_rules.yaml": (
                "csv_sovereignty:\n  transverse_consumers: {}\n  extra_files:\n    src_cfg.csv: ['core/src_reader.py']\n"
                "  simple_fk_rules:\n    - {src_csv: 'src_cfg.csv', src_col: 'ref_id', tgt_csv: 'tgt_cfg.csv', tgt_col: 'id', extra: [], label: 'src->tgt'}\n"
                "  enum_rules:\n    - {csv: 'src_cfg.csv', col: 'kind', allowed: ['A', 'B'], to_upper: true, msg: 'bad kind'}\n"
                "    - {csv: 'src_cfg.csv', col: 'crs', allowed: 'ALLOWED_METRIC_CRS', to_upper: false, msg: 'bad crs'}\n"
                "  bool_rules:\n    - {csv: 'src_cfg.csv', cols: ['flag'], msg: 'bad flag'}\n"
                "  fk_traceability_cols:\n    src_cfg.csv: ['trace_col']\n"
            ),
            "alt_csv_rules.yaml": "csv_sovereignty:\n  transverse_consumers: {}\n  extra_files:\n    src_cfg.csv: ['core/src_reader.py']\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n",
            "bad_csv_rules.yaml": "csv_sovereignty:\n  transverse_consumers: 'bad'\n  extra_files: {}\n  simple_fk_rules: []\n  enum_rules: []\n  bool_rules: []\n  fk_traceability_cols: {}\n",
        })
        loc_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c)
        assert all(any(t in e for e in loc_errs) for t in ("FK violation src->tgt", "bad kind", "bad crs", "bad flag"))
        assert not any("src_cfg.csv: dead CSV columns" in e for e in loc_errs)
        alt_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c, rules_path=ext_c / "alt_csv_rules.yaml")
        assert any("src_cfg.csv: dead CSV columns ['trace_col']" in e for e in alt_errs) and not any("FK violation src->tgt" in e for e in alt_errs)
        with pytest.raises(FileNotFoundError, match=r"\[GLOBAL-ARC-30\]"):
            CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c / "empty_sub", rules_path=ext_c / "missing.yaml")
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-30\]"):
            CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(ext_c, rules_path=ext_c / "bad_csv_rules.yaml")

        # 9) Cleaned docs/guides/ stale-token CI guard (6/6 categories enforced, README exempt) & docs/architecture/*.md coherence
        assert _GUIDE_STALE_EXEMPT_CATEGORIES == frozenset()
        cleaned_cats = ("infra", "theory", "ssot_csv", "pipeline_iso", "qa_and_exports", "devex_batch")
        modern_guide = (
            "28 CSV, 4 DAGs, 2x14, VALHALLA_CONCURRENCY=14, mem_limit: 20g, valhalla_io_workers=28, "
            "pillars_memory_limit_gb=44, probes_memory_limit_gb=16, 44GB, TEST <= 300L, 33-column, "
            "telemetry_heartbeats.parquet (33 col.), h3_res6_v3, to_h3_res6_v2=1, `to_h3_res6_v2=1`, "
            "42x1200, 125 CSV, 13 DAGs, 132GB.\n"
        )
        stale_bare = (
            "25 CSV, 3 DAGs, registre 3-DAG, 2x12, VALHALLA_CONCURRENCY=12, mem_limit 16g, mem_limit: 16g, "
            "valhalla_io_workers=24, pillars_memory_limit_gb=32, probes_memory_limit_gb=32, 32GB, "
            "TEST <= 250L, 29-column, telemetry_heartbeats 29 col, h3_res6_v1.\n"
        )
        stale_bt = (
            "`25-CSV`, `25` CSV, `3` DAGs, `2x12`, `16g`, `32 GB`, `TEST <= 250L`, "
            "`telemetry_heartbeats.parquet` (`29` col.), `h3_res6_v2`.\n"
        )
        sim_guide_ok = _write_tree(self.tmp_path / "sim_guide_ok", {
            "Makefile": "check-q:\n\techo ok\n",
            "README.md": "25 CSV, 25-CSV, 3 DAGs, 16g, 32GB.\n",
            "docs/architecture/good_arch.md": "# docs/architecture/good_arch.md\nRun `make check-q`.\n",
            **{f"docs/guides/{cat}/modern_guide.md": modern_guide for cat in cleaned_cats},
        })
        assert DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_guide_ok) == []
        sim_guide_bad = _write_tree(self.tmp_path / "sim_guide_bad", {
            "Makefile": "check-q:\n\techo ok\n",
            "docs/guides/infra/cli_flag_ok.md": "to_h3_res6_v2=1 and `to_h3_res6_v2=1`.\n",
            "docs/guides/theory/stale_bt_only.md": stale_bt,
            "docs/architecture/bad_arch.md": "# docs/architecture/bad_arch.md\nSee docs/v1.62/ and `make ghost-target`.\n",
            **{f"docs/guides/{cat}/stale_guide.md": stale_bare + stale_bt for cat in cleaned_cats},
        })
        g_errs = DocCoherenceAuditorMixin.collect_doc_coherence_issues(sim_guide_bad)
        assert not any("cli_flag_ok.md" in e for e in g_errs), f"False positive on CLI flag: {g_errs}"
        assert any("docs/architecture/bad_arch.md" in e and "docs/v1.62/" in e for e in g_errs) and any("docs/architecture/bad_arch.md" in e and "make ghost-target" in e for e in g_errs)
        for cat in cleaned_cats:
            cat_errs = [e for e in g_errs if f"docs/guides/{cat}/stale_guide.md: stale cleaned-guide token" in e]
            for tok in ("25 CSV", "`25-CSV", "`25` CSV", "3 DAGs", "`3` DAGs", "registre 3-DAG", "2x12", "VALHALLA_CONCURRENCY=12", "mem_limit 16g", "mem_limit: 16g", "16g", "valhalla_io_workers=24", "pillars_memory_limit_gb=32", "probes_memory_limit_gb=32", "32GB", "`32 GB", "TEST <= 250L", "29-column", "telemetry_heartbeats 29 col", "telemetry_heartbeats.parquet` (`29", "h3_res6_v1", "h3_res6_v2"):
                assert any(f"'{tok}'" in e for e in cat_errs), f"Missing '{tok}' in {cat}: {cat_errs}"
        bt_errs = [e for e in g_errs if "docs/guides/theory/stale_bt_only.md: stale cleaned-guide token" in e]
        for tok in ("`25-CSV", "`25` CSV", "`3` DAGs", "2x12", "16g", "`32 GB", "TEST <= 250L", "telemetry_heartbeats.parquet` (`29", "h3_res6_v2"):
            assert any(f"'{tok}'" in e for e in bt_errs), f"Missing backtick '{tok}' in {bt_errs}"

        # 10) Commercial CSV declarative rules (FK/enums/booleans), commercial _CSV_LOADERS & ast.If.test exemption
        assert {"load_commercial_territories_cfg", "load_commercial_portal_routing_cfg", "load_commercial_columns_cfg", "validate_commercial_exports_catalog"}.issubset(_CSV_LOADERS)
        sim_comm = _write_tree(self.tmp_path / "sim_comm", {
            "config/csv/commercial_territories_cfg.csv": "territory_slug,category,coverage_completeness,country_iso2,include_unknown_admin,enabled,contract_ref,code_entrypoint\nbe_bad,BAD_CAT,BAD_COV,DE,maybe,true,NONE,NONE\n",
            "config/csv/commercial_portal_routing_cfg.csv": "route_id,territory_slug,sample_territory_slug,target_portal,exposure_mode,allow_mcd_eu,enabled,contract_ref,code_entrypoint\nr1,ghost_t,ghost_s,bad_portal,BAD_MODE,maybe,true,NONE,NONE\n",
            "config/csv/commercial_columns_cfg.csv": "col_name,block_id,tier_min,source_table,public_dtype,license_tag,qa_policy,enabled,contract_ref,code_entrypoint\nc1,BAD_BLK,BAD_TIER,ghost_tbl,UINT16,BAD_LIC,bad_qa,true,NONE,NONE\n",
            "core/comm_probe.py": 'def p():\n    routes = load_commercial_portal_routing_cfg()\n    for r in routes.values():\n        if r["allow_mcd_eu"] or r["x"] != 1:\n            v = r["x"] or "fb"\n            w = r.get("x", "")\n            if (r["x"] or "fb") == "a":\n                return v, w\n',
        })
        comm_errs = CsvSovereigntyAuditorMixin.collect_csv_column_coverage_and_fk_issues(sim_comm)
        for tok in ("FK violation commercial_portal_routing_cfg.territory_slug", "FK violation commercial_portal_routing_cfg.sample_territory_slug", "invalid category values", "invalid coverage_completeness values", "invalid commercial country_iso2 values", "invalid target_portal values", "invalid exposure_mode values", "invalid block_id values", "invalid tier_min values", "invalid source_table values", "invalid public_dtype values", "invalid license_tag values", "invalid qa_policy values", "commercial_territories_cfg.csv: invalid boolean value", "commercial_portal_routing_cfg.csv: invalid boolean value"):
            assert any(tok in e for e in comm_errs), f"Missing commercial CSV check '{tok}' in {comm_errs}"
        comm_fb = CsvSovereigntyAuditorMixin.collect_csv_silent_fallback_issues(sim_comm)
        assert len(comm_fb) == 3 and not any(":4:" in e for e in comm_fb) and all(any(f":{ln}:" in e for e in comm_fb) for ln in (5, 6, 7)), f"Got {comm_fb}"
