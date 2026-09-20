# tests/conftest.py
# VERSION ID: TCF31
import duckdb
import pytest
from typing import Generator

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Fixture globale partagée par tous les tests."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()