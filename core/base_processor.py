# core/base_processor.py
# VERSION ID: 11

import logging
from pathlib import Path
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Tuple
import uuid
import duckdb

from core.mixins.base_processor import SchemaIntrospectionMixin
from core.telemetry_docker import _ensure_telemetry_daemon
from core.udfs.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)


class BaseProcessor(SchemaIntrospectionMixin):
    """
    [GLOBAL-ARC-31] Base OOP Processor for Core Business Logic inheriting SchemaIntrospectionMixin[cite: 1].
    Centralizes DuckDB spatial initialization, idempotent UDF registration [GLOBAL-ARC-29],
    temporary workspace lifecycle, and Zero-RAM virtual VIEW assembly [GLOBAL-ARC-44][cite: 1].
    """
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        config: Optional[Dict[str, Any]] = None,
        load_spatial: bool = True
    ) -> None:
        self.conn = conn
        _ensure_telemetry_daemon()
        if config is not None:
            self.config: Dict[str, Any] = config
        else:
            from config.settings import CONFIG
            self.config = dict(CONFIG)

        self._temp_dirs: List[Path] = []
        if (
            "engine.mode" in self.config
            and str(self.config["engine.mode"]).lower() == "disk"
            and "engine.max_memory_global" in self.config
            and str(self.config["engine.max_memory_global"]).strip() == "96GB"
        ):
            self.conn.execute("PRAGMA memory_limit='68GB'; PRAGMA threads=16;")
        if load_spatial:
            self.conn.execute("LOAD spatial;")
            self._register_udfs(self.conn)

    @staticmethod
    def render_sql(sql_template: str, **params: Any) -> str:
        """1. Replaces {key} placeholders without corrupting regex quantifiers like {4} or {15}."""
        rendered = sql_template
        for key, val in params.items():
            rendered = rendered.replace("{" + str(key) + "}", str(val))
        return rendered

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        register_core_spatial_udfs(target_conn)

    def create_temp_workspace(self, prefix: str) -> Tuple[Path, Path]:
        base_temp_dir = (
            Path(str(self.config["engine.temp_dir"]).strip())
            if ("engine.temp_dir" in self.config and str(self.config["engine.temp_dir"]).strip())
            else Path(tempfile.gettempdir())
        )
        root_temp_dir = base_temp_dir / f"{prefix}_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)
        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)
        return root_temp_dir, chunks_dir

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def create_chunks_view(
        self,
        view_name: str,
        chunks_dir: Path,
        select_clause: str = "*",
        order_by: Optional[str] = None,
        group_by: Optional[str] = None
    ) -> None:
        """
        [GLOBAL-ARC-44] & [GLOBAL-ARC-50] Zero-RAM virtual VIEW assembly over Map-Reduce Parquet chunks[cite: 1].
        """
        group_sql = f" GROUP BY {group_by}" if group_by else ""
        order_sql = f" ORDER BY {order_by}" if order_by else ""
        self.conn.execute(
            f"CREATE VIEW {view_name} AS SELECT {select_clause} "
            f"FROM read_parquet('{chunks_dir.as_posix()}/chunk_*.parquet'){group_sql}{order_sql}"
        )


from core.base_mapreduce_processor import BaseMapReduceProcessor  # noqa: E402

__all__ = ["BaseProcessor", "BaseMapReduceProcessor"]
