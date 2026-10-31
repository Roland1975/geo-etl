# tests/utils_mock.py
# VERSION ID: 21

from typing import Any, Dict, List, Optional
import duckdb

from tests.utils_mock_factories import ValhallaMockFactory, resolve_clean_mock_contract


class ContractMockBuilder:
    """
    [GLOBAL-ARC-17], [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Centralized Dynamic Mock Generator.
    """
    DEFAULT_VALUES = {
        "VARCHAR": "'dummy'",
        "INTEGER": "1",
        "BIGINT": "1::BIGINT",
        "BOOLEAN": "FALSE",
        "GEOMETRY": "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
        "STRUCT": "NULL",
        "BIGINT[]": "[]::BIGINT[]",
        "VARCHAR[]": "[]::VARCHAR[]",
        "TINYINT[]": "[]::TINYINT[]",
    }

    @classmethod
    def _resolve_default_expr(cls, col_type: str) -> str:
        if col_type.startswith("STRUCT"):
            return "NULL"
        if col_type.startswith("MAP"):
            return f"MAP([], [])::{col_type}"
        if col_type.startswith("BIGINT["):
            return "[]::BIGINT[]"
        if col_type.startswith("VARCHAR["):
            return "[]::VARCHAR[]"
        if col_type.startswith("TINYINT["):
            return "[]::TINYINT[]"
        if col_type.startswith("GEOMETRY"):
            return "ST_Multi(ST_GeomFromText('POINT(0 0)'))"
        return cls.DEFAULT_VALUES.get(col_type, "NULL")

    @classmethod
    def create_table(
        cls,
        conn: duckdb.DuckDBPyConnection,
        table_name: str,
        contract: Dict[str, str],
        rows: Optional[List[Dict[str, Any]]] = None
    ) -> None:
        clean_contract = resolve_clean_mock_contract(contract, rows)
        cols_def = ", ".join([f"{name} {dtype}" for name, dtype in clean_contract.items()])
        try:
            conn.execute("CREATE " + f"TABLE {table_name} ({cols_def})")
        except Exception as e:
            import pytest
            pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to create table: {e}")

        if not rows:
            cols = [f"{cls._resolve_default_expr(c_type)} AS {c_name}" for c_name, c_type in contract.items()]
            conn.execute(f"INSERT INTO {table_name} SELECT {', '.join(cols)} WHERE 1=0")
            return

        selects = []
        for row in rows:
            if not row:
                cols = [f"NULL AS {col_name}" for col_name in contract.keys()]
            else:
                cols = []
                for col_name, col_type in contract.items():
                    if col_name in row:
                        val = str(row[col_name])
                    elif col_name == "entity_id" and "id" in row:
                        val = f"regexp_replace({row['id']}, '_[0-9a-f]{{15}}_[0-9]+$', '')"
                    elif col_name == "h3_cell" and "h3_res9" in row:
                        val = f"COALESCE(({row['h3_res9']})[1], 0)::BIGINT"
                    else:
                        val = cls._resolve_default_expr(col_type)
                    cols.append(f"{val} AS {col_name}")
            selects.append("SELECT " + ", ".join(cols))

        sql = f"INSERT INTO {table_name} " + "\nUNION ALL\n".join(selects)
        try:
            conn.execute(sql)
        except Exception as e:
            import pytest
            pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to insert data: {e}\nSQL: {sql}")


__all__ = ["ContractMockBuilder", "ValhallaMockFactory"]