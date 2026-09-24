# tests/test_GLOBAL_ARC_29_udf_idempotence.py
# VERSION ID: TGA29
import duckdb
import pytest
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from tests.conftest import get_mock_config

def test_GLOBAL_ARC_29_udf_idempotence(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
    Ensures that registering the same UDF twice on the same connection does not crash the pipeline.
    """
    generator = QGISWorkspaceGenerator(memory_db, tmp_path, "test", [], [], 8)
    
    # Valid H3 cell at resolution 8
    cell_int = 613046197090779135

    try:
        # First call successfully registers the UDF
        generator._generate_h3_grid([cell_int], tmp_path / "grid1.parquet")
        
        # Second call attempts to re-register the UDF and MUST catch the NotImplementedException
        generator._generate_h3_grid([cell_int], tmp_path / "grid2.parquet")
        
    except Exception as e:
        pytest.fail(f"[GLOBAL-ARC-29] UDF Idempotence Violation. The generator crashed on consecutive calls: {e}")