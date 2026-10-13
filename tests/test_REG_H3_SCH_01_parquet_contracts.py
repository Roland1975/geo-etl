# tests/test_REG_H3_SCH_01_parquet_contracts.py
# VERSION ID: 08
import duckdb
from pathlib import Path
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_H3_SCH_01_master_schema_compliance(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-H3-SCH-01] Validates that the GeoParquet output strictly adheres
    to the SSOT Step 1 contract (confidence encapsulated in misc, exact CRS).
    """
    pq_path = tmp_path / "test_master_schema.parquet"
    memory_db.execute("INSTALL spatial; LOAD spatial;")
    
    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=False)
    # [GLOBAL-ARC-37] Injection explicite de la métadonnée spatiale EPSG:3812 pour le mock
    rows = [{
        "id": "'uuid-1234'", 
        "geometry": "ST_GeomFromText('POINT(4.3 50.8)')::GEOMETRY('EPSG:3812')", 
        "theme": "'places'", 
        "type": "'place'", 
        "version": "1", 
        "misc": "{'category': 'restaurant', 'confidence': 0.95}", 
        "h3_res10": "[622053393961615359]::BIGINT[]"
    }]
    ContractMockBuilder.create_table(memory_db, "test_schema", contract, rows)
    memory_db.execute(f"COPY test_schema TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    columns = memory_db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
    col_dict = {col[0]: col[1] for col in columns}
    
    expected_core = {
        'id': 'VARCHAR',
        'geometry': "GEOMETRY('EPSG:3812')",
        'theme': 'VARCHAR',
        'type': 'VARCHAR',
        'version': 'INTEGER',
        'h3_res10': 'BIGINT[]',
        'misc': 'STRUCT'
    }
    
    for col_name, expected_type in expected_core.items():
        assert col_name in col_dict, f"[REG-H3-SCH-01] Contract violation: Missing mandatory column '{col_name}'."
        assert col_dict[col_name] == expected_type or col_dict[col_name].startswith(expected_type), f"[REG-H3-SCH-01] Type violation for '{col_name}': Expected {expected_type}, got {col_dict[col_name]}."
        
    assert 'confidence' not in col_dict, "[REG-H3-SCH-01] Violation: 'confidence' should not be at the root."