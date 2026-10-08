# tests/test_UI_PORTAL_02_qa_hub.py
# VERSION ID: 11
import duckdb
import pytest
from pathlib import Path

from core.logic_qa_hub import QAHubExtractor
from tests.utils_mock import QAHubMockFactory

def test_UI_PORTAL_02_qa_hub_extraction_success(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [UI-PORTAL-02] QA Hub & Spoke MVC Extractor.
    Validates the strict MVC extraction of TRIPLE Geometries and semantic POI/Stops mapping.
    [DAG-ARCHITECTURE] Explicitly routes through 'role_dirs' instead of hardcoded steps.
    """
    run_name = "test_hub_run"
    run_dir = tmp_path / "data" / "runs" / run_name
    toi_name = "uccle"
    
    raw_step_dirs = QAHubMockFactory.build_qa_hub_environment(memory_db, run_dir, toi_name)
    
    # [DAG-ARCHITECTURE] Map physical mocked dirs to semantic DAG roles using alias names natively
    role_dirs = {
        "semantic_filtering": raw_step_dirs["alias_filtering"],
        "coverage_matrix": raw_step_dirs["alias_routing"],
        "accessibility_metrics": raw_step_dirs["alias_metrics"]
    }
    
    # Execute Extraction
    extractor = QAHubExtractor(memory_db)
    context = extractor.extract_hub_context(run_dir, role_dirs, toi_name, costing="pedestrian", contour=15, limit=5)
    
    assert "error" not in context, "QA Hub extraction failed unexpectedly."
    assert len(context["origins"]) == 1, "Expected exactly 1 matching origin."
    
    origin_data = context["origins"][0]
    assert origin_data["origin_h3"] == 622053393961615359, "Origin H3 mismatch."
    assert origin_data["metrics"]["places_count"] == 1, "Accessibility Metrics mismatch."
    
    assert len(origin_data["pois"]) == 1, "Expected exactly 1 semantically resolved POI."
    poi = origin_data["pois"][0]
    assert poi["name"] == "Le Pain Quotidien", "POI Semantic Name mismatch."
    
    features = origin_data["geojson"]["features"]
    assert len(features) == 3, "Expected exactly 3 GeoJSON features (Valhalla Trace, Mathematical Hull & H3 Cells)."
    layer_types = {f["properties"]["layer_type"] for f in features}
    assert "valhalla" in layer_types and "hull" in layer_types and "cells" in layer_types

def test_UI_PORTAL_02_qa_hub_missing_files(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-14] Empty State Resilience for QA Hub.
    """
    run_dir = tmp_path / "data" / "runs" / "empty_run"
    run_dir.mkdir(parents=True)
    
    role_dirs = {
        "semantic_filtering": run_dir / "alias_filtering",
        "coverage_matrix": run_dir / "alias_routing",
        "accessibility_metrics": run_dir / "alias_metrics"
    }
    
    extractor = QAHubExtractor(memory_db)
    context = extractor.extract_hub_context(run_dir, role_dirs, "uccle", costing="pedestrian", contour=15, limit=5)
    
    assert "error" in context, "Expected error key for missing files."
    assert len(context["origins"]) == 0, "Origins list should be empty on graceful abort."