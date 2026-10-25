# core/engine.py
# VERSION ID: 09
import re
import duckdb
import shutil
import logging
import threading
import time
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# [GLOBAL-ARC-23] Thread-safe lock for DuckDB extensions installation
_SPATIAL_INSTALLED = False
_EXTENSION_LOCK = threading.Lock()


def _parse_memory_gb(val_str: str) -> float:
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z]*)\s*$", val_str)
    if not match:
        return 2.0
    amount = float(match.group(1))
    unit = match.group(2).upper()
    if unit in ("MB", "M"):
        return max(0.5, amount / 1024.0)
    return max(0.5, amount)


class ConnectionTracker:
    """
    [GLOBAL-ARC-23] Singleton tracking active DuckDB connections to detect memory leaks.
    """
    _instance: Optional["ConnectionTracker"] = None
    _creation_lock = threading.Lock()

    active_connections: Dict[str, float]
    _conn_lock: threading.Lock

    def __new__(cls) -> "ConnectionTracker":
        with cls._creation_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance.active_connections = {}
                cls._instance._conn_lock = threading.Lock()
        return cls._instance

    def register(self, context_id: str) -> None:
        with self._conn_lock:
            self.active_connections[context_id] = time.time()

    def unregister(self, context_id: str) -> None:
        with self._conn_lock:
            if context_id in self.active_connections:
                del self.active_connections[context_id]

    def audit_connections(self) -> None:
        """Called at the end of the DAG to report any unclosed instances."""
        with self._conn_lock:
            if self.active_connections:
                logger.error(
                    f"[GLOBAL-ARC-23] 🚨 ZOMBIE CONNECTIONS DETECTED (Memory Leak Risk): "
                    f"{list(self.active_connections.keys())}"
                )
            else:
                logger.info("[GLOBAL-ARC-23] Connection Tracker: All DuckDB connections safely closed.")


class TrackedDuckDBConnection:
    """
    [GLOBAL-ARC-23] Wrapper to guarantee connection tracking and immediate spill cleanup on close().
    Delegates all other calls natively to the underlying DuckDBPyConnection.
    """
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        context_id: str,
        temp_dir: Optional[Path] = None
    ):
        self._conn = conn
        self._context_id = context_id
        self._temp_dir = temp_dir
        ConnectionTracker().register(self._context_id)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def close(self) -> None:
        try:
            self._conn.close()
        finally:
            ConnectionTracker().unregister(self._context_id)
            if self._temp_dir is not None and self._temp_dir.exists():
                shutil.rmtree(self._temp_dir, ignore_errors=True)

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        return self._conn.execute(*args, **kwargs)

    def sql(self, *args: Any, **kwargs: Any) -> Any:
        return self._conn.sql(*args, **kwargs)


def get_duckdb_connection(config: Dict[str, Any], context_id: str = "main") -> duckdb.DuckDBPyConnection:
    """
    [GLOBAL-ARC-1] & [GLOBAL-ARC-10] Engine Factory: Provides a DuckDB connection configured via settings.ini.
    [GLOBAL-ARC-23] & [GLOBAL-ARC-42] Enforces strict thread/memory confinement for isolated workers
    while allowing multi-threaded Z-Order sorting on master connections and explicit [X, Y] CRS axis order.
    """
    global _SPATIAL_INSTALLED
    conn = duckdb.connect(":memory:")
    thread_temp_dir: Optional[Path] = None

    try:
        mode = str(config["engine.mode"]).lower()
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement: Missing engine.mode: {e}")
        raise

    if mode == "disk":
        try:
            base_temp_dir = Path(str(config["engine.temp_dir"]))
            is_worker = "worker" in context_id.lower()

            if is_worker:
                raw_per_thread = str(config["engine.max_memory_per_thread"])
                if "engine.max_memory_global" in config and "global.cpu_max_workers" in config:
                    global_gb = _parse_memory_gb(str(config["engine.max_memory_global"]))
                    per_thread_gb = _parse_memory_gb(raw_per_thread)
                    cpu_workers = max(1, int(config["global.cpu_max_workers"]))
                    safe_gb = max(1, int(min(per_thread_gb, max(1.0, global_gb // cpu_workers))))
                    mem_limit = f"{safe_gb}GB"
                else:
                    mem_limit = raw_per_thread
                threads_limit = 1
            else:
                mem_limit = str(config["engine.max_memory_global"])
                threads_limit = max(1, int(config["global.cpu_max_workers"])) if "global.cpu_max_workers" in config else 1

        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict Config Enforcement: Missing disk configuration: {e}")
            raise

        thread_temp_dir = base_temp_dir / context_id
        thread_temp_dir.mkdir(parents=True, exist_ok=True)

        conn.execute(f"PRAGMA temp_directory='{thread_temp_dir.as_posix()}'")
        conn.execute(f"PRAGMA memory_limit='{mem_limit}'")
        conn.execute("PRAGMA preserve_insertion_order=false")
        conn.execute(f"PRAGMA threads={threads_limit}")
        conn.execute("PRAGMA disable_progress_bar")

    with _EXTENSION_LOCK:
        try:
            conn.execute("LOAD spatial;")
            _SPATIAL_INSTALLED = True
        except duckdb.Error:
            if not _SPATIAL_INSTALLED:
                conn.execute("INSTALL spatial;")
                _SPATIAL_INSTALLED = True
            conn.execute("LOAD spatial;")

    try:
        conn.execute("SET geometry_always_xy = true;")
    except duckdb.Error:
        pass

    return TrackedDuckDBConnection(conn, context_id, thread_temp_dir)  # type: ignore


def clean_temp_spill(config: Dict[str, Any]) -> None:
    """Cleans swap directories after a successful or aborted run."""
    try:
        mode = str(config["engine.mode"]).lower()
        if mode == "disk":
            base_temp_dir = Path(str(config["engine.temp_dir"]))
            if base_temp_dir.exists():
                shutil.rmtree(base_temp_dir, ignore_errors=True)
    except KeyError:
        pass