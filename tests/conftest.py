# tests/conftest.py
# VERSION ID: TCF40
import os
# [OPTIMIZATION] Disable PROJ network requests to prevent 20-second CDN timeouts during ST_Transform
os.environ["PROJ_NETWORK"] = "OFF"
os.environ["PROJ_DEBUG"] = "OFF"

import duckdb
import pytest
from typing import Generator, Dict, Any, List
from config.settings import StrictConfig

@pytest.fixture(scope="session", autouse=True)
def setup_spatial_extension() -> None:
    """
    Installe l'extension spatiale UNE SEULE FOIS pour toute la session Pytest.
    Évite les dizaines de requêtes HTTP redondantes vers extensions.duckdb.org.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial;")
    conn.close()

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """
    [GLOBAL-ARC-1] Global shared fixture for atomic DuckDB memory catalogs.
    Fournit une connexion FRAÎCHE ET STRICTEMENT ISOLÉE pour chaque test.
    Garantit qu'aucune table temporaire ou UDF ne fuit d'un test à l'autre.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("LOAD spatial;")
    yield conn
    conn.close()

def get_mock_config() -> StrictConfig:
    """
    [GLOBAL-CFG-1] Provides a strictly compliant configuration dictionary for test isolation.
    """
    conf = StrictConfig()
    conf["engine.mode"] = "memory"
    conf["engine.temp_dir"] = "data/temp_spill"
    conf["engine.max_memory"] = "4GB"
    conf["global.toi_name"] = "test_toi"
    return conf

class ContractMockBuilder:
    """
    [GLOBAL-ARC-17] & [GLOBAL-ARC-28] Centralized Dynamic Mock Generator.
    Ensures that temporary tables used in unit tests strictly mirror the 
    data contracts defined in core.parquet_contracts.
    Auto-hydrates missing columns with legal default dummy values to prevent BinderExceptions.
    """
    
    DEFAULT_VALUES = {
        'VARCHAR': "'dummy'",
        'INTEGER': "1",
        'BIGINT': "1::BIGINT",
        'GEOMETRY': "ST_Multi(ST_GeomFromText('POINT(0 0)'))",
        'STRUCT': "{'__empty': true}",
        'BIGINT[]': "[]::BIGINT[]",
        'VARCHAR[]': "[]::VARCHAR[]",
        'TINYINT[]': "[]::TINYINT[]"
    }

    @classmethod
    def create_table(cls, conn: duckdb.DuckDBPyConnection, table_name: str, contract: Dict[str, str], rows: List[Dict[str, Any]]) -> None:
        if not rows:
            raise ValueError("[GLOBAL-ARC-17] Test Mock Violation: Cannot create an empty mock table.")
        
        selects = []
        for row in rows:
            cols = []
            for col_name, col_type in contract.items():
                # Exact type match
                default_val = cls.DEFAULT_VALUES.get(col_type, "NULL")
                
                # Structural prefix overrides (handling dynamic lengths like STRUCT(...) or arrays)
                if col_type.startswith('STRUCT'):
                    default_val = "{'__empty': true}"
                elif col_type.startswith('BIGINT['):
                    default_val = "[]::BIGINT[]"
                elif col_type.startswith('VARCHAR['):
                    default_val = "[]::VARCHAR[]"
                elif col_type.startswith('TINYINT['):
                    default_val = "[]::TINYINT[]"

                # Apply user override if provided in the test
                val = row.get(col_name, default_val)
                cols.append(f"{val} AS {col_name}")
            
            selects.append("SELECT " + ", ".join(cols))
        
        sql = f"CREATE TEMP TABLE {table_name} AS\n" + "\nUNION ALL\n".join(selects)
        
        try:
            conn.execute(sql)
        except Exception as e:
            raise ValueError(f"[GLOBAL-ARC-17] Test Mock Violation: Mock generation failed to map contract correctly.\nGenerated SQL: {sql}\nUnderlying Error: {e}")