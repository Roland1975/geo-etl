# tests/test_TOOL_AUDIT_05_spatial.py
# VERSION ID: TST43
import duckdb
import pytest
from pathlib import Path
from steps.step_99_spatial import audit_step_3, audit_step_4

def test_TOOL_AUDIT_05_and_GLOBAL_ARC_28_spatial_analytics(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [TOOL-AUDIT-05] Spatial Analytics Audit.
    [GLOBAL-ARC-28] Anti-Blind Mocks (using strict COPY TO instead of empty touches).
    Validates that the spatial metrics (Explosion Factor, Reach, Routing Yield)
    correctly parse the strictly defined v0.43 schemas from Parquet files.
    """
    run_name = "test_run"
    base_dir = tmp_path
    
    # Setup exact QA hierarchical directory structure
    run_dir = base_dir / "data" / "runs" / run_name
    step3_dir = run_dir / "step_3"
    step4_dir = run_dir / "step_4"
    step3_dir.mkdir(parents=True, exist_ok=True)
    step4_dir.mkdir(parents=True, exist_ok=True)
    
    # ---------------------------------------------------------
    # 1. Step 3 - Feature Store Mocking (Anti-Blind Mock)
    # ---------------------------------------------------------
    fs_file = step3_dir / "feature_store_res8_test.parquet"
    memory_db.execute(f"""
        CREATE TABLE mock_fs AS 
        SELECT 
            622053393961615359::BIGINT as h3_index,
            '622053393961615359'::VARCHAR as h3_index_str,
            ['poi_1', 'poi_2']::VARCHAR[] as places_ids,
            ['bld_1']::VARCHAR[] as buildings_ids,
            ['seg_1']::VARCHAR[] as transportation_segment_ids,
            []::VARCHAR[] as transportation_connector_ids,
            []::VARCHAR[] as addresses_ids,
            []::VARCHAR[] as infrastructure_ids,
            []::VARCHAR[] as water_ids,
            []::VARCHAR[] as land_use_ids
    """)
    # [GLOBAL-ARC-28] Strict Parquet file generation
    memory_db.execute(f"COPY mock_fs TO '{fs_file.as_posix()}' (FORMAT PARQUET)")
    
    # ---------------------------------------------------------
    # 2. Step 4 - Flattened Macro Mocking (Anti-Blind Mock)
    # ---------------------------------------------------------
    iso_file = step4_dir / "isochrones_auto_5.parquet"
    memory_db.execute(f"""
        CREATE TABLE mock_iso AS 
        SELECT 
            622053393961615359::BIGINT as origin_h3,
            'auto'::VARCHAR as costing,
            5::INTEGER as contour,
            622053393961615359::BIGINT as h3_cell_res9,
            ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))') as isochrone_geom
    """)
    # [GLOBAL-ARC-28] Strict Parquet file generation
    memory_db.execute(f"COPY mock_iso TO '{iso_file.as_posix()}' (FORMAT PARQUET)")
    
    # ---------------------------------------------------------
    # 3. Execution of QA Analytics [TOOL-AUDIT-05]
    # ---------------------------------------------------------
    res_step3 = audit_step_3(run_name, base_dir, memory_db)
    res_step4 = audit_step_4(run_name, base_dir, memory_db)
    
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