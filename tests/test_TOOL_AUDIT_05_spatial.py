# tests/test_TOOL_AUDIT_05_spatial.py
# VERSION ID: 07

import duckdb
import pytest
import yaml
from pathlib import Path
from steps.utils_audit import generate_spatial_audit_s3, generate_spatial_audit_s4
from steps.step_99_spatial import load_spatial_audit_yaml, run_spatial_analytics_audit
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_TOOL_AUDIT_05_and_GLOBAL_ARC_28_spatial_analytics(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-05] Spatial Analytics Audit.
    [GLOBAL-ARC-28] SSOT-Driven Mocks (Anti-Blind Mocks).
    Validates that the spatial metrics (Explosion Factor, Reach, Routing Yield)
    correctly parse the strictly defined schemas (including Dual Geometries) from Parquet files.
    """
    run_name = "test_run"
    base_dir = tmp_path
    
    run_dir = base_dir / "data" / "runs" / run_name
    step3_dir = run_dir / "step_3"
    step4_dir = run_dir / "step_4"
    step3_dir.mkdir(parents=True, exist_ok=True)
    step4_dir.mkdir(parents=True, exist_ok=True)
    
    fs_file = step3_dir / "feature_store_res8_test.parquet"
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    rows_fs = [{
        "h3_index": "622053393961615359::BIGINT",
        "places_ids": "['poi_1', 'poi_2']::VARCHAR[]",
        "buildings_ids": "['bld_1']::VARCHAR[]",
        "transportation_segment_ids": "['seg_1']::VARCHAR[]"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_fs", contract_fs, rows_fs)
    memory_db.execute(f"COPY mock_fs TO '{fs_file.as_posix()}' (FORMAT PARQUET)")
    
    iso_file = step4_dir / "isochrones_auto_5.parquet"
    contract_iso = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
    rows_iso = [{
        "origin_h3": "622053393961615359::BIGINT",
        "costing": "'auto'",
        "contour": "5",
        "h3_cell_res9": "622053393961615359::BIGINT",
        "geom_valhalla": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "geom_h3_hull": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')",
        "is_island": "FALSE"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_iso", contract_iso, rows_iso)
    memory_db.execute(f"COPY mock_iso TO '{iso_file.as_posix()}' (FORMAT PARQUET)")
    
    res_step3 = generate_spatial_audit_s3(memory_db, [fs_file])
    res_step4 = generate_spatial_audit_s4(memory_db, [iso_file])
    
    assert fs_file.name in res_step3, "[TOOL-AUDIT-05] Failed to audit Step 3 file."
    s3_metrics = res_step3[fs_file.name]
    assert s3_metrics["total_fragments"] == 1, "Expected exactly 1 H3 cell fragment."
    assert s3_metrics["unique_ids"] == 4, "Expected exactly 4 unique IDs (2 POIs, 1 Bld, 1 Seg)."
    assert s3_metrics["explosion_factor"] > 0, "Explosion factor should be mathematically computed."
    assert s3_metrics["multi_compliant"] is True, "Node schema does not use geometry natively, so it defaults to True."
    
    assert "matrix" in res_step4, "[TOOL-AUDIT-05] Missing matrix dictionary in Step 4 audit."
    assert len(res_step4["matrix"]) == 1, "Expected 1 row in the routing matrix."
    s4_matrix = res_step4["matrix"][0]
    assert s4_matrix["costing"] == "auto", "Routing costing mismatch."
    assert s4_matrix["contour"] == 5, "Routing contour mismatch."
    assert s4_matrix["iso_count"] == 1, "Routing isochrone count mismatch."
    assert s4_matrix["invalid_count"] == 0, "Polygon geometry should be recognized as valid."

def test_TOOL_AUDIT_05_mvc_controller_resilience(tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-05] Spatial Analytics MVC Controller.
    Validates the MVC Controller purely from static YAMLs without DuckDB.
    Ensures [GLOBAL-ARC-14] Empty State Resilience: missing YAMLs return empty dicts
    and bypass HTML generation gracefully without crashing.
    """
    run_name = "test_mvc_run"
    base_dir = tmp_path
    run_dir = base_dir / "data" / "runs" / run_name
    step99_dir = run_dir / "step_99"
    step99_dir.mkdir(parents=True, exist_ok=True)
    
    step_dirs = {
        "step_3": run_dir / "step_3",
        "step_4": run_dir / "step_4",
        "step_5": run_dir / "step_5"
    }
    for d in step_dirs.values():
        d.mkdir(parents=True, exist_ok=True)
        
    # 1. Test Empty State (No YAMLs present)
    data_s3 = load_spatial_audit_yaml(step_dirs, "3")
    assert data_s3 == {}, "Empty state violation: Missing YAML should return an empty dictionary."
    
    # Calling the controller on an empty state
    run_spatial_analytics_audit(run_name, base_dir, step_dirs)
    out_html = step99_dir / f"spatial_audit_analytics_{run_name}.html"
    assert not out_html.exists(), "HTML should not be generated if all YAML audits are missing."
    
    # 2. Test Populated State
    mock_s3_data = {"test_file.parquet": {"total_fragments": 10}}
    with open(step_dirs["step_3"] / "audit_step_3.yaml", "w", encoding="utf-8") as f:
        yaml.dump(mock_s3_data, f)
        
    data_s3_loaded = load_spatial_audit_yaml(step_dirs, "3")
    assert "test_file.parquet" in data_s3_loaded, "YAML data not properly loaded."
    
    # Create a mock template directory to bypass Jinja2 FileSystemLoader error
    tpl_dir = base_dir / "steps" / "templates"
    tpl_dir.mkdir(parents=True, exist_ok=True)
    (tpl_dir / "spatial_dashboard.html.j2").write_text("Mock Dashboard", encoding="utf-8")
    
    run_spatial_analytics_audit(run_name, base_dir, step_dirs)
    assert out_html.exists(), "HTML dashboard was not generated despite valid YAML data."
    assert out_html.read_text(encoding="utf-8") == "Mock Dashboard", "HTML content mismatch."