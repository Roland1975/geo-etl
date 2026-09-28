# tests/test_REG_FLT_SEM_01_semantic.py
# VERSION ID: TRF43
import duckdb
import pytest
from core.logic_step_2 import Step2Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils_assertions import verify_survival, verify_elimination
from tests.conftest import ContractMockBuilder

def test_REG_FLT_SEM_01_semantic(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-SEM-01] Semantic Filter.
    Utilizes ContractMockBuilder to ensure the temp table strictly matches Step 1 output contract.
    """
    # Contract fetched dynamically. Include_siblings is False as it represents the INPUT to Step 2.
    contract = ParquetContractValidator.get_master_schema_contract(resolutions=[8, 9, 10], include_siblings=False)
    
    rows = [
        {
            "id": "'valid'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'categories': {'primary': 'restaurant'}}",
            "qgis_misc_str": "'{\"primary\": \"restaurant\"}'"
        },
        {
            "id": "'bad'",
            "theme": "'places'",
            "type": "'place'",
            "misc": "{'categories': {'primary': 'shop'}}",
            "qgis_misc_str": "'{\"primary\": \"shop\"}'"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_sem", contract, rows)
    
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_sem", "out_sem", "places", "place", categories_filter=["restaurant"], confidence_threshold=0.0)
    
    assert verify_survival(memory_db, "out_sem", "valid"), "[REG-FLT-SEM-01] Semantic Filter Violation: Expected entity dropped."
    assert verify_elimination(memory_db, "out_sem", "bad"), "[REG-FLT-SEM-01] Semantic Filter Violation: Unauthorized entity survived."

def test_REG_FLT_GEO_01_building_area(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-GEO-01] Geometric Pruning for Buildings.
    Validates that buildings strictly under 20.0 m² are physically dropped.
    """
    contract = ParquetContractValidator.get_master_schema_contract(resolutions=[8, 9, 10], include_siblings=False)
    
    # DuckDB EPSG:3812 assumes meters.
    # large_valid: 5x5 polygon = 25.0 m2
    # small_dropped: 4x4 polygon = 16.0 m2
    rows = [
        {
            "id": "'large_valid'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 5, 5 5, 5 0, 0 0))'))",
            "theme": "'buildings'",
            "type": "'building'",
            "misc": "{'class': 'residential', 'confidence': 0.9}",
            "qgis_misc_str": "'{\"class\": \"residential\"}'"
        },
        {
            "id": "'small_dropped'",
            "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 4, 4 4, 4 0, 0 0))'))",
            "theme": "'buildings'",
            "type": "'building'",
            "misc": "{'class': 'residential', 'confidence': 0.9}",
            "qgis_misc_str": "'{\"class\": \"residential\"}'"
        }
    ]
    
    ContractMockBuilder.create_table(memory_db, "mock_bld", contract, rows)
    
    processor = Step2Processor(memory_db)
    processor.process_feature("mock_bld", "out_bld", "buildings", "building", categories_filter=["residential"], confidence_threshold=0.0)
    
    assert verify_survival(memory_db, "out_bld", "large_valid"), "[REG-FLT-GEO-01] Geometric Filter Violation: Valid building (>= 20m2) was incorrectly dropped."
    assert verify_elimination(memory_db, "out_bld", "small_dropped"), "[REG-FLT-GEO-01] Geometric Filter Violation: Building (< 20m2) improperly survived the filter."