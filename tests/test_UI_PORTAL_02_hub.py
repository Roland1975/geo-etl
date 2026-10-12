# tests/test_UI_PORTAL_02_hub.py
# VERSION ID: 08
import duckdb
import pytest
from pathlib import Path

from core.logic_40_qa_hub import QAHubExtractor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

def test_UI_PORTAL_02_hub_extraction(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-PORTAL-02] QA Hub & Spoke MVC Extractor.
    Validates that DuckDB correctly extracts and formats the GeoJSON and Semantic Data
    from the disparate Parquet artifacts via the EQUI-JOIN logic.
    """
    metrics_dir = tmp_path / "metrics"
    matrix_dir = tmp_path / "matrix"
    filtered_dir = tmp_path / "filtered"
    
    metrics_dir.mkdir()
    matrix_dir.mkdir()
    filtered_dir.mkdir()
    
    # 1. Mock Metrics
    contract_metrics = ParquetContractValidator.get_metrics_schema_contract()
    rows_metrics = [{
        "origin_h3": "613046197090779135::BIGINT", 
        "costing": "'pedestrian'", 
        "contour": "15",
        "accessible_places_count": "1",
        "accessible_places_ids": "['poi-1']::VARCHAR[]",
        "accessible_buildings_count": "0",
        "accessible_buildings_ids": "[]::VARCHAR[]"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_metrics", contract_metrics, rows_metrics)
    memory_db.execute(f"COPY mock_metrics TO '{metrics_dir / 'metrics_pedestrian_15m_test.parquet'}' (FORMAT PARQUET)")
    
    # 2. Mock Matrix
    contract_matrix = ParquetContractValidator.get_coverage_schema_contract(9)
    rows_matrix = [{
        "origin_h3": "613046197090779135::BIGINT", 
        "costing": "'pedestrian'", 
        "contour": "15",
        "h3_cell_res9": "613046197090779135::BIGINT",
        "geom_valhalla": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "geom_h3_hull": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_matrix", contract_matrix, rows_matrix)
    memory_db.execute(f"COPY mock_matrix TO '{matrix_dir / 'isochrones_pedestrian_15m_test.parquet'}' (FORMAT PARQUET)")
    
    # 3. Mock Filtered POI
    contract_places = ParquetContractValidator.get_master_schema_contract([8], include_siblings=True)
    rows_places = [{
        "id": "'poi-1'", 
        "geometry": "ST_GeomFromText('POINT(0.5 0.5)')",
        "misc": "{'categories': {'primary': 'cafe'}, 'names': {'primary': 'Test Cafe'}}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_places", contract_places, rows_places)
    memory_db.execute(f"COPY mock_places TO '{filtered_dir / 'places_place_test.parquet'}' (FORMAT PARQUET)")
    
    role_dirs = {
        "accessibility_metrics": metrics_dir,
        "coverage_matrix": matrix_dir,
        "semantic_filtering": filtered_dir
    }
    
    extractor = QAHubExtractor(memory_db)
    context = extractor.extract_hub_context(tmp_path, role_dirs, "test", costing="pedestrian", contour=15, limit=1)
    
    assert "error" not in context, f"QA Hub Extractor failed: {context.get('error')}"
    assert len(context["origins"]) == 1, "Failed to extract origin data."
    
    origin_data = context["origins"][0]
    # Correction de l'assertion hexadécimale (613046197090779135 == 881fa44a87fffff)
    assert origin_data["origin_h3_str"] == "881fa44a87fffff", "H3 BIGINT to String conversion failed."
    assert origin_data["metrics"]["places_count"] == 1, "Metrics extraction failed."
    
    assert len(origin_data["pois"]) == 1, "POI Semantic Extraction failed."
    assert origin_data["pois"][0]["name"] == "Test Cafe", "JSON Parsing of POI name failed."
    assert origin_data["pois"][0]["category"] == "cafe", "JSON Parsing of POI category failed."
    
    assert len(origin_data["geojson"]["features"]) >= 2, "GeoJSON reconstruction for Valhalla and Hull failed."