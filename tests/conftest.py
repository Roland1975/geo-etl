# tests/conftest.py
import duckdb
import pytest

@pytest.fixture
def memory_db():
    """Fixture globale partagée par tous les tests."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()