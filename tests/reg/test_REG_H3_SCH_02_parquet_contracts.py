# tests/reg/test_REG_H3_SCH_02_parquet_contracts.py
# VERSION ID: 08

from core.logic_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegH3Sch02ParquetContracts(BaseGeoETLTest):
    """
    [REG-H3-SCH-02] & [GLOBAL-ARC-45] GeoParquet Node Schema (Feature Store Option B+C) Compliance & Conformity.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Consolidated on BaseGeoETLTest.
    """

    def test_REG_H3_SCH_02_node_schema_compliance(self) -> None:
        """
        [REG-H3-SCH-02] Validates that the generated GeoParquet strictly adheres
        to the enriched flat Feature Store contract (h3_index, id, entity_id, theme, type, primary_cat, secondary_cat).
        """
        contract = ParquetContractValidator.get_node_schema_contract()
        rows = [{
            "h3_index": "622053393961615359::BIGINT",
            "id": "'place-1_89184a56a3fffff_1'",
            "entity_id": "'place-1'",
            "theme": "'places'",
            "type": "'place'",
            "primary_cat": "'restaurant'",
            "secondary_cat": "'italian_restaurant'"
        }]
        pq_path = self.given_parquet("test_schema", contract, rows, filename="test_node_schema.parquet")

        columns = self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        col_dict = {col[0]: col[1] for col in columns}

        for col_name, expected_type in contract.items():
            assert col_name in col_dict, (
                f"[REG-H3-SCH-02] Violation: Mandatory column '{col_name}' is missing."
            )
            assert col_dict[col_name].startswith(expected_type), (
                f"[REG-H3-SCH-02] Type violation for '{col_name}': Expected {expected_type}."
            )

    def test_REG_H3_SCH_02_node_schema_conformity_and_multimodal_unpacking(self) -> None:
        """
        [REG-H3-SCH-02] & [GLOBAL-ARC-45] Verifies that build_feature_store propagates
        (id, entity_id, primary_cat, secondary_cat), unpacks siblings_ids [REG-FLT-DEDUP-01],
        and unpacks multimodal transit stops (['stop_tram', 'stop_bus'] -> 2 rows) (Option B+C).
        """
        rows_places = [{
            "id": "'place-1_cell_1'",
            "entity_id": "'place-1'",
            "h3_cell": "622053393961615359::BIGINT",
            "siblings_ids": "['place-2']::VARCHAR[]",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'basic_category': 'restaurant', 'category': 'bistro'}",
            "h3_res10": "[622053393961615359]::BIGINT[]"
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
            "h3_res10": "[622053393961615359]::BIGINT[]"
        }]
        self.given_master_table("mock_filtered_stops", rows=rows_stops, resolutions=[10], include_siblings=True)

        processor = FeatureStoreProcessor(self.db, config=self.config)
        processor.process_feature_store(
            source_tables=["mock_filtered_places", "mock_filtered_stops"],
            output_table_name="out_feature_store",
            resolution=10
        )

        out_file = self.tmp_path / "out_feature_store.parquet"
        self.db.execute(f"COPY out_feature_store TO '{out_file.as_posix()}' (FORMAT PARQUET)")

        expected_contract = ParquetContractValidator.get_node_schema_contract()
        assert ParquetContractValidator.validate_file(
            self.db,
            out_file,
            expected_contract,
            require_misc=False,
            rule_tag="[REG-H3-SCH-02]"
        ), "Node Schema deviates from SSOT YAML specification."

        self.assert_count("out_feature_store", 4)
        stop_modes = [
            r[0] for r in self.db.execute(
                "SELECT secondary_cat FROM out_feature_store WHERE theme = 'transit' ORDER BY secondary_cat"
            ).fetchall()
        ]
        assert stop_modes == ["stop_bus", "stop_tram"]