# tests/global_arc/anti_oom/test_GLOBAL_ARC_23_massive_polygon.py
# VERSION ID: 01

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestGlobalArc23MassivePolygon(BaseGeoETLTest):
    """[GLOBAL-ARC-23] Validates that massive continental polygons are clipped to TOI before H3 polyfill."""

    def test_GLOBAL_ARC_23_anti_oom_massive_polygon(self) -> None:
        contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="buildings", feature_type="building"
        )
        rows = [{
            "id": "'1'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((-70 -70, -70 70, 70 70, 70 -70, -70 -70))'))",
            "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential'}"
        }]
        self.given_table("mock_ocean", contract, rows)

        processor = SpatialIndexingProcessor(self.db, [4.34, 50.80, 4.37, 50.81], [8], 5.0)
        processor.process_feature("mock_ocean", "out_ocean", "buildings", "building")
        self.assert_count("out_ocean", 1)