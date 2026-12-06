# tests/mixin_test_assertions.py

from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_assertions import (
    verify_elimination,
    verify_row_count,
    verify_survival,
)
from tests.utils_mock import ContractMockBuilder


class GeoETLAssertionsMixin:
    """
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] OOP Mixin for SSOT-bound table/Parquet creation and assertions.
    """
    db: duckdb.DuckDBPyConnection
    tmp_path: Path

    def given_table(
        self,
        table_name: str,
        contract: Dict[str, str],
        rows: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        ContractMockBuilder.create_table(self.db, table_name, contract, rows)
        return table_name

    def given_master_table(
        self,
        table_name: str,
        rows: Optional[List[Dict[str, Any]]] = None,
        resolutions: Optional[List[int]] = None,
        include_siblings: bool = False,
        metric_crs: Optional[str] = None,
    ) -> str:
        active_res = resolutions if resolutions is not None else [9]
        crs = metric_crs if metric_crs is not None else "EPSG:3035"
        contract: Dict[str, str] = {
            "id": "VARCHAR", "h3_cell": "BIGINT", "geometry": f"GEOMETRY('{crs}')",
            "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER", "has_name": "BOOLEAN", "misc": "JSON",
        }
        for r in active_res:
            contract[f"h3_res{r}"] = "BIGINT[]"
        if include_siblings:
            contract["entity_id"] = "VARCHAR"
            contract["siblings_ids"] = "VARCHAR[]"
        ContractMockBuilder.create_table(self.db, table_name, contract, rows)
        return table_name

    def given_parquet(
        self,
        table_name: str,
        contract: Dict[str, str],
        rows: Optional[List[Dict[str, Any]]] = None,
        filename: Optional[str] = None,
        compression: str = "ZSTD",
    ) -> Path:
        ContractMockBuilder.create_table(self.db, table_name, contract, rows)
        out_name = filename if filename is not None else f"{table_name}.parquet"
        pq_path = self.tmp_path / out_name
        pq_path.parent.mkdir(parents=True, exist_ok=True)
        self.db.execute(f"COPY {table_name} TO '{pq_path.as_posix()}' (FORMAT PARQUET, COMPRESSION '{compression}')")
        return pq_path

    def assert_count(self, table_name: str, expected: int) -> None:
        assert verify_row_count(self.db, table_name, expected), (
            f"Row count mismatch in '{table_name}': expected {expected}."
        )

    def assert_survives(self, table_name: str, entity_id: str) -> None:
        assert verify_survival(self.db, table_name, entity_id), (
            f"Expected entity '{entity_id}' to survive in '{table_name}', but it was eliminated."
        )

    def assert_eliminated(self, table_name: str, entity_id: str) -> None:
        assert verify_elimination(self.db, table_name, entity_id), (
            f"Expected entity '{entity_id}' to be eliminated from '{table_name}', but it survived."
        )