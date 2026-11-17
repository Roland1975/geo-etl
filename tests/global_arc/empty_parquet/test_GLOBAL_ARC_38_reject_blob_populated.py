# tests/global_arc/empty_parquet/test_GLOBAL_ARC_38_reject_blob_populated.py
# VERSION ID: 02

import pytest

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestGlobalArc38RejectBlobPopulated(BaseGeoETLTest):
    """[GLOBAL-ARC-38] Ensures that BLOB geometry is strictly rejected when the Parquet file has >= 1 row."""

    def test_GLOBAL_ARC_38_reject_blob_on_populated_tables(self) -> None:
        contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
        self.given_table("mock_ruined", contract, rows=[{}])
        self.db.execute("ALTER TABLE mock_ruined ALTER geometry TYPE BLOB")

        pq_path = self.tmp_path / "ruined_geo.parquet"
        self.db.execute(f"COPY mock_ruined TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

        with pytest.raises(
            TypeError, match=r"\[REG-H3-SCH-01\] Type mismatch for 'geometry'. Expected GEOMETRY, got BLOB"
        ):
            ParquetContractValidator.validate_file(
                self.db, pq_path, contract, require_misc=False, rule_tag="[REG-H3-SCH-01]"
            )