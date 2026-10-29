# tests/utils_mock_factories.py
# VERSION ID: 09

from typing import Any, List, Optional
import duckdb

from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder


class ValhallaMockFactory:
    """
    [GLOBAL-ARC-28] Centralizes the setup logic for Valhalla tests (API mocking & Routing Origins tables)[cite: 1].
    """
    @staticmethod
    def setup_mock_valhalla_response(mock_post: Any, coords: Optional[List[List[List[float]]]] = None) -> None:
        if coords is None:
            coords = [[[4.34, 50.8], [4.35, 50.8], [4.35, 50.81], [4.34, 50.81], [4.34, 50.8]]]
        mock_post.return_value.json.return_value = {
            "features": [{"geometry": {"type": "Polygon", "coordinates": coords}}]
        }
        mock_post.return_value.raise_for_status.return_value = None

    @staticmethod
    def create_mock_routing_origins(
        conn: duckdb.DuckDBPyConnection,
        table_name: str = "mock_origins",
        origin_cell: int = 613046197090779135,
        anchor_cell: int = 613046197090779135,
        infra_types: str = "['primary']::VARCHAR[]"
    ) -> str:
        contract = ParquetContractValidator._get_contract("exec_build_isochrone_origins")
        rows = [{
            "origin_h3_cell": f"{origin_cell}::BIGINT",
            "origin_anchor_h3_cell": f"{anchor_cell}::BIGINT",
            "infra_types": infra_types
        }]
        ContractMockBuilder.create_table(conn, table_name, contract, rows)
        return table_name