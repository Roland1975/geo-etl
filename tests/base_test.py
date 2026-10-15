# tests/base_test.py
# VERSION ID: 02

from pathlib import Path
from typing import Dict, Any, List, Optional
import duckdb
import pytest

from core.parquet_contracts import ParquetContractValidator
from core.utils_assertions import (
    verify_row_count,
    verify_survival,
    verify_elimination
)
from tests.conftest import get_mock_config
from tests.utils_mock import ContractMockBuilder, ValhallaMockFactory


def read_code_without_comments(file_path: Path, strip_sql_comments: bool = False) -> str:
    """
    [GLOBAL-ARC-31] Static analysis helper for architectural meta-tests.
    Reads a source file and strips inline Python comments (#) and optionally SQL comments (--).
    """
    raw_lines = file_path.read_text(encoding="utf-8").splitlines()
    cleaned_lines: List[str] = []
    for line in raw_lines:
        clean_line = line.split("#")[0]
        if strip_sql_comments:
            clean_line = clean_line.split("--")[0]
        cleaned_lines.append(clean_line)
    return "\n".join(cleaned_lines)


class BaseGeoETLTest:
    """
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Pure OOP Base Test Class for GEO ETL.
    Automatically injects an isolated in-memory DuckDB instance (self.db),
    a temporary directory (self.tmp_path), and a compliant StrictConfig dictionary (self.config).
    """
    db: duckdb.DuckDBPyConnection
    tmp_path: Path
    config: Dict[str, Any]

    @pytest.fixture(autouse=True)
    def _inject_base_fixtures(
        self,
        memory_db: duckdb.DuckDBPyConnection,
        tmp_path: Path
    ) -> None:
        self.db = memory_db
        self.tmp_path = tmp_path
        self.config = get_mock_config()

    def given_table(
        self,
        table_name: str,
        contract: Dict[str, str],
        rows: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        """
        [GLOBAL-ARC-28] Creates an in-memory DuckDB table strictly bound to an SSOT contract.
        """
        ContractMockBuilder.create_table(self.db, table_name, contract, rows)
        return table_name

    def given_master_table(
        self,
        table_name: str,
        rows: Optional[List[Dict[str, Any]]] = None,
        resolutions: Optional[List[int]] = None,
        include_siblings: bool = False
    ) -> str:
        """
        [GLOBAL-ARC-28] & [REG-H3-SCH-01] Resolves the Master Entity/Filtered Store contract
        and creates the corresponding in-memory DuckDB table.
        """
        active_res = resolutions if resolutions is not None else [9]
        contract = ParquetContractValidator.get_master_schema_contract(
            active_res,
            include_siblings=include_siblings
        )
        ContractMockBuilder.create_table(self.db, table_name, contract, rows)
        return table_name

    def given_parquet(
        self,
        table_name: str,
        contract: Dict[str, str],
        rows: Optional[List[Dict[str, Any]]] = None,
        filename: Optional[str] = None
    ) -> Path:
        """
        [GLOBAL-ARC-28] Creates an SSOT-compliant table and exports it to a Parquet file in self.tmp_path.
        """
        ContractMockBuilder.create_table(self.db, table_name, contract, rows)
        out_name = filename if filename is not None else f"{table_name}.parquet"
        pq_path = self.tmp_path / out_name
        pq_path.parent.mkdir(parents=True, exist_ok=True)
        self.db.execute(f"COPY {table_name} TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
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


class BaseValhallaTest(BaseGeoETLTest):
    """
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Specialized OOP Base Class for Valhalla Isochrone tests.
    Pre-configures mock Valhalla API endpoints and provides a unified setup helper.
    """

    @pytest.fixture(autouse=True)
    def _inject_valhalla_config(self, _inject_base_fixtures: None) -> None:
        self.config["alias_25__build_isochrones.valhalla_api_url"] = "http://mock"

    def given_origins_and_mock_api(
        self,
        mock_post: Any,
        coords: Optional[List[List[List[float]]]] = None,
        table_name: str = "mock_origins",
        origin_cell: int = 613046197090779135,
        anchor_cell: int = 613046197090779135,
        infra_types: str = "['primary']::VARCHAR[]"
    ) -> str:
        ValhallaMockFactory.setup_mock_valhalla_response(mock_post, coords=coords)
        return ValhallaMockFactory.create_mock_routing_origins(
            self.db,
            table_name=table_name,
            origin_cell=origin_cell,
            anchor_cell=anchor_cell,
            infra_types=infra_types
        )