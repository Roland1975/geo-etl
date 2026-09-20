# tests/test_REG_GEO_PRN_01_pruning.py
# VERSION ID: TRP01
import duckdb
import pytest

def test_REG_GEO_PRN_01_pruning_logic(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-GEO-PRN-01] Micro-Debris Pruning.
    Ensures that mixed geometries are evaluated dynamically without BinderExceptions.
    """
    memory_db.execute("""
        CREATE TABLE test_prune (id INT, geometry GEOMETRY);
        INSERT INTO test_prune VALUES 
        (1, ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')),
        (2, ST_GeomFromText('POLYGON((0 0, 0 0.5, 0.5 0.5, 0.5 0, 0 0))')),
        (3, ST_GeomFromText('LINESTRING(0 0, 10 0)')),
        (4, ST_GeomFromText('LINESTRING(0 0, 0.05 0)')),
        (5, ST_GeomFromText('POINT(1 1)')),
        (6, ST_GeomFromText('GEOMETRYCOLLECTION EMPTY'));
    """)
    
    query = """
        SELECT id FROM test_prune 
        WHERE ST_IsEmpty(geometry) = false
        AND (
            CASE 
                WHEN ST_GeometryType(geometry)::VARCHAR ILIKE '%POLYGON%' THEN ST_Area(geometry) >= 1.0
                WHEN ST_GeometryType(geometry)::VARCHAR ILIKE '%LINESTRING%' THEN ST_Length(geometry) >= 0.1
                ELSE TRUE
            END
        )
    """
    ids = [r[0] for r in memory_db.execute(query).fetchall()]
    
    assert 1 in ids and 3 in ids and 5 in ids, "[REG-GEO-PRN-01] Valid geometries dropped."
    assert 2 not in ids and 4 not in ids and 6 not in ids, "[REG-GEO-PRN-01] Micro-debris preserved."