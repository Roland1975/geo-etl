# tests/global_arc/geometry/test_GLOBAL_ARC_22_degradation.py

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.global_arc.geometry.mixin_geometry import GeometrySuiteMixin


class TestGlobalArc22Degradation(GeometrySuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-22] Geometric Degradation Resilience.
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """

    def test_GLOBAL_ARC_22_degradation_rejection(self) -> None:
        contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="buildings", feature_type="building"
        )
        rows = [{
            "id": "'1'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.34 50.805, 4.37 50.805, 4.37 50.82, 4.34 50.82, 4.34 50.805))'))",
            "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential'}"
        }]
        self.given_table("mock_edge", contract, rows)

        processor = SpatialIndexingProcessor(
            self.db, [4.34, 50.80, 4.37, 50.805], [8], config=self.config
        )
        processor.process_feature("mock_edge", "out_deg", "buildings", "building")
        self.assert_count("out_deg", 0)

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