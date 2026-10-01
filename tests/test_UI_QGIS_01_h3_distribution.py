# tests/test_UI_QGIS_01_h3_distribution.py
# VERSION ID: 02
import duckdb
import pytest
import h3
from pathlib import Path
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

def test_UI_QGIS_01_h3_distribution(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-QGIS-01] H3 Distributed grouping.
    Validates that matrix files generate a unified workspace using the flattened Macro/Micro schema with dual geometries.
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly.
    """
    cell_hex_1 = h3.latlng_to_cell(50.8, 4.3, 9) if hasattr(h3, 'latlng_to_cell') else h3.geo_to_h3(50.8, 4.3, 9)
    cell_int_1 = int(cell_hex_1, 16)
    
    pq_path = tmp_path / "isochrones_auto_test.parquet"
    
    contract = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
    rows = [{
        "origin_h3": "622053393961615359::BIGINT", 
        "costing": "'auto'", 
        "contour": "5", 
        "h3_cell_res9": f"{cell_int_1}::BIGINT",
        "geom_valhalla": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "geom_h3_hull": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"
    }]
    
    ContractMockBuilder.create_table(memory_db, "mock_poi", contract, rows)
    memory_db.execute(f"COPY mock_poi TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    generator = QGISWorkspaceGenerator(memory_db, step4_dir=tmp_path, toi_name="test", costing_models=["auto"], contours=[15], h3_resolution=8)
    count = generator.generate_matrix_workspaces(tmp_path)
    
    assert count == 1, "[UI-QGIS-01] Coverage Matrix workspace generation failed."
    assert (tmp_path / "workspaces" / "coverage_matrix_audit.qgs").exists(), "[UI-QGIS-01] Workspace file missing."