# tests/global_arc/fail_fast/test_GLOBAL_ARC_36_type_mismatch.py
# VERSION ID: 01

from typing import Callable, Dict
import pytest

from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestGlobalArc36TypeMismatch(BaseGeoETLTest):
    """[GLOBAL-ARC-36] Validates that ParquetContractValidator raises TypeError on column type mismatches."""

    @pytest.mark.parametrize(
        "contract_getter, table_name, col_name, bad_type, rule_tag, expected_pattern",
        [
            (
                ParquetContractValidator.get_metrics_schema_contract,
                "mock_native",
                "accessible_places_count",
                "VARCHAR",
                "[REG-METRICS-01]",
                r"Type mismatch for 'accessible_places_count'. Expected INTEGER, got VARCHAR",
            ),
            (
                ParquetContractValidator.get_node_schema_contract,
                "mock_complex",
                "entity_id",
                "BIGINT",
                "[REG-H3-SCH-02]",
                r"Type mismatch for 'entity_id'. Expected VARCHAR, got BIGINT",
            ),
        ],
    )
    def test_GLOBAL_ARC_36_zero_trust_type_mismatch(
        self,
        contract_getter: Callable[[], Dict[str, str]],
        table_name: str,
        col_name: str,
        bad_type: str,
        rule_tag: str,
        expected_pattern: str,
    ) -> None:
        contract = contract_getter()
        self.given_table(table_name, contract, rows=[{}])
        self.db.execute(f"ALTER TABLE {table_name} ALTER {col_name} TYPE {bad_type}")

        pq_path = self.tmp_path / f"{table_name}.parquet"
        self.db.execute(f"COPY {table_name} TO '{pq_path.as_posix()}' (FORMAT PARQUET)")

        with pytest.raises(TypeError, match=expected_pattern):
            ParquetContractValidator.validate_file(
                self.db,
                pq_path,
                contract,
                require_misc=False,
                rule_tag=rule_tag,
            )