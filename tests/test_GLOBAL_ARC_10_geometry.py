# tests/test_GLOBAL_ARC_10_geometry.py
# VERSION ID: TGA38
import pytest
import duckdb
from typing import Type, Any, Dict, Generator

from core.logic_step_1 import Step1Processor
from core.logic_step_2 import Step2Processor
from core.logic_step_4 import Step4ValhallaProcessor

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()

def create_mock_mixed_geom_table(conn: duckdb.DuckDBPyConnection, table_name: str = "mock_mixed_geom") -> str:
    """Generates a mock table simulating spatial degradation (mixed geometric topologies)."""
    conn.execute(f"""
        CREATE OR REPLACE TEMP TABLE {table_name} AS 
        SELECT 1 AS id, ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') AS geom
        UNION ALL
        SELECT 2 AS id, ST_GeomFromText('POINT(0 0)') AS geom
        UNION ALL
        SELECT 3 AS id, ST_GeomFromText('LINESTRING(0 0, 1 1)') AS geom
    """)
    return table_name

# [GLOBAL-ARC-10] Matrix Injection: Mutualizing processors that must comply with the Geometric Contract.
# Note: Step3Processor is strictly excluded in v0.38 as the Feature Store (Node Schema)
# handles ID arrays and no longer interacts with physical geometries.
PROCESSOR_MATRIX = [
    (Step1Processor, {"toi_bbox": [0.0, 0.0, 0.0, 0.0], "h3_resolutions": [8], "segmentize_step_m": 5.0}),
    (Step2Processor, {}),
    (Step4ValhallaProcessor, {"api_url": "http://mock-valhalla", "smoothing_profiles": {}})
]

@pytest.mark.parametrize("processor_class, init_args", PROCESSOR_MATRIX)
def test_GLOBAL_ARC_10_strict_multipart_rejection(
    memory_db: duckdb.DuckDBPyConnection, 
    processor_class: Type[Any], 
    init_args: Dict[str, Any]
) -> None:
    """
    [GLOBAL-ARC-10] Geometric Data Contract.
    Validates that the processor explicitly and violently rejects non-compliant geometries.
    """
    processor = processor_class(memory_db, **init_args)
    table_name = create_mock_mixed_geom_table(memory_db)
    
    with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
        processor.enforce_strict_multipart_geometry(table_name, "geom", "MULTIPOLYGON")

@pytest.mark.parametrize("processor_class, init_args", PROCESSOR_MATRIX)
def test_GLOBAL_ARC_10_mixed_geometry_tolerance(
    memory_db: duckdb.DuckDBPyConnection, 
    processor_class: Type[Any], 
    init_args: Dict[str, Any]
) -> None:
    """
    [GLOBAL-ARC-10] Geometric Data Contract.
    Validates that when the overarching 'GEOMETRY' tolerance is expected, 
    the processor safely passes without crashing on mixed schemas.
    """
    processor = processor_class(memory_db, **init_args)
    table_name = create_mock_mixed_geom_table(memory_db)
    
    try:
        processor.enforce_strict_multipart_geometry(table_name, "geom", "GEOMETRY")
    except ValueError as e:
        pytest.fail(f"[GLOBAL-ARC-10] Contract Violation: The 'GEOMETRY' contract improperly rejected mixed geometries. Caught: {e}")