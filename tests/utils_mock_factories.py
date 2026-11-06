# tests/utils_mock_factories.py
# VERSION ID: 11

import ast
import re
from typing import Any, Dict, List, Optional
import duckdb

from core.parquet_contracts import ParquetContractValidator


def infer_struct_type(d: dict) -> str:
    fields = []
    for k, v in d.items():
        if isinstance(v, float):
            t = "DOUBLE"
        elif isinstance(v, bool):
            t = "BOOLEAN"
        elif isinstance(v, int):
            t = "INTEGER"
        elif isinstance(v, list):
            t = "VARCHAR[]"
        elif isinstance(v, dict):
            t = infer_struct_type(v)
        else:
            t = "VARCHAR"
        fields.append(f'"{k}" {t}')
    return f"STRUCT({', '.join(fields)})" if fields else "STRUCT(__empty BOOLEAN)"


def resolve_clean_mock_contract(
    contract: Dict[str, str],
    rows: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, str]:
    clean_contract: Dict[str, str] = {}
    for name, dtype in contract.items():
        if dtype == "STRUCT":
            merged_dict: Dict[str, Any] = {}
            for row in rows or []:
                if name in row and row[name] not in ("NULL", "{'__empty': true}"):
                    try:
                        val_dict = ast.literal_eval(row[name])
                        if isinstance(val_dict, dict):
                            merged_dict.update(val_dict)
                    except Exception:
                        pass
            clean_contract[name] = infer_struct_type(merged_dict)
        elif dtype.startswith("STRUCT"):
            clean_contract[name] = re.sub(r"\bprimary\b", '"primary"', dtype)
        else:
            clean_contract[name] = dtype
    return clean_contract


class ValhallaMockFactory:
    """
    [GLOBAL-ARC-28] Centralizes the setup logic for Valhalla tests (API mocking & Routing Origins tables).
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
        from tests.utils_mock import ContractMockBuilder
        contract = {
            "origin_h3_cell": "BIGINT",
            "origin_anchor_h3_cell": "BIGINT",
            "infra_types": "VARCHAR[]",
        }
        rows = [{
            "origin_h3_cell": f"{origin_cell}::BIGINT",
            "origin_anchor_h3_cell": f"{anchor_cell}::BIGINT",
            "infra_types": infra_types,
        }]
        ContractMockBuilder.create_table(conn, table_name, contract, rows)
        return table_name
