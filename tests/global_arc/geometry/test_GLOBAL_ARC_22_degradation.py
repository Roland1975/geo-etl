# tests/global_arc/geometry/test_GLOBAL_ARC_22_degradation.py

from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest
from tests.global_arc.geometry.mixin_geometry import GeometrySuiteMixin


class TestGlobalArc22Degradation(GeometrySuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-22] Geometric Degradation Resilience via ST_ExtractMultiParts_UDF."""

    def test_GLOBAL_ARC_22_degradation_rejection(self) -> None:
        register_core_spatial_udfs(self.db)
        edge_row = self.db.execute(
            "SELECT len(ST_ExtractMultiParts_UDF(ST_AsWKB(ST_Intersection("
            "ST_GeomFromText('POLYGON((4.34 50.805, 4.37 50.805, 4.37 50.82, 4.34 50.82, 4.34 50.805))'), "
            "ST_MakeEnvelope(4.34, 50.80, 4.37, 50.805))), 'polygon'))"
        ).fetchone()
        assert edge_row is not None and int(edge_row[0]) == 0

        gc_wkt = (
            "GEOMETRYCOLLECTION("
            "POLYGON((4.35 50.801, 4.36 50.801, 4.36 50.804, 4.35 50.804, 4.35 50.801)), "
            "LINESTRING(4.35 50.801, 4.36 50.804), "
            "POINT(4.355 50.802))"
        )
        row = self.db.execute(
            f"SELECT len(parts), ST_GeometryType(ST_GeomFromWKB(parts[1])) FROM ("
            f"SELECT ST_ExtractMultiParts_UDF(ST_AsWKB(ST_GeomFromText('{gc_wkt}')), 'polygon') AS parts)"
        ).fetchone()
        assert row is not None and row[0] == 1 and row[1] in ("POLYGON", "MULTIPOLYGON")
