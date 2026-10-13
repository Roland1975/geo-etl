# tests/test_REG_H3_SCH_02_feature_store.py
# VERSION ID: 06
import duckdb
from pathlib import Path
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_H3_SCH_02_node_schema_conformity(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02] Node Schema Enforcement (Flat Relational).
    [GLOBAL-ARC-45] Verifies that Alias 20 aggregates data into a pure EAV scalar flat table
    and unpacks siblings perfectly.
    """
    contract = ParquetContractValidator.get_master_schema_contract([10], include_siblings=True)
    rows = [{
        "id": "'place-1'", 
        "siblings_ids": "['place-2']::VARCHAR[]",
        "theme": "'places'", 
        "type": "'place'", 
        "h3_res10": "[622053393961615359]::BIGINT[]"
    }]
    ContractMockBuilder.create_table(memory_db, "mock_step_2_places", contract, rows)
    
    processor = FeatureStoreProcessor(memory_db)
    processor.process_feature_store(source_tables=["mock_step_2_places"], output_table_name="out_feature_store", resolution=10)
    
    out_file = tmp_path / "out_feature_store.parquet"
    memory_db.execute(f"COPY out_feature_store TO '{out_file.as_posix()}' (FORMAT PARQUET)")
    
    expected_contract = ParquetContractValidator.get_node_schema_contract()
    
    assert ParquetContractValidator.validate_file(
        memory_db, 
        out_file, 
        expected_contract, 
        require_misc=False, 
        rule_tag="[REG-H3-SCH-02]"
    ), "Le Node Schema s'écarte des spécifications du YAML SSOT."

    columns = memory_db.execute("DESCRIBE SELECT * FROM out_feature_store").fetchall()
    col_names = [c[0] for c in columns]
    assert 'h3_index' in col_names, "La clé primaire spatiale h3_index est manquante."
    assert 'entity_id' in col_names, "La colonne entity_id scalaire est manquante."
    assert 'places_ids' not in col_names, "[GLOBAL-ARC-45] Anti-OOM: Les listes VARCHAR[] doivent être éradiquées."

    # Verification of sibling unpacking
    res = memory_db.execute("SELECT COUNT(*) FROM out_feature_store").fetchone()
    count = res[0] if res else 0
    assert count == 2, f"Le déballage des siblings a échoué. Attendu: 2 lignes (place-1 et place-2), Obtenu: {count}."