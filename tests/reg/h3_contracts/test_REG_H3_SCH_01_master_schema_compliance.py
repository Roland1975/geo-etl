# tests/reg/h3_contracts/test_REG_H3_SCH_01_master_schema_compliance.py

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch01MasterSchemaCompliance(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-01] Validates that GeoParquet output adheres to the SSOT build_entity_store contract."""

    def test_REG_H3_SCH_01_master_schema_compliance(self) -> None:
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False, metric_crs="EPSG:3035")
        rows = [{
            "id": "'uuid-1234'",
            "h3_cell": "617549796718149631::BIGINT",
            "geometry": "ST_GeomFromText('POINT(3924000 3093000)')::GEOMETRY('EPSG:3035')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "has_name": "TRUE",
            "misc": "{'category': 'restaurant', 'confidence': 0.95}",
            "h3_res10": "[622053393961615359]::BIGINT[]",
        }]
        pq_path = self.given_parquet("test_schema", contract, rows, filename="test_master_schema.parquet")

        col_dict = {
            col[0]: col[1]
            for col in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        }
        expected_core = {
            "id": "VARCHAR",
            "h3_cell": "BIGINT",
            "geometry": "GEOMETRY('EPSG:3035')",
            "theme": "VARCHAR",
            "type": "VARCHAR",
            "version": "INTEGER",
            "has_name": "BOOLEAN",
            "h3_res10": "BIGINT[]",
            "misc": "STRUCT",
        }
        for col_name, expected_type in expected_core.items():
            assert col_name in col_dict
            assert col_dict[col_name] == expected_type or col_dict[col_name].startswith(expected_type)
        assert "confidence" not in col_dict