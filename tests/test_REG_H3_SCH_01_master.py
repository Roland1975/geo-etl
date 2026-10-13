# tests/test_REG_H3_SCH_01_master.py
# VERSION ID: 10
import duckdb
from pathlib import Path
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_H3_SCH_01_master_schema_conformity(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-H3-SCH-01] Master Schema Enforcement.
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    """
    # [DAG-ARCHITECTURE] Cible le nouvel exécuteur sémantique
    contract = ParquetContractValidator._get_contract("exec_05_ingest_overture_transit")
    rows = [{
        "id": "'uuid-1'", 
        "geometry": "ST_GeomFromText('POINT(4.35 50.81)')", 
        "theme": "'places'", 
        "type": "'place'", 
        "version": "1", 
        "misc": "{'category': 'cafe', 'confidence': 0.95}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_places", contract, rows)
    
    processor = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.82], [8, 9])
    processor.process_feature("mock_places", "out_master", "places", "place")
    
    out_file = tmp_path / "out_master.parquet"
    memory_db.execute(f"COPY out_master TO '{out_file.as_posix()}' (FORMAT PARQUET)")
    
    expected_contract = ParquetContractValidator.get_master_schema_contract([8, 9], include_siblings=False)
    
    assert ParquetContractValidator.validate_file(
        memory_db, 
        out_file, 
        expected_contract, 
        require_misc=True, 
        rule_tag="[REG-H3-SCH-01]"
    ), "Master Schema deviates from SSOT YAML specification."