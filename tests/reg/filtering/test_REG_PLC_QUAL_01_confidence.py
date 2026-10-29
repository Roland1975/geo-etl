# tests/reg/filtering/test_REG_PLC_QUAL_01_confidence.py
# VERSION ID: 08

from core.logic_filter_entity_store import SemanticFilteringProcessor
from tests.base_test import BaseGeoETLTest


class TestRegPlcQual01Confidence(BaseGeoETLTest):
    """
    [REG-PLC-QUAL-01] Confidence Filter.
    Tests the native extraction from the nested misc STRUCT.
    """

    def test_REG_PLC_QUAL_01_confidence(self) -> None:
        rows = [
            {"id": "'valid'", "theme": "'places'", "type": "'place'", "misc": "{'category': 'cafe', 'confidence': 0.9}"},
            {"id": "'low'", "theme": "'places'", "type": "'place'", "misc": "{'category': 'cafe', 'confidence': 0.4}"},
        ]
        self.given_master_table("mock_conf", rows=rows, resolutions=[8], include_siblings=False)

        processor = SemanticFilteringProcessor(self.db)
        processor.process_feature("mock_conf", "out_conf", "places", "place", categories_filter=["*"], confidence_threshold=0.7)

        self.assert_survives("out_conf", "valid")
        self.assert_eliminated("out_conf", "low")