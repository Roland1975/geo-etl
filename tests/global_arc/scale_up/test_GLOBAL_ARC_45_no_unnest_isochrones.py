# tests/global_arc/scale_up/test_GLOBAL_ARC_45_no_unnest_isochrones.py
# VERSION ID: 07

from pathlib import Path

from tests.base_test import BaseGeoETLTest, read_code_without_comments
from tests.global_arc.scale_up.mixin_scale_up import ScaleUpSuiteMixin


class TestGlobalArc45NoUnnestIsochrones(ScaleUpSuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-45] Strict 1NF Flat Relational Schema & Zero UNNEST/STRUCT_PACK in Stages 30..38 & 52."""

    def test_GLOBAL_ARC_45_no_unnest_in_isochrone_pipeline(self) -> None:
        checked_files = [
            Path("core/sql/prep_origins_res11/01_origins_and_res12_map.sql"),
            Path("core/sql/build_pyramid_poles_nms/01_local_masses_and_ring3_scores.sql"),
            Path("core/sql/build_pyramid_poles_nms/02_nms_election_and_origin_attach.sql"),
            Path("core/sql/prep_targets_0d_point/01_targets_0d_and_hygiene.sql"),
            Path("core/sql/prep_targets_1d_line/01_targets_1d_onramps_and_intersections.sql"),
            Path("core/sql/prep_targets_2d_single_street/01_poly_perimeter_candidates.sql"),
            Path("core/sql/prep_targets_2d_single_street/02_single_street_tiers.sql"),
            Path("core/sql/prep_targets_2d_multi_street/01_poly_perimeter_candidates.sql"),
            Path("core/sql/prep_targets_2d_multi_street/02_multi_street_tiers.sql"),
            Path("core/sql/route_valhalla_sparse_res11/01_unify_targets_and_blocks.sql"),
            Path("core/sql/route_valhalla_sparse_res11/02_finalize_sparse_edges.sql"),
            Path("core/sql/probe_regional_macro_routes/01_macro_parents_and_targets.sql"),
            Path("core/sql/probe_regional_macro_routes/02_finalize_macro_edges.sql"),
            Path("core/sql/backprop_tt_edges_res12/01_prepare_backprop_targets.sql"),
            Path("core/sql/backprop_tt_edges_res12/02_backprop_res12_edges.sql"),
            Path("core/sql/compute_tt_matrix_res12/01_targets_and_parents.sql"),
            Path("core/sql/compute_tt_matrix_res12/02_tt_matrix_and_edges.sql"),
            Path("core/sql/compute_tt_matrix_res12/03_tt_matrix_pivot.sql"),
            Path("core/sql/compute_tt_matrix_res12/04_block_batches.sql"),
            Path("core/sql/build_wide_feature_table_res12/01_selected_tuples_and_spine.sql"),
            Path("core/sql/build_wide_feature_table_res12/02_reachable_counts.sql"),
            Path("core/sql/build_wide_feature_table_res12/03_window_reachability.sql"),
            Path("core/logic_prep_origins_res11.py"),
            Path("core/logic_build_pyramid_poles_nms.py"),
            Path("core/logic_prep_targets_0d_point.py"),
            Path("core/logic_prep_targets_1d_line.py"),
            Path("core/logic_prep_targets_2d_single_street.py"),
            Path("core/logic_prep_targets_2d_multi_street.py"),
            Path("core/logic_route_valhalla_sparse_res11.py"),
            Path("core/logic_probe_regional_macro_routes.py"),
            Path("core/logic_backprop_tt_edges_res12.py"),
            Path("core/logic_compute_tt_matrix_res12.py"),
            Path("core/logic_build_wide_feature_table_res12.py"),
            Path("core/mixins/prep_origins_res11/mixin_prep_origins_audit.py"),
            Path("core/mixins/build_pyramid_poles_nms/mixin_pyramid_nms_audit.py"),
            Path("core/mixins/prep_targets_0d_point/mixin_prep_targets_0d_audit.py"),
            Path("core/mixins/prep_targets_1d_line/mixin_prep_targets_1d_audit.py"),
            Path("core/mixins/prep_targets_2d_single_street/mixin_prep_targets_2d_single_audit.py"),
            Path("core/mixins/prep_targets_2d_multi_street/mixin_prep_targets_2d_multi_audit.py"),
            Path("core/mixins/route_valhalla_sparse_res11/mixin_valhalla_sparse_audit.py"),
            Path("core/mixins/probe_regional_macro_routes/mixin_macro_routes_audit.py"),
            Path("core/mixins/backprop_tt_edges_res12/mixin_backprop_res12_audit.py"),
            Path("core/mixins/compute_tt_matrix_res12/mixin_tt_targets_prep.py"),
            Path("core/mixins/build_wide_feature_table_res12/mixin_wide_res12_tuples.py"),
            Path("core/mixins/build_wide_feature_table_res12/mixin_wide_res12_matrix.py"),
        ]
        for fpath in checked_files:
            clean_content = read_code_without_comments(fpath, strip_sql_comments=True).lower()
            assert "unnest(" not in clean_content, (
                f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'UNNEST' found in {fpath.name}."
            )
            assert "struct_pack(" not in clean_content, (
                f"[GLOBAL-ARC-45] Architectural Violation: Forbidden 'struct_pack' found in {fpath.name}."
            )
