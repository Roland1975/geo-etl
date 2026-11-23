# tests/global_arc/geometry/test_GLOBAL_ARC_37_type_erosion.py

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.global_arc.geometry.mixin_geometry import GeometrySuiteMixin


class TestGlobalArc37TypeErosion(GeometrySuiteMixin, BaseGeoETLTest):
    """
    [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion).
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """

    def test_GLOBAL_ARC_37_anti_type_erosion(self) -> None:
        contract = ParquetContractValidator._get_contract("exec_ingest_overture_transit")
        rows = [{
            "id": "'test_erosion'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.35 50.81, 4.35 50.82, 4.36 50.82, 4.36 50.81, 4.35 50.81))'))",
            "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'cafe', 'confidence': 0.9}"
        }]
        self.given_table("mock_ingest", contract, rows)

        processor = SpatialIndexingProcessor(
            self.db, [4.34, 50.80, 4.37, 50.83], [8], config=self.config
        )
        processor.process_feature("mock_ingest", "out_entity_store", "places", "place")

        schema = {row[0]: row[1] for row in self.db.execute("DESCRIBE out_entity_store").fetchall()}
        assert schema["geometry"] == "GEOMETRY('EPSG:3812')", (
            f"[GLOBAL-ARC-37] Type Erosion: Expected GEOMETRY('EPSG:3812'), got {schema['geometry']}."
        )
        assert schema["misc"].startswith("STRUCT"), "[GLOBAL-ARC-37] Type Erosion: STRUCT bypassed."