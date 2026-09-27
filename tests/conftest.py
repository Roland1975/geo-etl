# tests/conftest.py
# VERSION ID: TCF38
import os
# [OPTIMIZATION] Disable PROJ network requests to prevent 20-second CDN timeouts during ST_Transform
os.environ["PROJ_NETWORK"] = "OFF"
os.environ["PROJ_DEBUG"] = "OFF"

import duckdb
import pytest
from typing import Generator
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