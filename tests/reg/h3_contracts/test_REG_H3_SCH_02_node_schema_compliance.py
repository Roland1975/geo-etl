# tests/reg/h3_contracts/test_REG_H3_SCH_02_node_schema_compliance.py
# VERSION ID: 01

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch02NodeSchemaCompliance(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-02] Validates that the generated GeoParquet adheres to the flat Feature Store contract[cite: 1]."""

    def test_REG_H3_SCH_02_node_schema_compliance(self) -> None:
        contract = ParquetContractValidator.get_node_schema_contract()
        rows = [{
            "h3_index": "622053393961615359::BIGINT",
            "id": "'place-1_89184a56a3fffff_1'",
            "entity_id": "'place-1'",
            "theme": "'places'",
            "type": "'place'",
            "primary_cat": "'restaurant'",
            "secondary_cat": "'italian_restaurant'",
        }]
        pq_path = self.given_parquet("test_schema", contract, rows, filename="test_node_schema.parquet")

        col_dict = {
            col[0]: col[1]
            for col in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        }
        for col_name, expected_type in contract.items():
            assert col_name in col_dict
            assert col_dict[col_name].startswith(expected_type)