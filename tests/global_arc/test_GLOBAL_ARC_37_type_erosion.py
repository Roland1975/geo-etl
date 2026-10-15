# tests/global_arc/test_GLOBAL_ARC_37_type_erosion.py
# VERSION ID: 09
import duckdb
from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_GLOBAL_ARC_37_anti_type_erosion(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-37] DuckDB Type Preservation (Anti-Type-Erosion).
    [GLOBAL-ARC-28] Native SQL Mocking strictly adheres to SSOT.
    Ensures that the output geometry is strictly typed with the EPSG:3812 CRS.
    """
    # [DAG-ARCHITECTURE] Cible le nouvel exécuteur sémantique
    contract = ParquetContractValidator._get_contract("exec_05_ingest_overture_transit")
    rows = [{
        "id": "'test_erosion'",
        "geometry": "ST_Multi(ST_GeomFromText('POLYGON((4.35 50.81, 4.35 50.82, 4.36 50.82, 4.36 50.81, 4.35 50.81))'))",
        "theme": "'places'", "type": "'place'", "version": "1", "misc": "{'category': 'cafe', 'confidence': 0.9}"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_step0", contract, rows)
    
    processor_1 = SpatialIndexingProcessor(memory_db, [4.34, 50.80, 4.37, 50.83], [8])
    processor_1.process_feature("mock_step0", "out_step1", "places", "place")
    
    schema = {row[0]: row[1] for row in memory_db.execute("DESCRIBE out_step1").fetchall()}
    
    # Strict CRS enforcement check
    assert schema["geometry"] == "GEOMETRY('EPSG:3812')", f"[GLOBAL-ARC-37] Type Erosion: Expected GEOMETRY('EPSG:3812'), got {schema['geometry']}."
    assert schema["misc"].startswith("STRUCT"), "[GLOBAL-ARC-37] Type Erosion: STRUCT bypassed."