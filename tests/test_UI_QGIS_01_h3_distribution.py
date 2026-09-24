# tests/test_UI_QGIS_01_h3_distribution.py
# VERSION ID: TUQ36
import duckdb
import pytest
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator

def test_UI_QGIS_01_h3_distribution(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-01] H3 Distributed grouping.
    Ensures files are split strictly by distinct H3 spatial cells via Set Cover macro distribution.
    """
    cell_hex_1 = h3.latlng_to_cell(50.8, 4.3, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 8)
    cell_hex_2 = h3.latlng_to_cell(48.8, 2.3, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(48.8, 2.3, 8)
    
    cell_int_1 = int(cell_hex_1, 16)
    cell_int_2 = int(cell_hex_2, 16)
    
    pq_path = tmp_path / "isochrones_auto_test.parquet"
    memory_db.execute(f"""
        CREATE TABLE mock_poi AS 
        SELECT 'p1' AS id, 'places' AS theme, 'place' AS type, 'auto' AS costing, 15 AS contour, {cell_int_1}::BIGINT AS h3_macro, '{cell_int_1}' AS h3_macro_str, ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') AS isochrone_geom
        UNION ALL 
        SELECT 'p2' AS id, 'places' AS theme, 'place' AS type, 'auto' AS costing, 15 AS contour, {cell_int_2}::BIGINT AS h3_macro, '{cell_int_2}' AS h3_macro_str, ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') AS isochrone_geom
    """)
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    count = generator.generate_routing_workspaces(tmp_path)
    
    assert count == 4, "[UI-QGIS-01] Routing workspaces failed to generate distinct distributed Set Cover files."
    
    details_dir = tmp_path / "workspaces" / "details" / "axis_routing"
    files = [f.name for f in details_dir.glob("*.qgs")]
    assert len(files) == 2, "[UI-QGIS-01] H3 Distribution Violation. Correct distribution into files failed."
    assert f"routing_{cell_int_1}.qgs" in files
    assert f"routing_{cell_int_2}.qgs" in files