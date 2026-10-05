# tests/test_UI_PORTAL_02_qa_hub.py
# VERSION ID: 08
import duckdb
import pytest
from pathlib import Path

from core.logic_step_99_hub import QAHubExtractor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder

def test_UI_PORTAL_02_qa_hub_extraction_success(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-PORTAL-02] QA Hub & Spoke MVC Extractor.
    Validates the strict MVC extraction of TRIPLE Geometries and semantic POI/Stops mapping.
    Ensures robust JSON parsing of STRUCTs and extraction of WGS84 lon/lat for UX Symbiosis (flyTo).
    [GLOBAL-ARC-28] Uses ContractMockBuilder strictly to simulate Step 2, 4, and 5 Parquets.
    """
    run_name = "test_hub_run"
    run_dir = tmp_path / "data" / "runs" / run_name
    toi_name = "uccle"
    
    step2_dir = run_dir / "step_2"
    step4_dir = run_dir / "step_4"
    step5_dir = run_dir / "step_5"
    step2_dir.mkdir(parents=True)
    step4_dir.mkdir(parents=True)
    step5_dir.mkdir(parents=True)
    
    step_dirs = {
        "step_2": step2_dir,
        "step_4": step4_dir,
        "step_5": step5_dir
    }
    
    # Mock Step 5: Metrics (Baseline Accessibility)
    pq_path_5 = step5_dir / f"metrics_pedestrian_15m_{toi_name}.parquet"
    contract_5 = ParquetContractValidator.get_metrics_schema_contract()
    rows_5 = [{
        "origin_h3": "622053393961615359::BIGINT",
        "costing": "'pedestrian'",
        "contour": "15",
        "accessible_places_count": "1",
        "accessible_transit_stops_count": "1",
        "accessible_buildings_count": "5",
        "accessible_places_ids": "['poi_hub_1']::VARCHAR[]",
        "accessible_transit_stops_ids": "['stop_hub_1']::VARCHAR[]"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_step5", contract_5, rows_5)
    memory_db.execute(f"COPY mock_step5 TO '{pq_path_5.as_posix()}' (FORMAT PARQUET)")
    
    # Mock Step 4: Isochrones (Triple Geometry extraction context)
    pq_path_4 = step4_dir / f"isochrones_pedestrian_15m_{toi_name}.parquet"
    contract_4 = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
    rows_4 = [{
        "origin_h3": "622053393961615359::BIGINT",
        "costing": "'pedestrian'",
        "contour": "15",
        "h3_cell_res9": "622053393961615359::BIGINT",
        "geom_valhalla": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
        "geom_h3_hull": "ST_GeomFromText('POLYGON((649000 665000, 649050 665050, 649050 665000, 649000 665000))')",
        "is_island": "FALSE"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_step4", contract_4, rows_4)
    memory_db.execute(f"COPY mock_step4 TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
    
    # Mock Step 2: Places (Semantic Metadata)
    pq_path_2 = step2_dir / f"places_place_{toi_name}.parquet"
    contract_2 = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=True)
    rows_2 = [{
        "id": "'poi_hub_1'",
        "theme": "'places'",
        "type": "'place'",
        "geometry": "ST_GeomFromText('POINT(649010 665010)')",
        # Using Native STRUCT mock (DuckDB will parse this into JSON via CAST(to_json(misc) AS VARCHAR))
        "misc": "{'categories': {'primary': 'bakery'}, 'names': {'primary': 'Le Pain Quotidien'}}",
    }]
    ContractMockBuilder.create_table(memory_db, "mock_step2_places", contract_2, rows_2)
    memory_db.execute(f"COPY mock_step2_places TO '{pq_path_2.as_posix()}' (FORMAT PARQUET)")

    # Mock Step 2: Transit (Semantic Metadata)
    pq_path_2_transit = step2_dir / f"transit_stop_{toi_name}.parquet"
    contract_2_transit = ParquetContractValidator.get_master_schema_contract([8, 9, 10], include_siblings=True)
    rows_2_transit = [{
        "id": "'stop_hub_1'",
        "theme": "'transit'",
        "type": "'stop'",
        "geometry": "ST_GeomFromText('POINT(649020 665020)')",
        # Using Native STRUCT mock
        "misc": "{'operator': 'STIB', 'name': 'Gare Centrale'}",
    }]
    ContractMockBuilder.create_table(memory_db, "mock_step2_transit", contract_2_transit, rows_2_transit)
    memory_db.execute(f"COPY mock_step2_transit TO '{pq_path_2_transit.as_posix()}' (FORMAT PARQUET)")
    
    # Execute Extraction
    extractor = QAHubExtractor(memory_db)
    context = extractor.extract_hub_context(run_dir, step_dirs, toi_name, costing="pedestrian", contour=15, limit=5)
    
    # 1. Base Output Integrity Assertions
    assert "error" not in context, "QA Hub extraction failed unexpectedly."
    assert len(context["origins"]) == 1, "Expected exactly 1 matching origin."
    
    origin_data = context["origins"][0]
    assert origin_data["origin_h3"] == 622053393961615359, "Origin H3 mismatch."
    assert origin_data["metrics"]["places_count"] == 1, "Accessibility Metrics mismatch."
    assert origin_data["metrics"]["transit_count"] == 1, "Accessibility Metrics mismatch."
    assert origin_data["metrics"]["buildings_count"] == 5, "Accessibility Metrics mismatch."
    
    # 2. Semantic POI Extraction Validation (Step 2 JOIN) using NATIVE DuckDB JSON translation
    assert len(origin_data["pois"]) == 1, "Expected exactly 1 semantically resolved POI."
    poi = origin_data["pois"][0]
    assert poi["name"] == "Le Pain Quotidien", "POI Semantic Name mismatch."
    assert poi["category"] == "bakery", "POI Semantic Category mismatch."
    assert "lon" in poi and "lat" in poi, "UX Symbiosis Violation: Missing geographic coordinates for MapLibre flyTo."
    assert poi["lon"] < 180 and poi["lat"] < 90, "UX Symbiosis Violation: Coordinates not properly reprojected to WGS84."

    assert len(origin_data["stops"]) == 1, "Expected exactly 1 semantically resolved Transit Stop."
    stop = origin_data["stops"][0]
    assert stop["name"] == "Gare Centrale", "Stop Name mismatch."
    assert stop["category"] == "STIB", "Stop Operator mismatch."
    assert "lon" in stop and "lat" in stop, "UX Symbiosis Violation: Missing geographic coordinates for Transit Stops."
    
    # 3. GeoJSON TRIPLE Geometry Validation & WGS84 Reprojection
    features = origin_data["geojson"]["features"]
    assert len(features) == 3, "Expected exactly 3 GeoJSON features (Valhalla Trace, Mathematical Hull & H3 Cells)."
    
    layer_types = {f["properties"]["layer_type"] for f in features}
    assert "valhalla" in layer_types and "hull" in layer_types and "cells" in layer_types, "Missing Triple Geometry layers in GeoJSON output."
    
    # Check if native ST_Transform successfully converted EPSG:3812 (Lambert 2008 > 600000) to WGS84 (lon < 180)
    coords = features[0]["geometry"]["coordinates"][0][0]
    assert coords[0] < 180, "Coordinates were not correctly reprojected to WGS84 natively."
    assert coords[1] < 90, "Coordinates were not correctly reprojected to WGS84 natively."

def test_UI_PORTAL_02_qa_hub_missing_files(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience for QA Hub.
    """
    run_dir = tmp_path / "data" / "runs" / "empty_run"
    run_dir.mkdir(parents=True)
    
    step_dirs = {
        "step_2": run_dir / "step_2",
        "step_4": run_dir / "step_4",
        "step_5": run_dir / "step_5"
    }
    
    extractor = QAHubExtractor(memory_db)
    context = extractor.extract_hub_context(run_dir, step_dirs, "uccle", costing="pedestrian", contour=15, limit=5)
    
    assert "error" in context, "Expected error key for missing files."
    assert len(context["origins"]) == 0, "Origins list should be empty on graceful abort."