# tests/test_REG_FLT_SEM_01_semantic.py
# VERSION ID: 06
import duckdb
from core.logic_15_filter_entity_store import SemanticFilteringProcessor
from core.utils_assertions import verify_survival, verify_elimination
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_FLT_SEM_01_semantic(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-FLT-SEM-01] Semantic Filter natively exploiting the STRUCT.
    """
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {"id": "'valid'", "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))", "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'restaurant', 'confidence': 0.9}", "h3_res8": "[123]::BIGINT[]"},
        {"id": "'bad'", "geometry": "ST_Multi(ST_GeomFromText('POINT(0 0)'))", "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'shop', 'confidence': 0.9}", "h3_res8": "[123]::BIGINT[]"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_sem", contract, rows)
    
    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature("mock_sem", "out_sem", "places", "place", categories_filter=["restaurant"], confidence_threshold=0.0)
    
    assert verify_survival(memory_db, "out_sem", "valid"), "[REG-FLT-SEM-01] Semantic Filter Violation: Expected entity dropped."
    assert verify_elimination(memory_db, "out_sem", "bad"), "[REG-FLT-SEM-01] Semantic Filter Violation: Unauthorized entity survived."

def test_REG_FLT_GEO_01_building_area(memory_db: duckdb.DuckDBPyConnection) -> None:
    contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
    rows = [
        {"id": "'large_valid'", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 5, 5 5, 5 0, 0 0))'))", "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential', 'confidence': 0.9}", "h3_res8": "[123]::BIGINT[]"},
        {"id": "'small_dropped'", "geometry": "ST_Multi(ST_GeomFromText('POLYGON((0 0, 0 4, 4 4, 4 0, 0 0))'))", "theme": "'buildings'", "type": "'building'", "version": "1", "misc": "{'class': 'residential', 'confidence': 0.9}", "h3_res8": "[123]::BIGINT[]"}
    ]
    ContractMockBuilder.create_table(memory_db, "mock_bld", contract, rows)
    
    processor = SemanticFilteringProcessor(memory_db)
    processor.process_feature("mock_bld", "out_bld", "buildings", "building", categories_filter=["residential"], confidence_threshold=0.0, building_min_area_m2=20.0)
    
    assert verify_survival(memory_db, "out_bld", "large_valid"), "[REG-FLT-GEO-01] Geometric Filter Violation."
    assert verify_elimination(memory_db, "out_bld", "small_dropped"), "[REG-FLT-GEO-01] Geometric Filter Violation."