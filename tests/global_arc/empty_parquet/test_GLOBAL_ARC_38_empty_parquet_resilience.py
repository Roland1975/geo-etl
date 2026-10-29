# tests/global_arc/empty_parquet/test_GLOBAL_ARC_38_empty_parquet_resilience.py
# VERSION ID: 01

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestGlobalArc38EmptyParquetResilience(BaseGeoETLTest):
    """[GLOBAL-ARC-38] Ensures 0-row GeoParquet files (BLOB vs GEOMETRY) are tolerated by ParquetContractValidator."""

    def test_GLOBAL_ARC_38_empty_parquet_metadata_resilience(self) -> None:
        contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
        pq_path = self.given_parquet("mock_empty_geo", contract, rows=[], filename="empty_geo.parquet")
        assert ParquetContractValidator.validate_file(self.db, pq_path, contract, require_misc=False) is True