# tests/test_REG_H3_SCH_01_parquet_contracts.py
# VERSION ID: TST53
import pytest
from pathlib import Path
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import get_mock_config, ContractMockBuilder

def test_REG_H3_SCH_01_master_schema_compliance(tmp_path: Path) -> None:
    """
    [REG-H3-SCH-01] Validates that the GeoParquet output strictly adheres
    to the defined data contract, including the new QGIS-specific string variables.
    [GLOBAL-ARC-28] Refactored to strictly use ContractMockBuilder.
    """
    config = get_mock_config()
    conn = get_duckdb_connection(config, context_id="test_schema_01")
    
    try:
        pq_path = tmp_path / "test_master_schema.parquet"
        conn.execute("INSTALL spatial; LOAD spatial;")
        
        # 1. Utilisation stricte du Builder
        contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
        rows = [{
            "id": "'uuid-1234'",
            "geometry": "ST_GeomFromText('POINT(4.3 50.8)')",
            "theme": "'places'",
            "type": "'place'",
            "version": "1",
            "misc": "{'categories': {'primary': 'restaurant'}}",
            "qgis_misc_str": "'{ \"categories\": { \"primary\": \"restaurant\" } }'",
            "h3_res10": "[622053393961615359]::BIGINT[]",
            "h3_res10_str": "'[622053393961615359]'"
        }]
        ContractMockBuilder.create_table(conn, "test_schema", contract, rows)
        conn.execute(f"COPY test_schema TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
        
        # 2. Re-lecture stricte via le driver Parquet
        columns = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
        col_dict = {col[0]: col[1] for col in columns}
        
        # 3. Validation du Contrat Core (Types Natifs & OGR Strings)
        expected_core = {
            'id': 'VARCHAR',
            'geometry': 'GEOMETRY',
            'theme': 'VARCHAR',
            'type': 'VARCHAR',
            'version': 'INTEGER',
            'qgis_misc_str': 'VARCHAR',
            'h3_res10_str': 'VARCHAR'
        }
        
        for col_name, expected_type in expected_core.items():
            assert col_name in col_dict, f"[REG-H3-SCH-01] Contract violation: Missing mandatory column '{col_name}'."
            
            if expected_type == 'GEOMETRY':
                assert col_dict[col_name].startswith('GEOMETRY'), f"[REG-H3-SCH-01] Type mismatch for '{col_name}': Expected GEOMETRY, got {col_dict[col_name]}."
            else:
                assert col_dict[col_name] == expected_type, f"[REG-H3-SCH-01] Type mismatch for '{col_name}': Expected {expected_type}, got {col_dict[col_name]}."
            
        # 4. Validation des Types Complexes DuckDB
        assert col_dict['h3_res10'].startswith('BIGINT['), "[REG-H3-SCH-01] Type mismatch for h3_res10: Native arrays must be BIGINT[] for analytics."
        assert col_dict['misc'].startswith('STRUCT'), "[REG-H3-SCH-01] Type mismatch for misc: Overture tags must be preserved as STRUCT."
        
    finally:
        conn.close()