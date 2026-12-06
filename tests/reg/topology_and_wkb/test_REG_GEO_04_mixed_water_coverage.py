# tests/reg/topology_and_wkb/test_REG_GEO_04_mixed_water_coverage.py

import h3

from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest
from tests.reg.topology_and_wkb.mixin_topology import TopologySuiteMixin


class TestRegGeo04MixedWaterCoverage(TopologySuiteMixin, BaseGeoETLTest):
    """[REG-GEO-04] Validates that mixed topology geometries (linear canals and polygonal ponds) index exhaustively via WKB H3 UDF."""

    def test_REG_GEO_04_mixed_geometry_water_line_and_polygon_h3_coverage(self) -> None:
        register_core_spatial_udfs(self.db)
        canal_wkt = "LINESTRING(4.3450 50.8100, 4.3650 50.8100)"
        pond_wkt = "POLYGON((4.3500 50.8120, 4.3500 50.8130, 4.3520 50.8130, 4.3520 50.8120, 4.3500 50.8120))"

        res_canal = self.db.execute(
            f"SELECT h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('{canal_wkt}')), 10)"
        ).fetchone()
        assert res_canal is not None and len(res_canal[0]) >= 8

        lat_fn = h3.latlng_to_cell if hasattr(h3, "latlng_to_cell") else getattr(h3, "geo_to_h3")
        raw_mid_canal = lat_fn(50.8100, 4.3550, 10)
        expected_mid_canal = raw_mid_canal if isinstance(raw_mid_canal, int) else int(raw_mid_canal, 16)
        assert expected_mid_canal in res_canal[0]

        res_pond = self.db.execute(
            f"SELECT h3_polygon_wkb_to_cells_udf(ST_AsWKB(ST_GeomFromText('{pond_wkt}')), 10)"
        ).fetchone()
        assert res_pond is not None and len(res_pond[0]) >= 2
