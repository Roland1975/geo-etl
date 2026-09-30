# tests/test_REG_H3_SCH_02_03_contracts.py
# VERSION ID: TST47
import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config

def test_REG_H3_SCH_02_03_contracts_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02] & [REG-H3-SCH-03] Validation of the data contracts.
    Ensures the Spatial Feature Store (Node Schema) and Coverage Matrix schemas
    are strictly enforced via the Fail-Fast mechanism.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_02_03_contracts")
    
    try:
        # ---------------------------------------------------------
        # Step 3 Contract Emulation (Spatial Feature Store / Node Schema)
        # ---------------------------------------------------------
        pq_path_3 = tmp_path / "mock_feature_store.parquet"
        conn.execute("INSTALL spatial; LOAD spatial;")
        
        # Using DuckDB array literal syntax with the complete Node schema columns (v0.47 : Added Transit)
        conn.execute(f"""
            CREATE TABLE mock_step3 AS 
            SELECT 
                622053393961615359::BIGINT as h3_index,
                '622053393961615359'::VARCHAR as h3_index_str,
                ['poi_1', 'poi_2']::VARCHAR[] as places_ids,
                ['bld_1']::VARCHAR[] as buildings_ids,
                ['seg_1', 'seg_2']::VARCHAR[] as transportation_segment_ids,
                ['conn_1']::VARCHAR[] as transportation_connector_ids,
                ['add_1', 'add_2']::VARCHAR[] as addresses_ids,
                ['infra_1']::VARCHAR[] as infrastructure_ids,
                ['wat_1']::VARCHAR[] as water_ids,
                ['land_1']::VARCHAR[] as land_use_ids,
                ['stop_1']::VARCHAR[] as transit_stops_ids,
                ['route_1']::VARCHAR[] as transit_routes_ids
        """)
        conn.execute(f"COPY mock_step3 TO '{pq_path_3.as_posix()}' (FORMAT PARQUET)")
        
        contract_3 = ParquetContractValidator.get_node_schema_contract()
        assert ParquetContractValidator.validate_file(conn, pq_path_3, contract_3, require_misc=False), "[REG-H3-SCH-02] Node Schema validation failed."
        
        # ---------------------------------------------------------
        # Step 4 Contract Emulation (Isochrone Flattened Macro Schema)
        # ---------------------------------------------------------
        pq_path_4 = tmp_path / "mock_coverage_matrix.parquet"
        
        # Create a mock flattened structure for Target Res 9 (Macro Phase)
        conn.execute(f"""
            CREATE TABLE mock_step4 AS 
            SELECT 
                622053393961615359::BIGINT as origin_h3,
                'auto'::VARCHAR as costing,
                15::INTEGER as contour,
                622053393961615359::BIGINT as h3_cell_res9,
                ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))') as isochrone_geom
        """)
        conn.execute(f"COPY mock_step4 TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
        
        # Strictly testing the Macro contract (Target Res = 9)
        contract_4 = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
        assert ParquetContractValidator.validate_file(conn, pq_path_4, contract_4, require_misc=False), "[REG-H3-SCH-03] Coverage Schema validation failed."
        
    finally:
        conn.close()