# tests/utils_mock.py
# VERSION ID: 18

import re
import duckdb
import ast
from typing import Dict, Any, List, Optional


class ContractMockBuilder:
    """
    [GLOBAL-ARC-17] & [GLOBAL-ARC-28] Centralized Dynamic Mock Generator.
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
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
        "TINYINT[]": "[]::TINYINT[]"
    }

    @classmethod
    def create_table(
        cls,
        conn: duckdb.DuckDBPyConnection,
        table_name: str,
        contract: Dict[str, str],
        rows: Optional[List[Dict[str, Any]]] = None
    ) -> None:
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
            if not fields:
                return "STRUCT(__empty BOOLEAN)"
            return f"STRUCT({', '.join(fields)})"

        clean_contract = {}
        for name, dtype in contract.items():
            if dtype == "STRUCT":
                merged_dict = {}
                if rows:
                    for row in rows:
                        if name in row and row[name] not in ("NULL", "{'__empty': true}"):
                            try:
                                val_dict = ast.literal_eval(row[name])
                                if isinstance(val_dict, dict):
                                    merged_dict.update(val_dict)
                            except Exception:
                                pass
                if merged_dict:
                    clean_contract[name] = infer_struct_type(merged_dict)
                else:
                    clean_contract[name] = "STRUCT(__empty BOOLEAN)"
            elif dtype.startswith("STRUCT"):
                clean_contract[name] = re.sub(r'\bprimary\b', '"primary"', dtype)
            else:
                clean_contract[name] = dtype

        cols_def = ", ".join([f"{name} {dtype}" for name, dtype in clean_contract.items()])

        try:
            cmd = "CREATE " + f"TABLE {table_name} ({cols_def})"
            conn.execute(cmd)
        except Exception as e:
            import pytest
            pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to create table: {e}")

        if not rows:
            cols = []
            for col_name, col_type in contract.items():
                default_val = cls.DEFAULT_VALUES.get(col_type, "NULL")
                if col_type.startswith("STRUCT"):
                    default_val = "NULL"
                elif col_type.startswith("MAP"):
                    default_val = f"MAP([], [])::{col_type}"
                elif col_type.startswith("BIGINT["):
                    default_val = "[]::BIGINT[]"
                elif col_type.startswith("VARCHAR["):
                    default_val = "[]::VARCHAR[]"
                elif col_type.startswith("TINYINT["):
                    default_val = "[]::TINYINT[]"
                elif col_type.startswith("GEOMETRY"):
                    default_val = "ST_Multi(ST_GeomFromText('POINT(0 0)'))"

                cols.append(f"{default_val} AS {col_name}")

            sql = f"INSERT INTO {table_name} SELECT " + ", ".join(cols) + " WHERE 1=0"
            conn.execute(sql)
        else:
            selects = []
            for row in rows:
                cols = []
                if not row:
                    for col_name, col_type in contract.items():
                        cols.append(f"NULL AS {col_name}")
                else:
                    for col_name, col_type in contract.items():
                        if col_name in row:
                            val = str(row[col_name])
                        elif col_name == "entity_id" and "id" in row:
                            val = f"regexp_replace({row['id']}, '_[0-9a-f]+_[0-9]+$', '')"
                        else:
                            val = cls.DEFAULT_VALUES.get(col_type, "NULL")
                            if col_type.startswith("STRUCT"):
                                val = "NULL"
                            elif col_type.startswith("MAP"):
                                val = f"MAP([], [])::{col_type}"
                            elif col_type.startswith("BIGINT["):
                                val = "[]::BIGINT[]"
                            elif col_type.startswith("VARCHAR["):
                                val = "[]::VARCHAR[]"
                            elif col_type.startswith("TINYINT["):
                                val = "[]::TINYINT[]"
                            elif col_type.startswith("GEOMETRY"):
                                val = "ST_Multi(ST_GeomFromText('POINT(0 0)'))"

                        cols.append(f"{val} AS {col_name}")

                selects.append("SELECT " + ", ".join(cols))

            sql = f"INSERT INTO {table_name} " + "\nUNION ALL\n".join(selects)

            try:
                conn.execute(sql)
            except Exception as e:
                import pytest
                pytest.fail(f"[GLOBAL-ARC-28] Blind Mock Violation! Failed to insert data: {e}\nSQL: {sql}")
                
from tests.utils_mock_factories import ValhallaMockFactory  # noqa: E402

__all__ = [
    "ContractMockBuilder",
    "ValhallaMockFactory"
]