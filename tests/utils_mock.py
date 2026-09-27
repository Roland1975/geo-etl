# tests/utils_mock.py
# VERSION ID: UMK41
import duckdb
from typing import Dict, Any, List

class ContractMockBuilder:
    """
    [GLOBAL-ARC-17] & [GLOBAL-ARC-28] Centralized Dynamic Mock Generator.
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Ensures that temporary tables used in unit tests strictly mirror the 
    data contracts defined in core.parquet_contracts (driven by the YAML SSOT).
    Auto-hydrates missing columns with legal default dummy values to prevent BinderExceptions.
    """
    
    DEFAULT_VALUES = {
        'VARCHAR': "'dummy'",
        'INTEGER': "1",
        'BIGINT': "1::BIGINT",
        'GEOMETRY': "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
        'STRUCT': "{'__empty': true}",
        'BIGINT[]': "[]::BIGINT[]",
        'VARCHAR[]': "[]::VARCHAR[]",
        'TINYINT[]': "[]::TINYINT[]"
    }

    @classmethod
    def create_table(cls, conn: duckdb.DuckDBPyConnection, table_name: str, contract: Dict[str, str], rows: List[Dict[str, Any]]) -> None:
        if not rows:
            raise ValueError("[GLOBAL-ARC-17] Test Mock Violation: Cannot create an empty mock table.")
        
        selects = []
        for row in rows:
            cols = []
            for col_name, col_type in contract.items():
                # Exact type match
                default_val = cls.DEFAULT_VALUES.get(col_type, "NULL")
                
                # Structural prefix overrides (handling dynamic lengths like STRUCT(...) or arrays)
                if col_type.startswith('STRUCT'):
                    default_val = "{'__empty': true}"
                elif col_type.startswith('BIGINT['):
                    default_val = "[]::BIGINT[]"
                elif col_type.startswith('VARCHAR['):
                    default_val = "[]::VARCHAR[]"
                elif col_type.startswith('TINYINT['):
                    default_val = "[]::TINYINT[]"

                # Apply user override if provided in the test
                val = row.get(col_name, default_val)
                cols.append(f"{val} AS {col_name}")
            
            selects.append("SELECT " + ", ".join(cols))
        
        sql = f"CREATE TEMP TABLE {table_name} AS\n" + "\nUNION ALL\n".join(selects)
        
        try:
            conn.execute(sql)
        except Exception as e:
            raise ValueError(f"[GLOBAL-ARC-17] Test Mock Violation: Mock generation failed to map contract correctly.\nGenerated SQL: {sql}\nUnderlying Error: {e}")