# tests/test_REG_H3_SCH_02_03_contracts.py
# VERSION ID: TST48
import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config

def test_REG_H3_SCH_02_03_contracts_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02] & [REG-H3-SCH-03] Validation of the new data contracts for Step 3 & 4.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_02_03")
    
    try:
        # Step 3 Contract Emulation
        pq_path_3 = tmp_path / "mock_clipped.parquet"
        conn.execute("INSTALL spatial; LOAD spatial;")
        conn.execute(f"""
            CREATE TABLE mock_step3 AS 
            SELECT 
                622053393961615359::BIGINT as h3_index,
                '622053393961615359'::VARCHAR as h3_index_str,
                'uuid-3'::VARCHAR as id,
                'places'::VARCHAR as theme,
                'place'::VARCHAR as type,
                ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))') as clipped_geom
        """)
        conn.execute(f"COPY mock_step3 TO '{pq_path_3.as_posix()}' (FORMAT PARQUET)")
        
        contract_3 = ParquetContractValidator.get_clipped_schema_contract()
        assert ParquetContractValidator.validate_file(conn, pq_path_3, contract_3, require_misc=False)
        
        # Step 4 Contract Emulation
        pq_path_4 = tmp_path / "mock_routing.parquet"
        conn.execute(f"""
            CREATE TABLE mock_step4 AS 
            SELECT 
                'uuid-4'::VARCHAR as id,
                'places'::VARCHAR as theme,
                'place'::VARCHAR as type,
                'auto'::VARCHAR as costing,
                15::INTEGER as contour,
                622053393961615359::BIGINT as h3_macro,
                '622053393961615359'::VARCHAR as h3_macro_str,
                ST_GeomFromText('POLYGON((4.3 50.8, 4.3 50.81, 4.31 50.81, 4.3 50.8))') as isochrone_geom
        """)
        conn.execute(f"COPY mock_step4 TO '{pq_path_4.as_posix()}' (FORMAT PARQUET)")
        
        contract_4 = ParquetContractValidator.get_routing_schema_contract()
        assert ParquetContractValidator.validate_file(conn, pq_path_4, contract_4, require_misc=False)
        
    finally:
        conn.close()