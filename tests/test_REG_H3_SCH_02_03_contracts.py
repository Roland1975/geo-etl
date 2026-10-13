# tests/test_REG_H3_SCH_02_03_contracts.py
# VERSION ID: 08
import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder
from tests.conftest import get_mock_config

def test_REG_H3_SCH_02_03_contracts_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02] & [REG-H3-SCH-03] Validation of the data contracts.
    Ensures the Spatial Feature Store (Flat Relational Node Schema), Coverage Matrix schemas,
    and Origins schemas are strictly enforced via Fail-Fast mechanism.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_02_03_contracts")
    
    try:
        # ---------------------------------------------------------
        # Step 3 Contract Emulation (Feature Store Vertical Flat) [GLOBAL-ARC-45]
        # ---------------------------------------------------------
        pq_path_3 = tmp_path / "test_feature_store.parquet"
        conn.execute("INSTALL spatial; LOAD spatial;")
        
        contract_3 = ParquetContractValidator.get_node_schema_contract()
        rows_3 = [{
            "h3_index": "622053393961615359::BIGINT",
            "entity_id": "'poi_1'",
            "theme": "'places'",
            "type": "'place'"
        }]
        ContractMockBuilder.create_table(conn, "test_step3", contract_3, rows_3)
        conn.execute(f"COPY test_step3 TO '{pq_path_3.as_posix()}' (FORMAT PARQUET)")
        
        assert ParquetContractValidator.validate_file(conn, pq_path_3, contract_3, require_misc=False), "[REG-H3-SCH-02] Node Schema validation failed."
        
        # ---------------------------------------------------------
        # Step 4 Contract Emulation (Isochrone Flattened Macro Schema)
        # ---------------------------------------------------------
        pq_path_4 = tmp_path / "test_coverage_matrix.parquet"
        contract_4 = ParquetContractValidator.get_coverage_schema_contract(target_res=10)
        rows_4 = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "costing": "'auto'",
            "contour": "15",
            "h3_cell_res10": "622053393961615359::BIGINT",
            "parent_h3_res9": "622053393961615359::BIGINT",
            "geom_valhalla": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))",
            "geom_h3_hull": "ST_Multi(ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))'))",
            "is_island": "FALSE"
        }]
        ContractMockBuilder.create_table(conn, "test_step4", contract_4, rows_4)
        conn.execute(f"COPY test_step4 TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_4, contract_4, require_misc=False), "[REG-H3-SCH-03] Coverage Schema validation failed."

        # ---------------------------------------------------------
        # Alias 22 Emulation (Routing Origins)
        # ---------------------------------------------------------
        pq_path_22 = tmp_path / "test_routing_origins.parquet"
        contract_22 = ParquetContractValidator._get_contract("exec_22_build_isochrone_origins")
        rows_22 = [{
            "origin_h3_res10": "622053393961615359::BIGINT",
            "centroid_h3_res15": "622053393961615359::BIGINT",
            "infra_types": "['residential', 'bus']::VARCHAR[]"
        }]
        ContractMockBuilder.create_table(conn, "test_alias22", contract_22, rows_22)
        conn.execute(f"COPY test_alias22 TO '{pq_path_22.as_posix()}' (FORMAT PARQUET)")
        assert ParquetContractValidator.validate_file(conn, pq_path_22, contract_22, require_misc=False), "Routing Origins validation failed."
        
    finally:
        conn.close()