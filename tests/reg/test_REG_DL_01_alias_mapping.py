# tests/reg/test_REG_DL_01_alias_mapping.py
# VERSION ID: 10
import duckdb
from pathlib import Path
from typing import Dict, Any

from core.logic_05_ingest_overture_transit import SemanticMappingProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_DL_01_data_driven_semantic_mapping(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    raw_file = tmp_path / "raw_test.parquet"
    out_file = tmp_path / "mapped_test.parquet"
    
    # Here we mock the RAW overture schema natively
    contract_raw = {
        "id": "VARCHAR",
        "geometry": "GEOMETRY",
        "version": "INTEGER",
        "names": "STRUCT(primary VARCHAR)",
        "categories": "STRUCT(primary VARCHAR)",
        "random_junk": "VARCHAR"
    }
    rows = [{
        "id": "'uuid-1'",
        "geometry": "ST_GeomFromText('POINT(0 0)')",
        "version": "1",
        "names": "{'primary': 'Test Cafe'}",
        "categories": "{'primary': 'cafe'}",
        "random_junk": "'Delete Me'"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_raw", contract_raw, rows)
    memory_db.execute(f"COPY mock_raw TO '{raw_file.as_posix()}' (FORMAT PARQUET)")
    
    mock_contract: Dict[str, Any] = {
        "columns": [
            {"name": "id", "type": "VARCHAR"},
            {"name": "geometry", "type": "GEOMETRY('OGC:CRS84')"},
            {"name": "theme", "type": "VARCHAR"},
            {"name": "type", "type": "VARCHAR"},
            {"name": "version", "type": "INTEGER"},
            {"name": "confidence", "type": "DOUBLE"},
            {"name": "misc", "type": "STRUCT"}
        ],
        "semantic_mapping": {
            "root": {
                "id": {"path": "id", "source_type": "VARCHAR"},
                "geometry": {"path": "geometry", "source_type": "GEOMETRY"},
                "theme": {"path": "'places'", "source_type": "CONSTANT"},
                "type": {"path": "'place'", "source_type": "CONSTANT"},
                "version": {"path": "version", "source_type": "INTEGER"},
                "confidence": {"path": "0.95::DOUBLE", "source_type": "DOUBLE"}
            },
            "misc": {
                "name": {"path": "names.primary", "source_type": "STRUCT"},
                "category": {"path": "categories.primary", "source_type": "STRUCT"}
            }
        }
    }
    
    processor = SemanticMappingProcessor(memory_db)
    processor.process_raw_download(raw_file, out_file, mock_contract)
    
    res = memory_db.execute(f"SELECT theme, type, confidence, misc.name, misc.category FROM read_parquet('{out_file.as_posix()}')").fetchone()
    
    assert res is not None, "Output table is empty or query failed."
    assert res[0] == 'places', "[REG-DL-01] Semantic Mapping violation: theme not injected."
    assert res[1] == 'place', "[REG-DL-01] Semantic Mapping violation: type not injected."
    assert float(res[2]) == 0.95, "[REG-DL-01] Semantic Mapping violation: confidence not extracted."
    assert res[3] == 'Test Cafe', "[REG-DL-01] Semantic Mapping violation: misc.name not extracted."
    assert res[4] == 'cafe', "[REG-DL-01] Semantic Mapping violation: misc.category not extracted."
    
    expected_schema: Dict[str, str] = {
        "id": "VARCHAR", "geometry": "GEOMETRY('OGC:CRS84')", "theme": "VARCHAR", "type": "VARCHAR",
        "version": "INTEGER", "confidence": "DOUBLE", "misc": "STRUCT"
    }
    assert ParquetContractValidator.validate_file(memory_db, out_file, expected_schema, require_misc=True), "Mapped file violates Contract."