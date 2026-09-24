# tests/test_UI_QGIS_05_h3_grid.py
# VERSION ID: TST35
import pytest
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.engine import get_duckdb_connection
from tests.conftest import get_mock_config

def test_UI_QGIS_05_h3_grid_generation_varchar_cast(tmp_path: Path) -> None:
    """
    [UI-QGIS-05] Verifies the QGIS temporary H3 grid generation strictly casts 
    the native BIGINT to VARCHAR to prevent QGIS integer overflow UI freezes.
    Uses native h3-py generation to prevent UDF crashes from invalid integers.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_ui_05")
    
    try:
        generator = QGISWorkspaceGenerator(conn, tmp_path, "uccle", [], [], 10)
        
        # Georeferenced on Uccle, Brussels
        cell_hex_1 = h3.latlng_to_cell(50.8, 4.3, 10) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 10)
        cell_hex_2 = h3.latlng_to_cell(50.81, 4.31, 10) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.81, 4.31, 10)
        
        h3_cells = [int(cell_hex_1, 16), int(cell_hex_2, 16)]
        
        out_parquet = tmp_path / "test_grid.parquet"
        generator._generate_h3_grid(h3_cells, out_parquet)
        
        assert out_parquet.exists(), "[UI-QGIS-05] Grid parquet was not generated."
        
        res = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{out_parquet.as_posix()}')").fetchall()
        columns = {str(row[0]): str(row[1]) for row in res}
        
        assert "h3_index" in columns, "[UI-QGIS-05] 'h3_index' column is missing from the grid."
        assert columns["h3_index"] == "VARCHAR", f"[UI-QGIS-05] 'h3_index' must be CAST to VARCHAR. Found {columns['h3_index']}."
        
        data = conn.execute(f"SELECT h3_index, ST_GeometryType(geometry) FROM read_parquet('{out_parquet.as_posix()}') ORDER BY h3_index").fetchall()
        assert len(data) == 2, "[UI-QGIS-05] Missing H3 cells in the generated grid."
        assert data[0][0] == str(h3_cells[0]), "[UI-QGIS-05] Index value mismatch after VARCHAR cast."
        assert "POLYGON" in str(data[0][1]), "[UI-QGIS-05] Geometry column is not a valid POLYGON."
        
    finally:
        conn.close()