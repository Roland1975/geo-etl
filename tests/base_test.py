# tests/base_test.py

import copy
import logging
from pathlib import Path
from typing import Any, ClassVar, Dict, Generator, List, Optional
import duckdb
import pytest

from tests.conftest import get_mock_config, open_memory_db
from tests.mixin_test_assertions import GeoETLAssertionsMixin
from tests.utils_mock import ValhallaMockFactory


def read_code_without_comments(file_path: Path, strip_sql_comments: bool = False) -> str:
    """
    [GLOBAL-ARC-31] Static analysis helper for architectural meta-tests.
    Reads a source file and strips inline Python comments (#) and optionally SQL comments (--).
    """
    raw_lines = file_path.read_text(encoding="utf-8").splitlines()
    cleaned_lines: List[str] = []
    for line in raw_lines:
        clean_line = line.split("#")[0]
        if strip_sql_comments:
            clean_line = clean_line.split("--")[0]
        cleaned_lines.append(clean_line)
    return "\n".join(cleaned_lines)


class BaseGeoETLTest(GeoETLAssertionsMixin):
    """
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Pure OOP Base Test Class for GEO ETL inheriting GeoETLAssertionsMixin.
    Automatically injects an isolated in-memory DuckDB instance (self.db),
    a temporary directory (self.tmp_path), and a compliant StrictConfig dictionary (self.config).
    """
    _CACHED_PROD_CONFIG: ClassVar[Optional[Dict[str, Any]]] = None
    _db: Optional[duckdb.DuckDBPyConnection]
    tmp_path: Path
    config: Dict[str, Any]

    @classmethod
    def get_prod_config(cls) -> Dict[str, Any]:
        """[GLOBAL-ARC-28] Returns a deep-copied session-cached StrictConfig from config/ini/*.ini (apply_override=False)."""
        if cls._CACHED_PROD_CONFIG is None:
            from config.settings import load_config
            cls._CACHED_PROD_CONFIG = load_config(apply_override=False)
        return copy.deepcopy(cls._CACHED_PROD_CONFIG)

    @property
    def db(self) -> duckdb.DuckDBPyConnection:
        """[GLOBAL-ARC-28] Lazily opens an isolated in-memory DuckDB connection on first access."""
        if self._db is None:
            self._db = open_memory_db()
        return self._db

    @db.setter
    def db(self, conn: duckdb.DuckDBPyConnection) -> None:
        self._db = conn

    @pytest.fixture(autouse=True)
    def _inject_base_fixtures(self, tmp_path: Path) -> Generator[None, None, None]:
        prev_root_level = logging.getLogger().level
        self._db = None
        self.tmp_path = tmp_path
        self.config = get_mock_config()
        self.config["engine.temp_dir"] = (tmp_path / "temp_spill").as_posix()
        self.config["global.output_base_dir"] = (tmp_path / "runs").as_posix()
        self.config["global.valhalla_cache_dir"] = (tmp_path / "valhalla_cache").as_posix()
        self.config["global.transit_baseline_dir"] = (tmp_path / "transit_baseline").as_posix()
        self.config["global.metrics_dir"] = (tmp_path / "metrics").as_posix()
        self.config["global.infra_maps_dir"] = (tmp_path / "infra_maps").as_posix()
        yield
        if self._db is not None:
            self._db.close()
            self._db = None
        from core import telemetry_docker
        from core.utils.execution import exec_batch_runner
        from core.utils.logging import parquet_telemetry_sink as sink

        root_logger = logging.getLogger()
        has_leaked_handler = any(
            type(h) is logging.FileHandler or isinstance(h, sink.ParquetRunEventHandler)
            for h in root_logger.handlers
        )
        if (
            sink._SINK_STATE["run_dir"] is not None
            or telemetry_docker._ACTIVE_RUN_DIR is not None
            or root_logger.level != prev_root_level
            or has_leaked_handler
        ):
            self.reset_telemetry_singletons(prev_root_level)
        if exec_batch_runner._ACTIVE_SESSIONS:
            exec_batch_runner.get_thread_valhalla_session(close_all=True)

    @staticmethod
    def reset_telemetry_singletons(prev_root_level: Optional[int] = None) -> None:
        """[GLOBAL-ARC-28] & [GLOBAL-ARC-46] Restores global telemetry/logging singletons after test."""
        from core import telemetry_docker
        from core.utils.logging import parquet_telemetry_sink as sink

        root_logger = logging.getLogger()
        for h in list(root_logger.handlers):
            if type(h) is logging.FileHandler or isinstance(h, sink.ParquetRunEventHandler):
                root_logger.removeHandler(h)
                h.close()
        if prev_root_level is not None:
            root_logger.setLevel(prev_root_level)
        sink._HEARTBEAT_BUFFER.clear()
        sink._EVENT_BUFFER.clear()
        sink._SINK_STATE.update({"run_dir": None, "t0": 0.0, "last_flush_ts": 0.0, "stage_id": "GLOBAL"})
        telemetry_docker._ACTIVE_RUN_DIR = None
        telemetry_docker._ACTIVE_STAGE_CTX.update({"stage_id": "", "stage_name": "", "t0": 0.0})


class BaseValhallaTest(BaseGeoETLTest):
    """
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Specialized OOP Base Class for Valhalla Isochrone tests.
    Pre-configures mock Valhalla API endpoints and provides a unified setup helper.
    """

    @pytest.fixture(autouse=True)
    def _inject_valhalla_config(self, _inject_base_fixtures: None) -> None:
        self.config["global.valhalla_cache_dir"] = (self.tmp_path / "valhalla_cache").as_posix()
        self.config["global.valhalla_health_api_urls"] = ["http://mock", "http://mock-2"]
        self.config["infra_build_routing_pillars.valhalla_api_urls"] = ["http://mock", "http://mock-2"]

    def given_origins_and_mock_api(
        self,
        mock_post: Any,
        coords: Optional[List[List[List[float]]]] = None,
        table_name: str = "mock_origins",
        origin_cell: int = 613046197090779135,
        anchor_cell: int = 613046197090779135,
        infra_types: str = "['primary']::VARCHAR[]"
    ) -> str:
        ValhallaMockFactory.setup_mock_valhalla_response(mock_post, coords=coords)
        return ValhallaMockFactory.create_mock_routing_origins(
            self.db,
            table_name=table_name,
            origin_cell=origin_cell,
            anchor_cell=anchor_cell,
            infra_types=infra_types
        )
