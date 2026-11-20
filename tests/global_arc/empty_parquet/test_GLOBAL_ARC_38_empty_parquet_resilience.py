# tests/global_arc/empty_parquet/test_GLOBAL_ARC_38_empty_parquet_resilience.py
# VERSION ID: 02

import pytest

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestGlobalArc38EmptyParquetResilience(BaseGeoETLTest):
    """[GLOBAL-ARC-38] Ensures 0-row GeoParquet files (BLOB vs GEOMETRY) are tolerated by ParquetContractValidator."""

    def test_GLOBAL_ARC_38_empty_parquet_metadata_resilience(self) -> None:
        contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
        self.given_table("mock_empty_geo", contract, rows=[])
        self.db.execute("ALTER TABLE mock_empty_geo ALTER geometry TYPE BLOB")
        pq_path = self.tmp_path / "empty_geo_blob.parquet"
        self.db.execute(f"COPY mock_empty_geo TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(self.db, pq_path, contract, require_misc=False) is True

        self.db.execute("ALTER TABLE mock_empty_geo ALTER h3_cell TYPE VARCHAR")
        bad_pq_path = self.tmp_path / "empty_bad_col.parquet"
        self.db.execute(f"COPY mock_empty_geo TO '{bad_pq_path.as_posix()}' (FORMAT PARQUET)")
        with pytest.raises(TypeError, match="Type mismatch for 'h3_cell'"):
            ParquetContractValidator.validate_file(self.db, bad_pq_path, contract, require_misc=False)