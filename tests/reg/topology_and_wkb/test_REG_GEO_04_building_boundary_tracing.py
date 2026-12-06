# tests/reg/topology_and_wkb/test_REG_GEO_04_building_boundary_tracing.py

from pathlib import Path
import h3

from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest
from tests.reg.topology_and_wkb.mixin_topology import TopologySuiteMixin


class TestRegGeo04BuildingBoundaryTracing(TopologySuiteMixin, BaseGeoETLTest):
    """[REG-GEO-04] Validates WKB ring densification on long-walled buildings, sorted BIGINT[] H3 arrays, and ST_Covers."""

    def test_REG_GEO_04_unified_wkb_building_boundary_tracing(self) -> None:
        register_core_spatial_udfs(self.db)
        poly_wkt = "POLYGON((4.3500 50.8100, 4.3500 50.8101, 4.3550 50.8101, 4.3550 50.8100, 4.3500 50.8100))"
        res_idx = self.db.execute(
            f"SELECT h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('{poly_wkt}')), 10)"
        ).fetchone()
        assert res_idx is not None and len(res_idx[0]) >= 3
        assert res_idx[0] == sorted(res_idx[0])

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_mid_cell = lat_fn(50.81005, 4.3525, 10)
        expected_mid_cell = raw_mid_cell if isinstance(raw_mid_cell, int) else int(raw_mid_cell, 16)
        assert expected_mid_cell in res_idx[0]

        line_wkt = "LINESTRING(4.3450 50.8100, 4.3650 50.8100)"
        res_seg = self.db.execute(
            f"SELECT h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('{line_wkt}')), 9), "
            f"h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('{line_wkt}')), 10)"
        ).fetchone()
        assert res_seg is not None
        h3_r9, h3_r10 = res_seg[0], res_seg[1]
        assert len(h3_r10) >= 5 and h3_r10 == sorted(h3_r10) and h3_r9 == sorted(h3_r9)

        border_cmp = self.db.execute(
            "SELECT ST_Contains(ST_GeomFromText('POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))'), ST_GeomFromText('POINT(0 5)')), "
            "ST_Covers(ST_GeomFromText('POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))'), ST_GeomFromText('POINT(0 5)'))"
        ).fetchone()
        assert border_cmp == (False, True)
        div_sql = Path("core/sql/overture_build_morphology_store/01_ov_roads_and_magnets.sql").read_text(encoding="utf-8")
        assert "ST_Covers(" in div_sql
