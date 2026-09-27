# core/utils_assertions.py
# VERSION ID: UTL41
import duckdb
import logging

logger = logging.getLogger(__name__)

def enforce_strict_multipart_geometry(conn: duckdb.DuckDBPyConnection, table_name: str, geom_col: str, expected_type: str) -> None:
    """
    [GLOBAL-ARC-10] Geometric Data Contract.
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Enforces strict topological dimensions natively and drops edge artifacts.
    Shared utility extracted from multiple Logic Processors.
    """
    if expected_type.upper() == "GEOMETRY": return
    
    query = f"SELECT DISTINCT ST_GeometryType({geom_col}) FROM {table_name} WHERE {geom_col} IS NOT NULL"
    rows = conn.execute(query).fetchall()
    if not rows: return
    
    types = []
    wkb_mapping = {1: 'POINT', 2: 'LINESTRING', 3: 'POLYGON', 4: 'MULTIPOINT', 5: 'MULTILINESTRING', 6: 'MULTIPOLYGON', 7: 'GEOMETRYCOLLECTION'}
    for row in rows:
        val = row[0]
        if isinstance(val, int):
            types.append(wkb_mapping.get(val % 1000, str(val)).upper())
        elif val is not None:
            types.append(str(val).upper().replace(' Z', '').replace(' M', ''))
            
    types = list(set(types))
    if len(types) > 1 or (types and types[0] != expected_type.upper()):
        raise ValueError(f"[GLOBAL-ARC-10] Contract Violation in '{table_name}': Expected {expected_type.upper()}, found {types}.")

def verify_row_count(conn: duckdb.DuckDBPyConnection, table_name: str, expected_count: int) -> bool:
    res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
    count = res[0] if res else 0
    return count == expected_count

def verify_survival(conn: duckdb.DuckDBPyConnection, table_name: str, expected_id: str) -> bool:
    res = conn.execute(f"SELECT id FROM {table_name} WHERE id = '{expected_id}'").fetchall()
    return len(res) == 1

def verify_elimination(conn: duckdb.DuckDBPyConnection, table_name: str, unexpected_id: str) -> bool:
    res = conn.execute(f"SELECT id FROM {table_name} WHERE id = '{unexpected_id}'").fetchall()
    return len(res) == 0