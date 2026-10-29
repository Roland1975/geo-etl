# tests/reg/wide_tables/test_REG_WIDE_01_query_and_cube.py
# VERSION ID: 05

import pytest

from core.logic_reduce_res8_reports import hydrate_cartesian_cube_query
from core.logic_wide_query import WideTableQueryEngine
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from steps.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest
from tests.reg.wide_tables.mixin_wide_tables import WideTablesSuiteMixin


class TestRegWide01QueryAndCube(WideTablesSuiteMixin, BaseGeoETLTest):
    """[REG-WIDE-01], [GLOBAL-ARC-50] & [TOOL-STATS-01] WideTableQueryEngine and Stage 98/99 Cube integration[cite: 1]."""

    def test_REG_WIDE_01_wide_query_engine_and_res8_cube_integration(self) -> None:
        _, c9_int, _, run_dir, stage_dirs = self.build_wide_res10_res11_fixture()
        poly_wkt_wgs84 = "POLYGON((4.353 50.811, 4.353 50.813, 4.357 50.813, 4.357 50.811, 4.353 50.811))"

        query_engine = WideTableQueryEngine(self.db, config=self.config)
        iso_hits = query_engine.query_by_isochrone(
            "out_wide_res11", "mock_poly_ped_5", c9_int, "pedestrian", 5,
            {
                "has_bld_residential": True, "has_bld_unclassified": True, "is_face_to_secondary": True,
                "is_facing_road_with_tram": True, "has_pass_2": True, "has_orphan_address": True,
                "has_orphan_poi": True, "is_isolated_habited_bld": True, "has_fused_superpoi": True,
                "is_park_5_pedestrian": True,
            },
        )
        assert iso_hits.num_rows == 7

        bbox_hits = query_engine.query_by_polygon(
            "out_wide_res11", [4.350, 50.810, 4.360, 50.815],
            ["has_bld_residential", "has_bld_unclassified", "is_facing_road_with_bus", "has_orphan_address"],
        )
        assert bbox_hits.num_rows == 7

        wkt_hits = query_engine.query_by_polygon(
            "out_wide_res11", poly_wkt_wgs84, {"has_bld_residential": True, "has_orphan_poi": True}
        )
        assert wkt_hits.num_rows == 7

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\] Unsafe column identifier"):
            query_engine.query_by_polygon(
                "out_wide_res11", poly_wkt_wgs84, {"has_bld_residential; DROP TABLE out_wide_res11": True}
            )
        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\] Unsafe column identifier"):
            query_engine.query_by_polygon("out_wide_res11", poly_wkt_wgs84, ["1=1 OR has_bld_residential"])

        self.config["global.export_parquet"] = True
        run_map_res8_cube(self.config, run_dir, "map_res8_cube", stage_dirs)
        cube_dir = get_stage_run_dir(self.config, run_dir, "map_res8_cube")
        cube_pq = cube_dir / "datamart_res8_cube_res9.parquet"

        topo_cube_rows = self.db.execute(
            f"SELECT dim_1, dim_3, dim_4, dim_5, n_obs, n_active FROM read_parquet('{cube_pq.as_posix()}') "
            f"WHERE report_id = 'topology_face_to_face' AND stage_id = 'topology_face_to_face' AND h3_res = 9 ORDER BY dim_1 ASC"
        ).fetchall()
        assert topo_cube_rows == [
            ("<NULL>", "ISOLATED", "NONE", "0", 1, 0),
            ("commercial", "ISOLATED", "NONE", "0", 1, 0),
            ("residential", "secondary", "2", "1", 1, 1),
        ]

        ctx10_dims = self.db.execute(
            f"SELECT dim_1, dim_2, dim_3, dim_4, dim_5 FROM read_parquet('{cube_pq.as_posix()}') "
            f"WHERE report_id = 'build_context_store_res10' AND h3_res = 10"
        ).fetchone()
        assert ctx10_dims == ("true", "true", "true", "true", "true")

        self.db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_pq.as_posix()}')")
        for r in hydrate_cartesian_cube_query(self.db, "topology_face_to_face", "topology_face_to_face", num_dims=5):
            assert (r[3] == "NONE" and r[4] == "0") if r[2] == "ISOLATED" else (r[3] != "NONE" and r[4] != "0")

        run_reduce_res8_reports(self.config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
        reports_dir = get_stage_run_dir(self.config, run_dir, "reduce_res8_reports")
        reduced_pq = reports_dir / "datamart_reduced_reports_res9.parquet"
        wide11_reduced = self.db.execute(
            f"SELECT n_obs, n_active, n_cells, min_val, max_val, avg_val, std_val, med_val, len(h3_cells) "
            f"FROM read_parquet('{reduced_pq.as_posix()}') WHERE report_id = 'build_wide_feature_table_res11' AND h3_res = 11"
        ).fetchone()
        assert wide11_reduced == (7, 1, 7, 1, 1, 1.0, 0.0, 1.0, 7)