# tests/test_TOOL_AUDIT_05_spatial.py
# VERSION ID: 04
import duckdb
import pytest
from pathlib import Path
from steps.step_99_spatial import audit_step_3, audit_step_4
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_TOOL_AUDIT_05_and_GLOBAL_ARC_28_spatial_analytics(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-05] Spatial Analytics Audit.
    [GLOBAL-ARC-28] SSOT-Driven Mocks (Anti-Blind Mocks).
    Validates that the spatial metrics (Explosion Factor, Reach, Routing Yield)
    correctly parse the strictly defined v0.54 schemas (including Dual Geometries) from Parquet files.
    """
    run_name = "test_run"
    base_dir = tmp_path
    
    # Setup exact QA hierarchical directory structure
    run_dir = base_dir / "data" / "runs" / run_name
    step3_dir = run_dir / "step_3"
    step4_dir = run_dir / "step_4"
    step3_dir.mkdir(parents=True, exist_ok=True)
    step4_dir.mkdir(parents=True, exist_ok=True)
    
    # Ensure fallbacks dictionary is wired
    step_dirs = {
        "step_3": step3_dir,
        "step_4": step4_dir,
        "step_5": step4_dir
    }
    
    # ---------------------------------------------------------
    # 1. Step 3 - Feature Store Mocking (SSOT-Driven)
    # ---------------------------------------------------------
    fs_file = step3_dir / "feature_store_res8_test.parquet"
    contract_fs = ParquetContractValidator.get_node_schema_contract()
    rows_fs = [{
        "h3_index": "622053393961615359::BIGINT",
        "h3_index_str": "'622053393961615359'",
        "places_ids": "['poi_1', 'poi_2']::VARCHAR[]",
        "buildings_ids": "['bld_1']::VARCHAR[]",
        "transportation_segment_ids": "['seg_1']::VARCHAR[]"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_fs", contract_fs, rows_fs)
    memory_db.execute(f"COPY mock_fs TO '{fs_file.as_posix()}' (FORMAT PARQUET)")
    
    # ---------------------------------------------------------
    # 2. Step 4 - Flattened Macro Mocking with Dual Geometry (SSOT-Driven)
    # ---------------------------------------------------------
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
    
    # ---------------------------------------------------------
    # 3. Execution of QA Analytics [TOOL-AUDIT-05]
    # ---------------------------------------------------------
    res_step3 = audit_step_3(run_name, base_dir, memory_db, step_dirs)
    res_step4 = audit_step_4(run_name, base_dir, memory_db, step_dirs)
    
    # ---------------------------------------------------------
    # 4. Assertions
    # ---------------------------------------------------------
    
    # Step 3 Assertions
    assert fs_file.name in res_step3, "[TOOL-AUDIT-05] Failed to audit Step 3 file."
    s3_metrics = res_step3[fs_file.name]
    assert s3_metrics["total_fragments"] == 1, "Expected exactly 1 H3 cell fragment."
    assert s3_metrics["unique_ids"] == 4, "Expected exactly 4 unique IDs (2 POIs, 1 Bld, 1 Seg)."
    assert s3_metrics["explosion_factor"] > 0, "Explosion factor should be mathematically computed."
    assert s3_metrics["multi_compliant"] is True, "Node schema does not use geometry natively, so it defaults to True."
    
    # Step 4 Assertions
    assert "matrix" in res_step4, "[TOOL-AUDIT-05] Missing matrix dictionary in Step 4 audit."
    assert len(res_step4["matrix"]) == 1, "Expected 1 row in the routing matrix."
    s4_matrix = res_step4["matrix"][0]
    assert s4_matrix["costing"] == "auto", "Routing costing mismatch."
    assert s4_matrix["contour"] == 5, "Routing contour mismatch."
    assert s4_matrix["iso_count"] == 1, "Routing isochrone count mismatch."
    assert s4_matrix["invalid_count"] == 0, "Polygon geometry should be recognized as valid."