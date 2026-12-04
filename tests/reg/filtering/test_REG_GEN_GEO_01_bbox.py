# tests/reg/filtering/test_REG_GEN_GEO_01_bbox.py

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegGenGeo01Bbox(BaseGeoETLTest):
    """
    [REG-GEN-GEO-01] Strict BBOX Pre-Filtering.
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """

    def test_REG_GEN_GEO_01_bbox_filter(self) -> None:
        contract = ParquetContractValidator._get_contract(
            "exec_ingest_overture_transit", theme="places", feature_type="place"
        )
        rows = [
            {
                "id": "'in'",
                "geometry": "ST_GeomFromText('POINT(4.35 50.81)')",
                "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'cafe'}",
            },
            {
                "id": "'out'",
                "geometry": "ST_GeomFromText('POINT(2.35 48.85)')",
                "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'cafe'}",
            },
        ]
        self.given_table("mock_plc", contract, rows)

        processor = SpatialIndexingProcessor(
            self.db, [4.34, 50.80, 4.37, 50.82], [8], config=self.config
        )
        processor.process_feature("mock_plc", "out_bbox", "places", "place")

        self.assert_count("out_bbox", 1)
        self.assert_survives("out_bbox", "in")
        self.assert_eliminated("out_bbox", "out")
        proj_row = self.db.execute(
            "SELECT ST_X(ST_Centroid(geometry)), ST_Y(ST_Centroid(geometry)), len(h3_res8) FROM out_bbox WHERE id = 'in'"
        ).fetchone()
        assert proj_row is not None and float(proj_row[0]) > 100000.0 and float(proj_row[1]) > 100000.0
        assert int(proj_row[2]) == 1