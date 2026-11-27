# tests/global_arc/scale_up/test_GLOBAL_ARC_51_spatial_join_guard.py

from pathlib import Path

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
        orig_dir = synth_run / get_stage_dir_name(self.config, "prep_origins_res11")
        orig_dir.mkdir(parents=True, exist_ok=True)
        pq_tmp = self.given_parquet(
            "tbl_synth_orig",
            ParquetContractValidator.get_origins_res11_contract(),
            [{"origin_res11": 626625352842559487, "h3_res9": 617618153587777535, "h3_res8": 613114553960407039}],
            filename="synth_origins.parquet",
        )
        (orig_dir / "origins_res11.parquet").write_bytes(pq_tmp.read_bytes())

        sum_35, viol_35 = probe.probe_sql_explain(
            "route_valhalla_sparse_res11", run_override=str(synth_run), sample_blocks=2
        )
        assert len(sum_35) >= 7 and viol_35 == []

        sum_36, viol_36 = probe.probe_sql_explain(
            "probe_regional_macro_routes", run_override=str(synth_run), sample_blocks=2
        )
        assert len(sum_36) >= 5 and viol_36 == []

        for stg in (
            "build_division_store",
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
            assert len(summaries) >= 1 and viol == []

        assert probe.execute(stage_override="prep_origins_res11", run_override=str(synth_run), sample_blocks=2) == 0
