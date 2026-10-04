# tests/test_GLOBAL_ARC_37_type_erosion.py
# VERSION ID: 01
import duckdb
import pytest
from pathlib import Path
from core.logic_step_1 import Step1Processor
from core.logic_step_2 import Step2Processor
from core.parquet_contracts import ParquetContractValidator
from tests.conftest import ContractMockBuilder, get_mock_config

def test_GLOBAL_ARC_37_anti_type_erosion(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion).
    Validates that the explicit CASTs in Step 1 and Step 2 prevent DuckDB from
    downgrading GEOMETRY to BLOB or natively typing JSON strings as 'JSON' instead of VARCHAR.
    """
    contract_0 = ParquetContractValidator._get_step_contract("Step 0")
    
    rows = [
        {
            "id": "'test_erosion'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.35 50.81, 4.35 50.82, 4.36 50.82, 4.36 50.81, 4.35 50.81))'))",
            "bbox": "{'xmin': 4.35, 'ymin': 50.81, 'xmax': 4.36, 'ymax': 50.82}",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'confidence': 0.9}"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_step0", contract_0, rows)
    
    # 1. Run Step 1 
    processor_1 = Step1Processor(memory_db, [4.34, 50.80, 4.37, 50.83], [8])
    processor_1.process_feature("mock_step0", "out_step1", "places", "place")
    
    desc_1 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_step1").fetchall()}
    
    # Asserting Step 1 Casts
    assert desc_1["geometry"] == "GEOMETRY", f"[GLOBAL-ARC-37] Step 1 GEOMETRY erosion detected. Found {desc_1['geometry']}."
    assert desc_1["qgis_misc_str"] == "VARCHAR", f"[GLOBAL-ARC-37] Step 1 JSON casting failure. Found {desc_1['qgis_misc_str']}."
    
    # 2. Run Step 2 (to check if FIRST() aggregation eroded the geometry)
    processor_2 = Step2Processor(memory_db)
    processor_2.process_feature("out_step1", "out_step2", "places", "place")
    
    desc_2 = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_step2").fetchall()}
    
    # Asserting Step 2 Casts (The exact place where the Fail-Fast crash occurred)
    assert desc_2["geometry"] == "GEOMETRY", f"[GLOBAL-ARC-37] Step 2 GEOMETRY erosion detected. Found {desc_2['geometry']}."
    assert desc_2["qgis_misc_str"] == "VARCHAR", f"[GLOBAL-ARC-37] Step 2 JSON casting failure. Found {desc_2['qgis_misc_str']}."