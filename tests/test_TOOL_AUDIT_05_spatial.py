# tests/test_TOOL_AUDIT_05_spatial.py
# VERSION ID: 08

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
    Validates that the spatial metrics parse correctly.
    """
    run_name = "test_run"
    base_dir = tmp_path
    
    run_dir = base_dir / "data" / "runs" / run_name
    step3_dir = run_dir / "alias_fs"
    step4_dir = run_dir / "alias_iso"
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
    
    assert fs_file.name in res_step3, "[TOOL-AUDIT-05] Failed to audit Feature Store file."
    assert "matrix" in res_step4, "[TOOL-AUDIT-05] Missing matrix dictionary in Coverage Matrix audit."

def test_TOOL_AUDIT_05_mvc_controller_resilience(tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-05] Spatial Analytics MVC Controller.
    [DAG-ARCHITECTURE] Validates dynamic scanning based on role_dirs.
    """
    run_name = "test_mvc_run"
    base_dir = tmp_path
    run_dir = base_dir / "data" / "runs" / run_name
    out_dir = run_dir / "alias_qa"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    role_dirs = {
        "spatial_feature_store": run_dir / "alias_fs",
        "coverage_matrix": run_dir / "alias_iso",
        "accessibility_metrics": run_dir / "alias_metrics"
    }
    for d in role_dirs.values():
        d.mkdir(parents=True, exist_ok=True)
        
    data_s3 = load_spatial_audit_yaml(role_dirs, "spatial_feature_store")
    assert data_s3 == {}, "Empty state violation: Missing YAML should return an empty dictionary."
    
    run_spatial_analytics_audit(run_name, base_dir, role_dirs, out_dir)
    out_html = out_dir / f"spatial_audit_analytics_{run_name}.html"
    assert not out_html.exists(), "HTML should not be generated if all YAML audits are missing."
    
    mock_s3_data = {"test_file.parquet": {"total_fragments": 10}}
    with open(role_dirs["spatial_feature_store"] / "audit_alias_fs.yaml", "w", encoding="utf-8") as f:
        yaml.dump(mock_s3_data, f)
        
    data_s3_loaded = load_spatial_audit_yaml(role_dirs, "spatial_feature_store")
    assert "test_file.parquet" in data_s3_loaded, "YAML data not properly loaded."
    
    tpl_dir = base_dir / "steps" / "templates"
    tpl_dir.mkdir(parents=True, exist_ok=True)
    (tpl_dir / "spatial_dashboard.html.j2").write_text("Mock Dashboard", encoding="utf-8")
    
    run_spatial_analytics_audit(run_name, base_dir, role_dirs, out_dir)
    assert out_html.exists(), "HTML dashboard was not generated despite valid YAML data."
    assert out_html.read_text(encoding="utf-8") == "Mock Dashboard", "HTML content mismatch."