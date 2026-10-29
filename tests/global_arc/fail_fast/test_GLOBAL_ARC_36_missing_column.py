# tests/global_arc/fail_fast/test_GLOBAL_ARC_36_missing_column.py
# VERSION ID: 01

import pytest

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestGlobalArc36MissingColumn(BaseGeoETLTest):
    """[GLOBAL-ARC-36] Validates that ParquetContractValidator raises ValueError when a mandatory column is missing."""

    def test_GLOBAL_ARC_36_zero_trust_missing_column(self) -> None:
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
        self.given_table("mock_missing", contract, rows=[])
        self.db.execute("ALTER TABLE mock_missing DROP COLUMN misc")

        pq_path = self.tmp_path / "corrupted_missing.parquet"
        self.db.execute(f"COPY mock_missing TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

        with pytest.raises(ValueError, match=r"Contract Violation: Missing mandatory column 'misc'"):
            ParquetContractValidator.validate_file(
                self.db,
                pq_path,
                contract,
                require_misc=True,
                rule_tag="[REG-H3-SCH-01]",
            )