# tests/test_UI_QGIS_01_h3_distribution.py
# VERSION ID: TUQ01
import duckdb
import pytest
from pathlib import Path
from core.qgis_generator import QGISWorkspaceGenerator

def test_UI_QGIS_01_h3_distribution(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-01] H3 Distributed grouping.
    Ensures files are split strictly by distinct H3 spatial cells.
    """
    memory_db.execute("CREATE TEMP TABLE mock_poi AS SELECT 'p1' AS id, 'places' AS theme, 'place' AS type, [888111]::BIGINT[] AS h3_res8, {'class': 'cafe'} AS misc UNION ALL SELECT 'p2' AS id, 'places' AS theme, 'place' AS type, [888222]::BIGINT[] AS h3_res8, {'class': 'cafe'} AS misc")
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=Path("data/runs/step_4"), toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    
    count = generator.generate_workspaces("mock_poi", tmp_path)
    files = [f.name for f in tmp_path.iterdir()]
    
    assert count == 2, "[UI-QGIS-01] H3 Distribution Violation."
    assert "workspace_h3_res8_888111.qgs" in files, "[UI-QGIS-01] H3 Distribution Violation."
    assert "workspace_h3_res8_888222.qgs" in files, "[UI-QGIS-01] H3 Distribution Violation."