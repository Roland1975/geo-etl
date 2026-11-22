# tests/global_arc/scale_up/test_GLOBAL_ARC_51_spatial_join_guard.py

from tests.base_test import BaseGeoETLTest
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin
from tools.sql_probe import SqlProbeTool


class TestGlobalArc51SpatialJoinGuard(ScaleUpSuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-51] Validates static and EXPLAIN (FORMAT JSON) spatial/relational join guardrails
    across all 39 core/sql/**/*.sql scripts and rejects unbounded CROSS JOINs.
    """

    def test_GLOBAL_ARC_51_spatial_and_relational_join_guard(self) -> None:
        probe = SqlProbeTool()
        static_violations = probe.audit_static_sql_joins()
        assert static_violations == [], (
            f"[GLOBAL-ARC-51] Static SQL join violations found: {static_violations}"
        )

        bad_cross_sql = self.tmp_path / "bad_unbounded_cross.sql"
        bad_cross_sql.write_text(
            "-- synthetic unbounded cross join\n"
            "SELECT a.origin_res11, b.target_res11\n"
            "FROM tbl_origins a\n"
            "CROSS JOIN tbl_targets b;\n",
            encoding="utf-8",
        )
        cross_errs = probe.audit_static_sql_joins([bad_cross_sql])
        assert len(cross_errs) == 1 and "[GLOBAL-ARC-51]" in cross_errs[0]

        allowed_values_sql = self.tmp_path / "allowed_values_cross.sql"
        allowed_values_sql.write_text(
            "SELECT a.id, dx.x FROM tbl_origins a CROSS JOIN (VALUES (-1), (0), (1)) dx(x);\n",
            encoding="utf-8",
        )
        assert probe.audit_static_sql_joins([allowed_values_sql]) == []

        unguarded_spatial = self.tmp_path / "01_unify_targets_and_blocks.sql"
        unguarded_spatial.write_text(
            "SELECT a.id, b.id FROM tbl_origins a JOIN tbl_targets b ON a.id = b.id;\n",
            encoding="utf-8",
        )
        guard_errs = probe.audit_static_sql_joins([unguarded_spatial])
        assert len(guard_errs) == 1 and "missing spatial partitioning guard" in guard_errs[0]

        sum_35, viol_35 = probe.probe_sql_explain("route_valhalla_sparse_res11", sample_blocks=2)
        assert len(sum_35) >= 7 and viol_35 == []

        sum_36, viol_36 = probe.probe_sql_explain("probe_regional_macro_routes", sample_blocks=2)
        assert len(sum_36) >= 5 and viol_36 == []

        for stg in (
            "prep_targets_1d_line",
            "prep_targets_2d_single_street",
            "prep_targets_2d_multi_street",
            "backprop_tt_edges_res12",
            "compute_tt_matrix_res12",
            "build_wide_feature_table_res12",
        ):
            summaries, viol = probe.probe_sql_explain(stg, sample_blocks=2)
            assert len(summaries) >= 1 and viol == []

        assert probe.execute(stage_override="route_valhalla_sparse_res11", sample_blocks=2) == 0
