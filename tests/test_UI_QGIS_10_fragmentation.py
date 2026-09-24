# tests/test_UI_QGIS_10_fragmentation.py
# VERSION ID: TST49
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.engine import get_duckdb_connection
from tests.conftest import get_mock_config

def test_UI_QGIS_10_11_fragmentation_and_routing_audit(tmp_path: Path) -> None:
    """
    [UI-QGIS-10] Fragmentation Set Cover.
    [UI-QGIS-11] Routing Set Cover.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_ui_10")
    
    try:
        cell_hex_1 = h3.latlng_to_cell(50.8, 4.3, 8) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 8)
        cell_int_1 = int(cell_hex_1, 16)
        
        pq_path_3 = tmp_path / "step_3_clipped.parquet"
        conn.execute(f"""
            CREATE TABLE mock_frag AS 
            SELECT {cell_int_1}::BIGINT as h3_index, '{cell_int_1}'::VARCHAR as h3_index_str, 'p1' as id, 't' as theme, 't' as type, ST_GeomFromText('POINT(0 0)') as clipped_geom
        """)
        conn.execute(f"COPY mock_frag TO '{pq_path_3.as_posix()}' (FORMAT PARQUET)")
        
        pq_path_4 = tmp_path / "isochrones_auto_test.parquet"
        conn.execute(f"""
            CREATE TABLE mock_rout AS 
            SELECT 'p1' as id, 't' as theme, 't' as type, 'auto' as costing, 5 as contour, {cell_int_1}::BIGINT as h3_macro, '{cell_int_1}'::VARCHAR as h3_macro_str, ST_GeomFromText('POINT(0 0)') as isochrone_geom
        """)
        conn.execute(f"COPY mock_rout TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
        
        generator = QGISWorkspaceGenerator(conn, tmp_path, "test", ["auto"], [5], 8)
        generator.generate_fragmentation_workspaces(tmp_path, "step_3")
        generator.generate_routing_workspaces(tmp_path)
        
        # Validation UI-QGIS-10 (Frag)
        assert (tmp_path / "workspaces" / "overview" / "axis_fragmentation").exists(), "[UI-QGIS-10] Fragmentation Overview missing."
        frag_files = list((tmp_path / "workspaces" / "details" / "axis_fragmentation").glob("*.qgs"))
        assert len(frag_files) > 0, "[UI-QGIS-10] Fragmentation workspaces not generated."
        
        # Validation UI-QGIS-11 (Rout)
        assert (tmp_path / "workspaces" / "overview" / "axis_routing").exists(), "[UI-QGIS-11] Routing Overview missing."
        rout_files = list((tmp_path / "workspaces" / "details" / "axis_routing").glob("*.qgs"))
        assert len(rout_files) > 0, "[UI-QGIS-11] Routing workspaces not generated."
        
        # Anti-crash check on Routing
        tree_rout = ET.parse(rout_files[0])
        root_rout = tree_rout.getroot()
        mode_grp = root_rout.find('.//layer-tree-group[@name="Auto"]')
        assert mode_grp is not None, "[UI-QGIS-11] Missing mode grouping."
        assert mode_grp.get('checked') == "Qt::Unchecked", "[UI-QGIS-04] UX Anti-Crash violation on Routing mode group."

    finally:
        conn.close()