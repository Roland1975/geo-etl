# tests/conftest.py
# VERSION ID: 47

import copy
from pathlib import Path
import tempfile
from typing import Any, Dict, Generator, Optional
import duckdb
import pytest

from config.settings import load_config
from tests.mock_config import build_test_override_ini, format_test_override_delta

_CACHED_TEST_CONFIG: Optional[Dict[str, Any]] = None
_DELTA_PRINTED: bool = False


@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(":memory:")
    try:
        conn.execute("LOAD spatial;")
    except duckdb.Error:
        conn.execute("INSTALL spatial; LOAD spatial;")
    try:
        conn.execute("SET geometry_always_xy = true;")
    except duckdb.Error:
        pass
    yield conn
    conn.close()


def get_mock_config(override_dir: Optional[Path] = None) -> Dict[str, Any]:
    """
    [GLOBAL-ARC-25] & [GLOBAL-ARC-28] Loads production SSOT config/ini/*.ini, applies the
    dynamically generated test_override.ini, and prints the override delta once per session.
    """
    global _CACHED_TEST_CONFIG, _DELTA_PRINTED
    if override_dir is not None or _CACHED_TEST_CONFIG is None:
        default_dir = Path(tempfile.gettempdir()) / "geo_etl_test_override"
        target_dir = override_dir if override_dir is not None else default_dir
        override_file = build_test_override_ini(target_dir / "test_override.ini")
        prod_cfg = load_config(ini_dir_name="ini", apply_override=False)
        merged_cfg = load_config(
            ini_dir_name="ini",
            override_dir_name=target_dir.as_posix(),
            apply_override=True,
        )
        if not _DELTA_PRINTED or override_dir is not None:
            print("\n" + format_test_override_delta(prod_cfg, merged_cfg, override_file))
            if override_dir is None:
                _DELTA_PRINTED = True
        if override_dir is not None:
            return dict(merged_cfg)
        _CACHED_TEST_CONFIG = dict(merged_cfg)

    return copy.deepcopy(_CACHED_TEST_CONFIG)