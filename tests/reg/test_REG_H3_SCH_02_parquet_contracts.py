# tests/reg/test_REG_H3_SCH_02_parquet_contracts.py
# VERSION ID: 07

from core.logic_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegH3Sch02ParquetContracts(BaseGeoETLTest):
    """
    [REG-H3-SCH-02] & [GLOBAL-ARC-45] GeoParquet Node Schema (Feature Store) Compliance & Conformity.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Consolidated on BaseGeoETLTest.
    """

    def test_REG_H3_SCH_02_node_schema_compliance(self) -> None:
        """
        [REG-H3-SCH-02] Validates that the generated GeoParquet strictly adheres
        to the flat Feature Store contract (build_feature_store) [GLOBAL-ARC-45].
        """
        contract = ParquetContractValidator.get_node_schema_contract()
        rows = [{
            "h3_index": "622053393961615359::BIGINT",
            "entity_id": "'place-1'",
            "theme": "'places'",
            "type": "'place'"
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

        assert "h3_index_str" not in contract, "SSOT contract must not require h3_index_str."
        assert "h3_index_str" not in col_dict, "[REG-H3-SCH-02] Violation: 'h3_index_str' must not be present."

    def test_REG_H3_SCH_02_node_schema_conformity(self) -> None:
        """
        [REG-H3-SCH-02] & [GLOBAL-ARC-45] Verifies that build_feature_store aggregates data
        into a pure EAV scalar flat table and unpacks siblings_ids accurately [REG-FLT-DEDUP-01].
        """
        rows = [{
            "id": "'place-1'",
            "siblings_ids": "['place-2']::VARCHAR[]",
            "theme": "'places'",
            "type": "'place'",
            "h3_res10": "[622053393961615359]::BIGINT[]"
        }]
        self.given_master_table("mock_filtered_places", rows=rows, resolutions=[10], include_siblings=True)

        processor = FeatureStoreProcessor(self.db)
        processor.process_feature_store(
            source_tables=["mock_filtered_places"],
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

        columns = self.db.execute("DESCRIBE SELECT * FROM out_feature_store").fetchall()
        col_names = [c[0] for c in columns]
        assert "h3_index" in col_names, "Spatial primary key 'h3_index' is missing."
        assert "entity_id" in col_names, "Scalar column 'entity_id' is missing."
        assert "places_ids" not in col_names, "[GLOBAL-ARC-45] Anti-OOM: VARCHAR[] arrays must be eradicated."

        self.assert_count("out_feature_store", 2)