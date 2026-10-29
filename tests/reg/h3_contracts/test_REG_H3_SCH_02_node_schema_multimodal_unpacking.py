# tests/reg/h3_contracts/test_REG_H3_SCH_02_node_schema_multimodal_unpacking.py
# VERSION ID: 01

from core.logic_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch02NodeSchemaMultimodalUnpacking(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-02] & [GLOBAL-ARC-45] Verifies siblings_ids and multimodal stop unpacking in Feature Store[cite: 1]."""

    def test_REG_H3_SCH_02_node_schema_conformity_and_multimodal_unpacking(self) -> None:
        rows_places = [{
            "id": "'place-1_cell_1'",
            "entity_id": "'place-1'",
            "h3_cell": "622053393961615359::BIGINT",
            "siblings_ids": "['place-2']::VARCHAR[]",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'restaurant', 'category': 'bistro'}",
            "h3_res10": "[622053393961615359]::BIGINT[]",
        }]
        self.given_master_table("mock_filtered_places", rows=rows_places, resolutions=[10], include_siblings=True)

        rows_stops = [{
            "id": "'STIB_100_cell_1'",
            "entity_id": "'STIB_100'",
            "h3_cell": "622053393961615359::BIGINT",
            "siblings_ids": "[]::VARCHAR[]",
            "theme": "'transit'",
            "type": "'stop'",
            "misc": "{'operator': 'STIB', 'name': 'Churchill', 'route_type': 'stop_tram', 'route_types': ['stop_tram', 'stop_bus']}",
            "h3_res10": "[622053393961615359]::BIGINT[]",
        }]
        self.given_master_table("mock_filtered_stops", rows=rows_stops, resolutions=[10], include_siblings=True)

        FeatureStoreProcessor(self.db, config=self.config).process_feature_store(
            source_tables=["mock_filtered_places", "mock_filtered_stops"],
            output_table_name="out_feature_store",
            resolution=10,
        )

        out_file = self.tmp_path / "out_feature_store.parquet"
        self.db.execute(f"COPY out_feature_store TO '{out_file.as_posix()}' (FORMAT PARQUET)")

        expected_contract = ParquetContractValidator.get_node_schema_contract()
        assert ParquetContractValidator.validate_file(
            self.db, out_file, expected_contract, require_misc=False, rule_tag="[REG-H3-SCH-02]"
        )

        self.assert_count("out_feature_store", 4)
        stop_modes = [
            r[0] for r in self.db.execute(
                "SELECT secondary_cat FROM out_feature_store WHERE theme = 'transit' ORDER BY secondary_cat"
            ).fetchall()
        ]
        assert stop_modes == ["stop_bus", "stop_tram"]