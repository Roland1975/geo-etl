# tests/conftest.py
# VERSION ID: TCF32
import duckdb
import pytest
from typing import Generator
from config.settings import StrictConfig

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """
    [GLOBAL-ARC-1] Global shared fixture for atomic DuckDB memory catalogs.
    """
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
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