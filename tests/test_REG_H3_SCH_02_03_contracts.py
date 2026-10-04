# tests/test_REG_H3_SCH_02_03_contracts.py
# VERSION ID: 03
import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config, ContractMockBuilder

def test_REG_H3_SCH_02_03_contracts_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02] & [REG-H3-SCH-03] Validation of the data contracts.
    Ensures the Spatial Feature Store (Node Schema) and Coverage Matrix schemas
    are strictly enforced via the Fail-Fast mechanism.
    [GLOBAL-ARC-28] Refactored to strictly use ContractMockBuilder.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_02_03_contracts")
    
    try:
        # ---------------------------------------------------------
        # Step 3 Contract Emulation (Spatial Feature Store / Node Schema)
        # ---------------------------------------------------------
        pq_path_3 = tmp_path / "test_feature_store.parquet"
        conn.execute("INSTALL spatial; LOAD spatial;")
        
        contract_3 = ParquetContractValidator.get_node_schema_contract()
        rows_3 = [{
            "h3_index": "622053393961615359::BIGINT",
            "h3_index_str": "'622053393961615359'",
            "places_ids": "['poi_1', 'poi_2']::VARCHAR[]",
            "buildings_ids": "['bld_1']::VARCHAR[]",
            "transportation_segment_ids": "['seg_1', 'seg_2']::VARCHAR[]",
            "transportation_connector_ids": "['conn_1']::VARCHAR[]",
            "addresses_ids": "['add_1', 'add_2']::VARCHAR[]",
            "infrastructure_ids": "['infra_1']::VARCHAR[]",
            "water_ids": "['wat_1']::VARCHAR[]",
            "land_use_ids": "['land_1']::VARCHAR[]",
            "transit_stops_ids": "['stop_1']::VARCHAR[]",
            "transit_routes_ids": "['route_1']::VARCHAR[]"
        }]
        ContractMockBuilder.create_table(conn, "test_step3", contract_3, rows_3)
        conn.execute(f"COPY test_step3 TO '{pq_path_3.as_posix()}' (FORMAT PARQUET)")
        
        assert ParquetContractValidator.validate_file(conn, pq_path_3, contract_3, require_misc=False), "[REG-H3-SCH-02] Node Schema validation failed."
        
        # ---------------------------------------------------------
        # Step 4 Contract Emulation (Isochrone Flattened Macro Schema w/ Dual Geometry)
        # ---------------------------------------------------------
        pq_path_4 = tmp_path / "test_coverage_matrix.parquet"
        
        contract_4 = ParquetContractValidator.get_coverage_schema_contract(target_res=9)
        rows_4 = [{
            "origin_h3": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "15",
            "h3_cell_res9": "622053393961615359::BIGINT",
            "geom_valhalla": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))",
            "geom_h3_hull": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "test_step4", contract_4, rows_4)
        conn.execute(f"COPY test_step4 TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
        
        assert ParquetContractValidator.validate_file(conn, pq_path_4, contract_4, require_misc=False), "[REG-H3-SCH-03] Coverage Schema validation failed."
        
    finally:
        conn.close()