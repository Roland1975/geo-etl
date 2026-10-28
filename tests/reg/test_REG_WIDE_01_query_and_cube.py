# tests/reg/test_REG_WIDE_01_query_and_cube.py
# VERSION ID: 04

import pytest

from core.logic_reduce_res8_reports import hydrate_cartesian_cube_query
from core.logic_wide_query import WideTableQueryEngine
from executors.exec_map_res8_cube import run as run_map_res8_cube
from executors.exec_reduce_res8_reports import run as run_reduce_res8_reports
from steps.utils_execution import get_stage_run_dir
from tests.base_test import BaseGeoETLTest
from tests.reg.test_REG_WIDE_01_res10_res11 import build_wide_res10_res11_fixture


class TestRegWide01QueryAndCube(BaseGeoETLTest):
    """
    [REG-WIDE-01], [GLOBAL-ARC-27], [GLOBAL-ARC-50] & [TOOL-STATS-01]
    Validation of WideTableQueryEngine (Isochrone, BBOX, WKT & SQL injection protection)
    and Stage 98/99 Multi-Factor H3 Cube & Reduced OLAP Data Mart integration.
    """

    def test_REG_WIDE_01_wide_query_engine_and_res8_cube_integration(self) -> None:
        _, c9_int, _, run_dir, stage_dirs = build_wide_res10_res11_fixture(self)
        poly_wkt_wgs84 = "POLYGON((4.353 50.811, 4.353 50.813, 4.357 50.813, 4.357 50.811, 4.353 50.811))"

        query_engine = WideTableQueryEngine(self.db, config=self.config)
        iso_hits = query_engine.query_by_isochrone(
            wide_table_expr="out_wide_res11",
            polyfill_expr="mock_poly_ped_5",
            origin_h3_cell=c9_int,
            costing="pedestrian",
            contour=5,
            boolean_filters={
                "has_bld_residential": True,
                "has_bld_unclassified": True,
                "is_face_to_secondary": True,
                "is_facing_road_with_tram": True,
                "has_pass_2": True,
                "has_orphan_address": True,
                "has_orphan_poi": True,
                "is_isolated_habited_bld": True,
                "has_fused_superpoi": True,
                "is_park_5_pedestrian": True
            }
        )
        assert iso_hits.num_rows == 7

        bbox_hits = query_engine.query_by_polygon(
            wide_table_expr="out_wide_res11",
            polygon_wkt_or_bbox=[4.350, 50.810, 4.360, 50.815],
            boolean_filters=["has_bld_residential", "has_bld_unclassified", "is_facing_road_with_bus", "has_orphan_address"]
        )
        assert bbox_hits.num_rows == 7

        wkt_hits = query_engine.query_by_polygon(
            wide_table_expr="out_wide_res11",
            polygon_wkt_or_bbox=poly_wkt_wgs84,
            boolean_filters={"has_bld_residential": True, "has_orphan_poi": True}
        )
        assert wkt_hits.num_rows == 7

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\] Unsafe column identifier"):
            query_engine.query_by_polygon(
                wide_table_expr="out_wide_res11",
                polygon_wkt_or_bbox=poly_wkt_wgs84,
                boolean_filters={"has_bld_residential; DROP TABLE out_wide_res11": True}
            )

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-27\] Unsafe column identifier"):
            query_engine.query_by_polygon(
                wide_table_expr="out_wide_res11",
                polygon_wkt_or_bbox=poly_wkt_wgs84,
                boolean_filters=["1=1 OR has_bld_residential"]
            )

        self.config["global.export_parquet"] = True
        run_map_res8_cube(self.config, run_dir, "map_res8_cube", stage_dirs)
        cube_dir = get_stage_run_dir(self.config, run_dir, "map_res8_cube")
        cube_pq = cube_dir / "datamart_res8_cube_res9.parquet"

        topo_cube_rows = self.db.execute(f"""
            SELECT dim_1, dim_3, dim_4, dim_5, n_obs, n_active
            FROM read_parquet('{cube_pq.as_posix()}')
            WHERE report_id = 'topology_face_to_face' AND stage_id = 'topology_face_to_face' AND h3_res = 9
            ORDER BY dim_1 ASC
        """).fetchall()
        assert topo_cube_rows == [
            ("<NULL>", "ISOLATED", "NONE", "0", 1, 0),
            ("commercial", "ISOLATED", "NONE", "0", 1, 0),
            ("residential", "secondary", "2", "1", 1, 1)
        ]

        ctx10_dims = self.db.execute(f"""
            SELECT dim_1, dim_2, dim_3, dim_4, dim_5
            FROM read_parquet('{cube_pq.as_posix()}')
            WHERE report_id = 'build_context_store_res10' AND h3_res = 10
        """).fetchone()
        assert ctx10_dims == ("true", "true", "true", "true", "true")

        wide_res_levels = [
            r[0] for r in self.db.execute(
                f"SELECT DISTINCT h3_res FROM read_parquet('{cube_pq.as_posix()}') "
                f"WHERE report_id = 'build_wide_feature_table_res11' ORDER BY h3_res"
            ).fetchall()
        ]
        assert wide_res_levels == [8, 9, 10, 11]

        self.db.execute(f"CREATE OR REPLACE TEMP VIEW v_cube AS SELECT * FROM read_parquet('{cube_pq.as_posix()}')")
        hydrated_topo = hydrate_cartesian_cube_query(self.db, "topology_face_to_face", "topology_face_to_face", num_dims=5)
        for r in hydrated_topo:
            if r[2] == "ISOLATED":
                assert r[3] == "NONE" and r[4] == "0", f"Impossible ISOLATED Cartesian tuple survived: {r}"
            else:
                assert r[3] != "NONE" and r[4] != "0", f"Impossible non-ISOLATED Cartesian tuple survived: {r}"

        run_reduce_res8_reports(self.config, run_dir, "reduce_res8_reports", {"map_res8_cube": cube_dir})
        reports_dir = get_stage_run_dir(self.config, run_dir, "reduce_res8_reports")
        reduced_pq = reports_dir / "datamart_reduced_reports_res9.parquet"
        assert reduced_pq.exists()

        wide11_reduced = self.db.execute(f"""
            SELECT n_obs, n_active, n_cells, min_val, max_val, avg_val, std_val, med_val, len(h3_cells)
            FROM read_parquet('{reduced_pq.as_posix()}')
            WHERE report_id = 'build_wide_feature_table_res11' AND h3_res = 11
        """).fetchone()
        assert wide11_reduced == (7, 1, 7, 1, 1, 1.0, 0.0, 1.0, 7)

        assert (reports_dir / "report_topology_face_to_face.txt").exists()
        assert (reports_dir / "report_build_context_store_res10.txt").exists()
        assert (reports_dir / "report_build_wide_feature_table_res11.txt").exists()