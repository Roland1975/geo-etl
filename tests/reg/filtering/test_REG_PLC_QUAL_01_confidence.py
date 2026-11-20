# tests/reg/filtering/test_REG_PLC_QUAL_01_confidence.py
# VERSION ID: 09

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegPlcQual01Confidence(BaseGeoETLTest):
    """
    [REG-PLC-QUAL-01] Places Dual-Threshold Quality Filtering (0.70 Standard / 0.50 Medical & Childcare).
    Validates CSV-driven dual confidence filtering on nested misc STRUCT.
    """

    def test_REG_PLC_QUAL_01_confidence(self) -> None:
        rows = [
            {
                "id": "'cafe_valid_090'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649000 665000)'))",
                "theme": "'places'",
                "type": "'place'",
                "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'confidence': 0.90}",
            },
            {
                "id": "'cafe_low_055'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649010 665000)'))",
                "theme": "'places'",
                "type": "'place'",
                "misc": "{'basic_category': 'cafe', 'category': 'coffee_shop', 'confidence': 0.55}",
            },
            {
                "id": "'med_rescued_055'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649020 665000)'))",
                "theme": "'places'",
                "type": "'place'",
                "misc": "{'basic_category': 'doctors_office', 'category': 'pediatric_clinic', 'confidence': 0.55}",
            },
            {
                "id": "'med_low_040'",
                "geometry": "ST_Multi(ST_GeomFromText('POINT(649030 665000)'))",
                "theme": "'places'",
                "type": "'place'",
                "misc": "{'basic_category': 'doctors_office', 'category': 'pediatric_clinic', 'confidence': 0.40}",
            },
        ]
        self.given_master_table("mock_conf", rows=rows, resolutions=[8], include_siblings=False)

        processor = SemanticFilteringProcessor(self.db, config=self.config)
        processor.process_feature("mock_conf", "out_conf", "places", "place")

        self.assert_survives("out_conf", "cafe_valid_090")
        self.assert_eliminated("out_conf", "cafe_low_055")
        self.assert_survives("out_conf", "med_rescued_055")
        self.assert_eliminated("out_conf", "med_low_040")