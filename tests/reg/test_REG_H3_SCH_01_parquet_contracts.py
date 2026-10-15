# tests/reg/test_REG_H3_SCH_01_parquet_contracts.py
# VERSION ID: 10

from core.logic_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegH3Sch01ParquetContracts(BaseGeoETLTest):
    """
    [REG-H3-SCH-01] GeoParquet Master Schema Compliance & End-to-End Conformity.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Consolidated on BaseGeoETLTest.
    """

    def test_REG_H3_SCH_01_master_schema_compliance(self) -> None:
        """
        [REG-H3-SCH-01] Validates that the GeoParquet output strictly adheres
        to the SSOT build_entity_store contract (confidence encapsulated in misc, exact EPSG:3812 CRS).
        """
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
        rows = [{
            "id": "'uuid-1234'",
            "geometry": "ST_GeomFromText('POINT(4.3 50.8)')::GEOMETRY('EPSG:3812')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": "{'category': 'restaurant', 'confidence': 0.95}",
            "h3_res10": "[622053393961615359]::BIGINT[]"
        }]
        pq_path = self.given_parquet("test_schema", contract, rows, filename="test_master_schema.parquet")

        columns = self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        col_dict = {col[0]: col[1] for col in columns}

        expected_core = {
            "id": "VARCHAR",
            "geometry": "GEOMETRY('EPSG:3812')",
            "theme": "VARCHAR",
            "type": "VARCHAR",
            "version": "INTEGER",
            "h3_res10": "BIGINT[]",
            "misc": "STRUCT"
        }

        for col_name, expected_type in expected_core.items():
            assert col_name in col_dict, (
                f"[REG-H3-SCH-01] Contract violation: Missing mandatory column '{col_name}'."
            )
            assert col_dict[col_name] == expected_type or col_dict[col_name].startswith(expected_type), (
                f"[REG-H3-SCH-01] Type violation for '{col_name}': Expected {expected_type}, got {col_dict[col_name]}."
            )

        assert "confidence" not in col_dict, (
            "[REG-H3-SCH-01] Violation: 'confidence' should not be at the root."
        )

    def test_REG_H3_SCH_01_master_schema_conformity(self) -> None:
        """
        [REG-H3-SCH-01] End-to-end Master Schema Enforcement through SpatialIndexingProcessor.
        """
        contract_ingest = ParquetContractValidator._get_contract("exec_ingest_overture_transit")
        rows = [{
            "id": "'uuid-1'",
            "geometry": "ST_GeomFromText('POINT(4.35 50.81)')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": "{'category': 'cafe', 'confidence': 0.95}"
        }]
        self.given_table("mock_places", contract_ingest, rows)

        processor = SpatialIndexingProcessor(self.db, [4.34, 50.80, 4.37, 50.82], [8, 9])
        processor.process_feature("mock_places", "out_master", "places", "place")

        out_file = self.tmp_path / "out_master.parquet"
        self.db.execute(f"COPY out_master TO '{out_file.as_posix()}' (FORMAT PARQUET)")

        expected_contract = ParquetContractValidator.get_master_schema_contract([8, 9], include_siblings=False)
        assert ParquetContractValidator.validate_file(
            self.db,
            out_file,
            expected_contract,
            require_misc=True,
            rule_tag="[REG-H3-SCH-01]"
        ), "Master Schema deviates from SSOT YAML specification."