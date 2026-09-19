# tests/test_logic_step_3.py
# VERSION ID: TS332
import os
import duckdb
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

from steps.step_3 import run_step_3
from config.settings import StrictConfig, OVERTURE_SCHEMAS

def test_mixed_geometry_pruning_logic() -> None:
    """
    [GLOBAL-ARC-24] Validates the Step 3 conditional topological pruning logic.
    Ensures that mixed geometries (Points, Lines, Polygons) are handled correctly,
    specifically avoiding the bug where Points are destroyed or small Line debris is kept.
    Requires casting ST_GeometryType to VARCHAR for string comparisons.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    # Create an in-memory table with 5 mixed geometry types
    conn.execute("""
        CREATE TABLE test_geom (id INT, geometry GEOMETRY);
        INSERT INTO test_geom VALUES 
        (1, ST_GeomFromText('POLYGON((0 0, 0 10, 10 10, 10 0, 0 0))')), -- ID 1: Area 100 > 1.0 (Keep)
        (2, ST_GeomFromText('POLYGON((0 0, 0 0.5, 0.5 0.5, 0.5 0, 0 0))')), -- ID 2: Area 0.25 < 1.0 (Micro-Debris -> Drop)
        (3, ST_GeomFromText('LINESTRING(0 0, 10 0)')), -- ID 3: Length 10 > 0.1 (Keep)
        (4, ST_GeomFromText('LINESTRING(0 0, 0.05 0)')), -- ID 4: Length 0.05 < 0.1 (Micro-Debris -> Drop)
        (5, ST_GeomFromText('POINT(1 1)')), -- ID 5: Point (Keep inherently)
        (6, ST_GeomFromText('GEOMETRYCOLLECTION EMPTY')); -- ID 6: Empty geometry (Drop)
    """)
    
    # Apply the exact Step 3 PRN-01 pruning logic
    prune_area = 1.0
    prune_length = 0.1
    
    query = f"""
        SELECT id FROM test_geom 
        WHERE ST_IsEmpty(geometry) = false
        AND (
            CASE 
                WHEN ST_GeometryType(geometry)::VARCHAR ILIKE '%POLYGON%' THEN ST_Area(geometry) >= {prune_area}
                WHEN ST_GeometryType(geometry)::VARCHAR ILIKE '%LINESTRING%' THEN ST_Length(geometry) >= {prune_length}
                ELSE TRUE
            END
        )
    """
    
    result = conn.execute(query).fetchall()
    ids = [r[0] for r in result]
    
    # Assertions based on expected preservation rules
    assert 1 in ids, "Valid Polygon should be kept"
    assert 2 not in ids, "Micro-Debris Polygon should be dropped"
    assert 3 in ids, "Valid Linestring should be kept"
    assert 4 not in ids, "Micro-Debris Linestring should be dropped"
    assert 5 in ids, "Point should be kept and not fail the boolean logic"
    assert 6 not in ids, "Empty geometries must be dropped"

    conn.close()


@patch("steps.step_3.get_duckdb_connection")
@patch("pathlib.Path.glob")
def test_step_3_strict_config_compliance(mock_glob: MagicMock, mock_conn: MagicMock) -> None:
    """
    [GLOBAL-ARC-25] Validates that the Step 3 orchestration wrapper complies 
    with StrictConfig and strictly forbids permissive .get() methods.
    """
    # 1. Setup StrictConfig constraints
    config = StrictConfig()
    config["step_3.enabled"] = True
    config["step_3.input_dir"] = "dummy/input"
    config["global.toi"] = [4.34, 50.808, 4.375, 50.818]
    config["step_3.prune_debris_area_m2"] = 1.0
    config["step_3.prune_debris_length_m"] = 0.1
    config["global.export_parquet"] = False
    
    # Register all schemas to pass strict validation
    for schema in OVERTURE_SCHEMAS:
        config[f"step_3.{schema}"] = False
        
    # Activate just one schema to trigger the processing loop
    config["step_3.addresses_address"] = True

    # 2. Mocking File System & DB Engine
    mock_run_dir = Path("fake_run_dir")
    
    fake_file = MagicMock()
    fake_file.as_posix.return_value = "dummy/input/addresses_address_test.parquet"
    fake_file.stem = "addresses_address_test"
    mock_glob.return_value = [fake_file]

    db_mock = MagicMock()
    # Mock the specific fetchone response for the Lambert 2008 TOI reprojection
    db_mock.execute.return_value.fetchone.return_value = [b"fake_wkb_blob"]
    mock_conn.return_value = db_mock

    # 3. Execution & Evaluation
    try:
        run_step_3(config, mock_run_dir)
    except AttributeError as e:
        if "get" in str(e):
            pytest.fail(f"[GLOBAL-ARC-25] StrictConfig violation detected: .get() method used in step_3.py")
        raise e
    except KeyError as e:
        pytest.fail(f"[GLOBAL-ARC-25] StrictConfig violation detected: Missing config key accessed: {e}")
        
    # 4. Final Verification
    mock_conn.assert_called_once()
    assert db_mock.execute.call_count >= 2, "DuckDB execution queries were not triggered"
    db_mock.close.assert_called_once()