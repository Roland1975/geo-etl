# tests/conftest.py
# VERSION ID: 45

import copy
import importlib.util
from pathlib import Path
from typing import Any, Dict, Generator, List
import duckdb
import pytest

_MOCK_FRAGMENTS_CACHE: List[Dict[str, Any]] = []


@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(":memory:")
    conn.execute("INSTALL spatial; LOAD spatial;")
    try:
        conn.execute("SET geometry_always_xy = true;")
    except duckdb.Error:
        pass
    yield conn
    conn.close()


def get_mock_config() -> Dict[str, Any]:
    """
    [GLOBAL-ARC-25] & [GLOBAL-ARC-31] Dynamically loads and merges all modular
    MOCK_CONFIG_FRAGMENT dictionaries from tests/mock_config/*.py in alphabetical order.
    """
    global _MOCK_FRAGMENTS_CACHE
    if not _MOCK_FRAGMENTS_CACHE:
        frag_dir = Path(__file__).parent / "mock_config"
        for py_file in sorted(frag_dir.glob("*.py")):
            if py_file.name == "__init__.py":
                continue
            spec = importlib.util.spec_from_file_location(f"tests.mock_config.{py_file.stem}", py_file)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                frag = getattr(mod, "MOCK_CONFIG_FRAGMENT", None)
                if isinstance(frag, dict):
                    _MOCK_FRAGMENTS_CACHE.append(frag)

    merged: Dict[str, Any] = {}
    for frag in _MOCK_FRAGMENTS_CACHE:
        merged.update(copy.deepcopy(frag))
    return merged