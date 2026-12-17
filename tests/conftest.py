# tests/conftest.py

import atexit, copy, os, shutil, tempfile
from pathlib import Path
from typing import Any, Dict, Generator, Optional
import duckdb, pytest
from config.settings import load_config
from tests.mock_config import build_test_override_ini, format_test_override_delta
_CACHED_TEST_CONFIG: Optional[Dict[str, Any]] = None
_DELTA_PRINTED: bool = False

def open_memory_db() -> duckdb.DuckDBPyConnection:
    """[GLOBAL-ARC-28] Opens an isolated in-memory DuckDB catalog with spatial extension."""
    conn = duckdb.connect(":memory:")
    try:
        conn.execute("LOAD spatial;")
    except duckdb.Error:
        conn.execute("INSTALL spatial; LOAD spatial;")
    try:
        conn.execute("SET geometry_always_xy = true;")
    except duckdb.Error:
        pass
    return conn

@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    conn = open_memory_db()
    yield conn
    conn.close()

def get_mock_config(override_dir: Optional[Path] = None) -> Dict[str, Any]:
    """[GLOBAL-ARC-25] & [GLOBAL-ARC-28] Loads INI SSOT + test_override.ini and prints delta once."""
    global _CACHED_TEST_CONFIG, _DELTA_PRINTED
    if override_dir is not None or _CACHED_TEST_CONFIG is None:
        target_dir = override_dir or (Path(tempfile.gettempdir()) / f"geo_etl_test_override_{os.getpid()}")
        override_file = build_test_override_ini(target_dir / "test_override.ini")
        if override_dir is None:
            atexit.register(shutil.rmtree, target_dir, True)
        prod_cfg, merged_cfg = load_config(ini_dir_name="ini", apply_override=False), load_config(ini_dir_name="ini", override_dir_name=target_dir.as_posix(), apply_override=True)
        if not _DELTA_PRINTED or override_dir is not None:
            print("\n" + format_test_override_delta(prod_cfg, merged_cfg, override_file))
            _DELTA_PRINTED = True if override_dir is None else _DELTA_PRINTED
        if override_dir is not None:
            return dict(merged_cfg)
        _CACHED_TEST_CONFIG = dict(merged_cfg)
    return copy.deepcopy(_CACHED_TEST_CONFIG)