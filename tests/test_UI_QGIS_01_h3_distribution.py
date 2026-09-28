# tests/test_UI_QGIS_01_h3_distribution.py
# VERSION ID: TST43
import duckdb
import pytest
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator

def test_UI_QGIS_01_h3_distribution(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-01] H3 Distributed grouping.
    Validates that matrix files generate a unified workspace using the flattened Macro/Micro schema.
    """
    cell_hex_1 = h3.latlng_to_cell(50.8, 4.3, 9) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 9)
    cell_int_1 = int(cell_hex_1, 16)
    
    pq_path = tmp_path / "isochrones_auto_test.parquet"
    memory_db.execute(f"""
        CREATE TABLE mock_poi AS 
        SELECT 
            622053393961615359::BIGINT as origin_h3, 
            'auto' as costing, 
            5 as contour, 
            {cell_int_1}::BIGINT as h3_cell_res9,
            NULL::BIGINT as h3_cell_res10,
            ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') as isochrone_geom
    """)
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    count = generator.generate_matrix_workspaces(tmp_path)
    
    assert count == 1, "[UI-QGIS-01] Coverage Matrix workspace generation failed."
    assert (tmp_path / "workspaces" / "coverage_matrix_audit.qgs").exists(), "[UI-QGIS-01] Workspace file missing."