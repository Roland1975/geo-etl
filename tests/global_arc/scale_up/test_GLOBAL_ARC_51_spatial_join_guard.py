# tests/global_arc/scale_up/test_GLOBAL_ARC_51_spatial_join_guard.py

import contextlib
import io
from pathlib import Path
import h3

from core.parquet_contracts import ParquetContractValidator
from core.utils.dag.dag_stage_paths import get_stage_dir_name
from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin
from tools.sql_probe import SqlProbeTool


class TestGlobalArc51SpatialJoinGuard(ScaleUpSuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-51] Validates static and EXPLAIN (FORMAT JSON) spatial/relational join guardrails
    across all core/sql/**/*.sql scripts and rejects unbounded CROSS/TRUE/comma JOINs.
    """

    def test_GLOBAL_ARC_51_spatial_and_relational_join_guard(self) -> None:
        probe = SqlProbeTool(root_dir=Path("."), config=self.config)
        static_violations = probe.audit_static_sql_joins()
        assert static_violations == [], (
            f"[GLOBAL-ARC-51] Static SQL join violations found: {static_violations}"
        )

        for fname, sql_txt in (
            ("bad_unbounded_cross.sql", "SELECT a.origin_res11, b.target_res11 FROM tbl_origins a CROSS JOIN tbl_targets b;\n"),
            ("bad_join_on_true.sql", "SELECT a.id, b.id FROM tbl_origins a JOIN tbl_targets b ON TRUE;\n"),
            ("bad_join_on_1eq1.sql", "SELECT a.id, b.id FROM tbl_origins a LEFT JOIN tbl_targets b ON 1 = 1;\n"),
            ("bad_comma_join.sql", "SELECT a.id, b.id FROM t1 a, t2 b WHERE a.x = b.x;\n"),
        ):
            bad_f = self.tmp_path / fname
            bad_f.write_text(sql_txt, encoding="utf-8")
            errs = probe.audit_static_sql_joins([bad_f])
            assert len(errs) == 1 and "[GLOBAL-ARC-51]" in errs[0], f"Expected violation for {fname}, got {errs}"

        allowed_values_sql = self.tmp_path / "allowed_values_cross.sql"
        allowed_values_sql.write_text(
            "SELECT a.id, dx.x FROM tbl_origins a CROSS JOIN (VALUES (-1), (0), (1)) dx(x);\n",
            encoding="utf-8",
        )
        assert probe.audit_static_sql_joins([allowed_values_sql]) == []

        for fname, sql_txt in (
            ("01_unify_targets_and_blocks.sql", "SELECT a.id, b.id FROM tbl_origins a JOIN tbl_targets b ON a.id = b.id;\n"),
            ("99_custom_spatial.sql", "SELECT a.id, b.id FROM tbl_a a JOIN tbl_b b ON ST_DWithin(a.geometry, b.geometry, 50.0);\n"),
            ("98_gy_substring_bypass.sql", "SELECT a.entry_strategy, b.road_topology FROM tbl_a a JOIN tbl_b b ON ST_Intersects(a.geometry, b.geometry);\n"),
            ("97_multi_stmt_masking.sql", "SELECT h3_res8 FROM src;\nSELECT a.id, b.id FROM tbl_a a JOIN tbl_b b ON ST_DWithin(a.geometry, b.geometry, 50.0);\n"),
            ("96_multi_join_masking.sql", "SELECT a.id, b.id, c.id FROM tbl_a a JOIN tbl_b b ON a.h3_res8 = b.h3_res8 AND ST_DWithin(a.geometry, b.geometry, 50.0) JOIN tbl_c c ON ST_DWithin(a.geometry, c.geometry, 50.0);\n"),
        ):
            ug_f = self.tmp_path / fname
            ug_f.write_text(sql_txt, encoding="utf-8")
            guard_errs = probe.audit_static_sql_joins([ug_f])
            assert len(guard_errs) == 1 and "missing spatial partitioning guard" in guard_errs[0], (
                f"Expected spatial guard violation for {fname}, got {guard_errs}"
            )

        ops_cp: list[str] = []
        viol_cp: list[str] = []
        SqlProbeTool._inspect_plan_nodes(
            [{"name": "CROSS_PRODUCT", "children": [{"operator_cardinality": 200}, {"operator_cardinality": 300}]}],
            "test_cp#1", ops_cp, viol_cp, is_spatial=False,
        )
        assert len(viol_cp) == 1 and "unbounded CROSS_PRODUCT" in viol_cp[0]
        viol_nl: list[str] = []
        SqlProbeTool._inspect_plan_nodes(
            [{"name": "NESTED_LOOP_JOIN", "children": [{"operator_cardinality": 100}, {"operator_cardinality": 150}]}],
            "test_nl#1", [], viol_nl, is_spatial=True,
        )
        assert len(viol_nl) == 1 and "unbounded NESTED_LOOP_JOIN" in viol_nl[0]
        viol_ok: list[str] = []
        SqlProbeTool._inspect_plan_nodes(
            [{"name": "CROSS_PRODUCT", "children": [{"operator_cardinality": 3}, {"operator_cardinality": 500}]}],
            "test_ok#1", [], viol_ok, is_spatial=False,
        )
        assert viol_ok == []

        synth_run = self.tmp_path / "ISO_SYNTH_PROBE"
        r11_cells = sorted(h3.str_to_int(c) for c in h3.grid_disk(h3.latlng_to_cell(50.81, 4.35, 11), 5))[:70]
        r12_cells = sorted(h3.str_to_int(c) for c in h3.grid_disk(h3.latlng_to_cell(50.81, 4.35, 12), 5))[:70]
        for stg_key, pq_name, contract, rows in (
            ("prep_origins_res11", "origins_res11.parquet", ParquetContractValidator.get_origins_res11_contract(), [{"origin_res11": c, "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8))} for c in r11_cells]),
            ("prep_targets_0d_point", "targets_0d_point_res11.parquet", ParquetContractValidator.get_targets_0d_point_res11_contract(), [{"target_res11": c, "target_res12": r12_cells[i], "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8)), "tuple_slug": "'poi_bakery'", "entity_id": f"'e{i}'"} for i, c in enumerate(r11_cells)]),
            ("build_road_magnets_res12", "road_magnets_res12.parquet", ParquetContractValidator.get_road_magnets_res12_contract(), [{"h3_res12": c, "h3_res11": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 11)), "h3_res10": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 10)), "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8))} for c in r12_cells]),
            ("snap_facade_entities_res12", "super_magnet_features.parquet", ParquetContractValidator.get_super_magnet_features_contract(), [{"h3_res12": c, "h3_res11": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 11)), "h3_res10": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 10)), "h3_res9": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 9)), "h3_res8": h3.str_to_int(h3.cell_to_parent(h3.int_to_str(c), 8)), "entity_role": "'poi'", "entity_id": f"'p{i}'"} for i, c in enumerate(r12_cells)]),
        ):
            s_dir = synth_run / get_stage_dir_name(self.config, stg_key)
            s_dir.mkdir(parents=True, exist_ok=True)
            pq_tmp = self.given_parquet(f"tbl_synth_{stg_key}", contract, rows, filename=f"synth_{pq_name}")
            (s_dir / pq_name).write_bytes(pq_tmp.read_bytes())

        sum_35, viol_35 = probe.probe_sql_explain(
            "route_valhalla_sparse_res11", run_override=str(synth_run), sample_blocks=2
        )
        assert len(sum_35) >= 7 and viol_35 == []

        sum_36, viol_36 = probe.probe_sql_explain(
            "probe_regional_macro_routes", run_override=str(synth_run), sample_blocks=2
        )
        assert len(sum_36) >= 5 and viol_36 == []

        for stg in (
            "ingest_overture_transit",
            "build_entity_store",
            "build_entity_clipped_store",
            "filter_entity_store",
            "overture_build_division_store",
            "overture_profile_territory_rules",
            "build_road_magnets_res12",
            "snap_facade_entities_res12",
            "compute_local_nuisances_res12",
            "build_daas_index_res12",
            "build_pyramid_poles_nms",
            "prep_targets_0d_point",
            "prep_targets_1d_line",
            "prep_targets_2d_single_street",
            "prep_targets_2d_multi_street",
            "backprop_tt_edges_res12",
            "compute_tt_matrix_res12",
            "build_wide_feature_table_res12",
        ):
            summaries, viol = probe.probe_sql_explain(stg, run_override=str(synth_run), sample_blocks=2)
            min_stmts = 5 if stg == "overture_profile_territory_rules" else 1
            assert len(summaries) >= min_stmts and viol == []

        buf_all = io.StringIO()
        with contextlib.redirect_stdout(buf_all):
            assert probe.execute(stage_override="all", run_override=str(synth_run), sample_blocks=2) == 0
        out_all = buf_all.getvalue()
        for expected_plan in (
            "01_origins_and_res12_map.sql#1",
            "01_nodes_and_links.sql#1",
            "01_address_and_residuals.sql#1",
            "02_building_3d_and_part_calibration.sql#1",
            "03_poi_chains_and_quality.sql#1",
        ):
            assert expected_plan in out_all, f"Missing Multi-DAG plan '{expected_plan}' in stage=all output."
