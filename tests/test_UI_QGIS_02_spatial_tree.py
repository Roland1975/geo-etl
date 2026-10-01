# tests/test_UI_QGIS_02_spatial_tree.py
# VERSION ID: 02
import duckdb
import pytest
import xml.etree.ElementTree as ET
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

def test_UI_QGIS_02_spatial_tree(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-02] Spatial Tree mapping (Matrix).
    Ensures XML folders are grouped correctly for Coverage Matrix flat visualization.
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    cell_hex = h3.latlng_to_cell(50.8, 4.3, 9) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 9)
    cell_int = int(cell_hex, 16)

    pq_path = tmp_path / "isochrones_auto_test.parquet"
    
    contract = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
    rows = [{
        "origin_h3": "622053393961615359::BIGINT", 
        "costing": "'auto'", 
        "contour": "15", 
        "h3_cell_res9": f"{cell_int}::BIGINT",
        "geom_valhalla": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "geom_h3_hull": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_poi", contract, rows)
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    generator.generate_matrix_workspaces(tmp_path)
    
    qgs_file = tmp_path / "workspaces" / "coverage_matrix_audit.qgs"
    tree = ET.parse(qgs_file)
    root = tree.getroot()
    
    matrix_group = root.find('.//layer-tree-group[@name="Coverage Matrix Audit (Sample 10 Origins)"]')
    assert matrix_group is not None, "[UI-QGIS-02] Spatial Tree Violation. Matrix group missing."
    
    core_layer = matrix_group.find('.//layer-tree-layer[@name="Coverage Cells"]')
    assert core_layer is not None, "[UI-QGIS-02] Spatial Tree Violation. Core layer missing."