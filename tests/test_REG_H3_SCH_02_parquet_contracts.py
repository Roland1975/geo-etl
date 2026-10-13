# tests/test_REG_H3_SCH_02_parquet_contracts.py
# VERSION ID: 05
import duckdb
from pathlib import Path
from core.parquet_contracts import ParquetContractValidator
from tests.utils_mock import ContractMockBuilder

def test_REG_H3_SCH_02_node_schema_compliance(memory_db: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    """
    [REG-H3-SCH-02] Valide que le GeoParquet généré respecte strictement
    le contrat du Feature Store (Étape 20) dans sa nouvelle version plate [GLOBAL-ARC-45].
    """
    pq_path = tmp_path / "test_node_schema.parquet"
    contract = ParquetContractValidator.get_node_schema_contract()
    rows = [{
        "h3_index": "622053393961615359::BIGINT", 
        "entity_id": "'place-1'",
        "theme": "'places'",
        "type": "'place'"
    }]
    ContractMockBuilder.create_table(memory_db, "test_schema", contract, rows)
    memory_db.execute(f"COPY test_schema TO '{pq_path.as_posix()}' (FORMAT PARQUET)")
    
    columns = memory_db.execute(f"DESCRIBE SELECT * FROM read_parquet('{pq_path.as_posix()}')").fetchall()
    col_dict = {col[0]: col[1] for col in columns}
    
    for col_name, expected_type in contract.items():
        assert col_name in col_dict, f"[REG-H3-SCH-02] Violation : Colonne obligatoire '{col_name}' manquante."
        assert col_dict[col_name].startswith(expected_type), f"[REG-H3-SCH-02] Violation de type pour '{col_name}': Attendu {expected_type}."
        
    assert 'h3_index_str' not in contract, "Le contrat SSOT ne doit plus exiger h3_index_str."
    assert 'h3_index_str' not in col_dict, "[REG-H3-SCH-02] Violation : 'h3_index_str' ne doit plus être présent."