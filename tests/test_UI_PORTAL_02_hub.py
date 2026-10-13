# tests/test_UI_PORTAL_02_hub.py
# VERSION ID: 12
import duckdb
from pathlib import Path

from core.logic_40_qa_hub import QAHubExtractor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder


def test_UI_PORTAL_02_hub_extraction(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-PORTAL-02] QA Hub & Spoke MVC Extractor.
    [GLOBAL-ARC-45] & [GLOBAL-ARC-47] Validates that DuckDB extracts and formats the GeoJSON and Semantic Data
    using the decoupled 25/26/27 contracts and the Flat H3 Schema (isochrone_h3_cell) without UNNEST.
    """
    metrics_dir = tmp_path / "metrics"
    raw_iso_dir = tmp_path / "isochrone_raw"
    matrix_dir = tmp_path / "matrix"
    smooth_iso_dir = tmp_path / "isochrone_smoothing"
    filtered_dir = tmp_path / "filtered"
    fs_dir = tmp_path / "feature_store"

    for d in [metrics_dir, raw_iso_dir, matrix_dir, smooth_iso_dir, filtered_dir, fs_dir]:
        d.mkdir(parents=True, exist_ok=True)

    # 1. Metrics (Flat Scalar - Alias 32)
    contract_metrics = ParquetContractValidator.get_metrics_schema_contract()
    rows_metrics = [{
        "origin_h3_res10": "613046197090779135::BIGINT",
        "costing": "'pedestrian'",
        "contour": "15",
        "accessible_places_count": "1",
        "accessible_transit_stops_count": "0",
        "accessible_buildings_count": "0"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_metrics", contract_metrics, rows_metrics)
    memory_db.execute(f"COPY mock_metrics TO '{metrics_dir / 'metrics_pedestrian_15m_test.parquet'}' (FORMAT PARQUET)")

    # 2a. Raw WKB Isochrones (Alias 25)
    contract_raw = ParquetContractValidator.get_raw_isochrone_schema_contract()
    rows_raw = [{
        "origin_h3_res10": "613046197090779135::BIGINT",
        "costing": "'pedestrian'",
        "contour": "15",
        "geom_valhalla": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "is_island": "FALSE"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_raw_iso", contract_raw, rows_raw)
    memory_db.execute(f"COPY mock_raw_iso TO '{raw_iso_dir / 'isochrones_pedestrian_15m_test.parquet'}' (FORMAT PARQUET)")

    # 2b. Flat H3 Coverage Matrix (Alias 26)
    contract_matrix = ParquetContractValidator.get_flat_h3_schema_contract()
    rows_matrix = [{
        "origin_h3_res10": "613046197090779135::BIGINT",
        "costing": "'pedestrian'",
        "contour": "15",
        "isochrone_h3_cell": "613046197090779135::BIGINT",
        "parent_h3_res9": "999::BIGINT"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_matrix", contract_matrix, rows_matrix)
    memory_db.execute(f"COPY mock_matrix TO '{matrix_dir / 'isochrones_pedestrian_15m_test.parquet'}' (FORMAT PARQUET)")

    # 2c. Smooth Hulls (Alias 27)
    contract_smooth = ParquetContractValidator.get_smooth_hull_schema_contract()
    rows_smooth = [{
        "origin_h3_res10": "613046197090779135::BIGINT",
        "costing": "'pedestrian'",
        "contour": "15",
        "geom_h3_hull": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_smooth_iso", contract_smooth, rows_smooth)
    memory_db.execute(f"COPY mock_smooth_iso TO '{smooth_iso_dir / 'isochrones_pedestrian_15m_test.parquet'}' (FORMAT PARQUET)")

    # 3. Feature Store (Vertical/Flat - Alias 20)
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    rows_fs = [{
        "h3_index": "613046197090779135::BIGINT",
        "entity_id": "'poi-1'",
        "theme": "'places'",
        "type": "'place'"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_fs", contract_fs, rows_fs)
    memory_db.execute(f"COPY mock_fs TO '{fs_dir / 'feature_store_res10_test.parquet'}' (FORMAT PARQUET)")

    # 4. Filtered Places (Alias 15)
    contract_places = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    rows_places = [{
        "id": "'poi-1'",
        "geometry": "ST_GeomFromText('POINT(0.5 0.5)')",
        "misc": "{'categories': {'primary': 'cafe'}, 'names': {'primary': 'Test Cafe'}}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_places", contract_places, rows_places)
    memory_db.execute(f"COPY mock_places TO '{filtered_dir / 'places_place_test.parquet'}' (FORMAT PARQUET)")

    role_dirs = {
        "accessibility_metrics": metrics_dir,
        "isochrone_raw": raw_iso_dir,
        "coverage_matrix": matrix_dir,
        "isochrone_smoothing": smooth_iso_dir,
        "semantic_filtering": filtered_dir,
        "spatial_feature_store": fs_dir
    }

    extractor = QAHubExtractor(memory_db)
    context = extractor.extract_hub_context(tmp_path, role_dirs, "test", costing="pedestrian", contour=15, limit=1)

    assert "error" not in context, f"QA Hub Extractor failed: {context.get('error')}"
    assert len(context["origins"]) == 1, "Failed to extract origin data."

    origin_data = context["origins"][0]
    assert origin_data["origin_h3_str"] == "881fa44a87fffff", "H3 BIGINT to String conversion failed."
    assert origin_data["metrics"]["places_count"] == 1, "Metrics extraction failed."
    assert len(origin_data["geojson"]["features"]) == 3, "Triple Geometry (Valhalla, Hull, Cells) should have 3 features."

    assert len(origin_data["pois"]) == 1, "POI Semantic Extraction failed."
    assert origin_data["pois"][0]["name"] == "Test Cafe", "JSON Parsing of POI name failed."
    assert origin_data["pois"][0]["category"] == "cafe", "JSON Parsing of POI category failed."

    # [GLOBAL-ARC-14] Verify graceful degradation when Alias 27 (isochrone_smoothing) is disabled/absent
    role_dirs_no_smooth = {k: v for k, v in role_dirs.items() if k != "isochrone_smoothing"}
    context_degraded = extractor.extract_hub_context(
        tmp_path, role_dirs_no_smooth, "test", costing="pedestrian", contour=15, limit=1
    )
    assert "error" not in context_degraded
    assert len(context_degraded["origins"][0]["geojson"]["features"]) == 2, (
        "[GLOBAL-ARC-14] When Alias 27 is disabled, QA Hub must gracefully degrade to Dual Geometry (Valhalla + Cells)."
    )