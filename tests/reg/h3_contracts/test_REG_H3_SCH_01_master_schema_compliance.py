# tests/reg/h3_contracts/test_REG_H3_SCH_01_master_schema_compliance.py

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Sch01MasterSchemaCompliance(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-SCH-01] Validates that GeoParquet output adheres to SSOT super_magnet_index and Bronze contracts."""

    def test_REG_H3_SCH_01_master_schema_compliance(self) -> None:
        contract = ParquetContractValidator.get_super_magnet_index_contract(metric_crs="EPSG:3035")
        rows = [{
            "h3_res12": "631195506436276223::BIGINT",
            "h3_res11": "626691906808905727::BIGINT",
            "h3_res9": "617684707554164735::BIGINT",
            "h3_res8": "613181107926794239::BIGINT",
            "geometry": "ST_Multi(ST_GeomFromText('POINT(3924000 3093000)'))::GEOMETRY('EPSG:3035')",
        }]
        pq_path = self.given_parquet("test_schema", contract, rows, filename="test_master_schema.parquet")
        assert ParquetContractValidator.validate_file(self.db, pq_path, contract, require_misc=False, rule_tag="[REG-H3-SCH-01]")

        col_dict = {
            col[0]: col[1]
            for col in self.db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        }
        assert col_dict["h3_res12"] == "BIGINT"
        assert col_dict["geometry"] == "GEOMETRY('EPSG:3035')"
        assert len(col_dict) == 63
