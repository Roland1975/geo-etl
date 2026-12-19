# core/engine.py

import logging
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional
import uuid
import duckdb

logger = logging.getLogger(__name__)
_SPATIAL_INSTALLED = False
_EXTENSION_LOCK = threading.Lock()


def _parse_memory_gb(val_str: str) -> float:
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(GB|G|MB|M|)\s*$", str(val_str), re.IGNORECASE)
    if not m or float(m.group(1)) <= 0:
        raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] Invalid memory limit specification: '{val_str}'")
    amt, unit = float(m.group(1)), m.group(2).upper()
    return max(0.25, amt / 1024.0) if unit in ("MB", "M") else max(0.25, amt)


class ConnectionTracker:
    """[GLOBAL-ARC-23] Singleton tracking active DuckDB connections with refcounting to detect memory leaks."""
    _instance: Optional["ConnectionTracker"] = None
    _creation_lock = threading.Lock()
    active_connections: Dict[str, float]
    _ref_counts: Dict[str, int]
    _conn_lock: threading.Lock

    def __new__(cls) -> "ConnectionTracker":
        with cls._creation_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance.active_connections = {}
                cls._instance._ref_counts = {}
                cls._instance._conn_lock = threading.Lock()
        return cls._instance

    def register(self, context_id: str) -> None:
        with self._conn_lock:
            if context_id not in self.active_connections:
                self.active_connections[context_id] = time.time()
                self._ref_counts[context_id] = 1
            else:
                self._ref_counts[context_id] = self._ref_counts.get(context_id, 0) + 1

    def unregister(self, context_id: str) -> None:
        with self._conn_lock:
            if context_id not in self.active_connections:
                self._ref_counts.pop(context_id, None)
                return
            rem = self._ref_counts.get(context_id, 1) - 1
            if rem <= 0:
                self._ref_counts.pop(context_id, None)
                self.active_connections.pop(context_id, None)
            else:
                self._ref_counts[context_id] = rem

    def audit_connections(self) -> None:
        with self._conn_lock:
            if self.active_connections:
                logger.error(f"[GLOBAL-ARC-23] 🚨 ZOMBIE CONNECTIONS: {list(self.active_connections.keys())}")
            else:
                logger.info("[GLOBAL-ARC-23] Connection Tracker: All DuckDB connections closed.")


class TrackedDuckDBConnection:
    """[GLOBAL-ARC-23] Wrapper guaranteeing tracking and spill cleanup on close()."""
    def __init__(self, conn: duckdb.DuckDBPyConnection, context_id: str, temp_dir: Optional[Path] = None) -> None:
        self._conn, self._context_id, self._temp_dir = conn, context_id, temp_dir
        self._closed: bool = False
        ConnectionTracker().register(self._context_id)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def __enter__(self) -> "TrackedDuckDBConnection":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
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


def get_duckdb_connection(
    config: Dict[str, Any],
    context_id: str = "main",
    *,
    load_spatial: bool = True,
    memory_limit_override: Optional[str] = None,
    threads_override: Optional[int] = None,
) -> duckdb.DuckDBPyConnection:
    """[GLOBAL-ARC-1], [GLOBAL-ARC-10], [GLOBAL-ARC-23] & [GLOBAL-ARC-42] Connection factory."""
    global _SPATIAL_INSTALLED
    try:
        mode = str(config["engine.mode"]).lower()
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Missing engine configuration: {e}")
        raise KeyError(f"[GLOBAL-ARC-25] Missing engine configuration: {e}") from e
    if mode not in ("memory", "disk"):
        logger.error(f"[GLOBAL-ARC-1] [GLOBAL-ARC-25] Invalid engine.mode='{mode}' (expected 'memory' or 'disk').")
        raise ValueError(f"[GLOBAL-ARC-1] [GLOBAL-ARC-25] Invalid engine.mode='{mode}' (expected 'memory' or 'disk').")
    norm_mem_override: Optional[str] = None
    if memory_limit_override is not None:
        if not isinstance(memory_limit_override, str) or not re.match(
            r"^\s*[0-9]+(?:\.[0-9]+)?\s*(?:GB|G|MB|M)\s*$", memory_limit_override, re.IGNORECASE
        ):
            logger.error(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] Invalid memory_limit_override: {memory_limit_override!r}")
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] Invalid memory_limit_override: {memory_limit_override!r}")
        try:
            _parse_memory_gb(memory_limit_override)
        except ValueError as e:
            logger.error(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] {e}")
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] {e}") from e
        norm_mem_override = memory_limit_override.strip()
    if threads_override is not None:
        if isinstance(threads_override, bool) or not isinstance(threads_override, int) or threads_override < 1:
            logger.error(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] Invalid threads_override: {threads_override!r}")
            raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] Invalid threads_override: {threads_override!r}")
    conn = duckdb.connect(":memory:")
    thread_temp_dir: Optional[Path] = None
    try:
        conn.execute("PRAGMA preserve_insertion_order=false")
        if mode == "disk":
            base_temp_dir = Path(str(config["engine.temp_dir"]))
            max_temp_dir_size = str(config["engine.max_temp_directory_size"]).strip()
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?\s*(?:B|K|KB|KiB|M|MB|MiB|G|GB|GiB|T|TB|TiB|%)", max_temp_dir_size, re.IGNORECASE):
                raise ValueError(f"[GLOBAL-ARC-25] [GLOBAL-ARC-23] Invalid engine.max_temp_directory_size: '{max_temp_dir_size}'")
            w_cnt = max(1, int(config["global.cpu_max_workers"]))
            if norm_mem_override is not None:
                mem_limit = norm_mem_override
                threads_limit = min(threads_override, w_cnt) if threads_override is not None else (1 if "worker" in context_id.lower() else w_cnt)
            elif "worker" in context_id.lower():
                raw_pt = str(config["engine.max_memory_per_thread"])
                g_gb = _parse_memory_gb(str(config["engine.max_memory_global"]))
                pt_gb = _parse_memory_gb(raw_pt)
                eff_gb = min(pt_gb, g_gb / w_cnt)
                mem_limit = f"{max(256, int(eff_gb * 1024))}MB"
                threads_limit = min(threads_override, w_cnt) if threads_override is not None else 1
            else:
                mem_limit = str(config["engine.max_memory_global"])
                threads_limit = min(threads_override, w_cnt) if threads_override is not None else w_cnt
            tracker = ConnectionTracker()
            with tracker._conn_lock:
                is_active = context_id in tracker.active_connections
            candidate_dir = base_temp_dir / context_id
            if is_active or candidate_dir.exists():
                thread_temp_dir = base_temp_dir / f"{context_id}_{os.getpid()}_{uuid.uuid4().hex[:6]}"
            else:
                thread_temp_dir = candidate_dir
            thread_temp_dir.mkdir(parents=True, exist_ok=True)
            conn.execute(f"PRAGMA temp_directory='{thread_temp_dir.as_posix()}'")
            conn.execute(f"SET max_temp_directory_size='{max_temp_dir_size}'")
            conn.execute(f"PRAGMA memory_limit='{mem_limit}'")
            conn.execute(f"PRAGMA threads={threads_limit}")
            conn.execute("PRAGMA disable_progress_bar")
        if load_spatial:
            with _EXTENSION_LOCK:
                try:
                    conn.execute("LOAD spatial;")
                    _SPATIAL_INSTALLED = True
                except duckdb.Error:
                    if not _SPATIAL_INSTALLED:
                        conn.execute("INSTALL spatial;")
                        _SPATIAL_INSTALLED = True
                    conn.execute("LOAD spatial;")
            conn.execute("SET geometry_always_xy = true;")
    except Exception as e:
        try:
            conn.close()
        finally:
            if thread_temp_dir is not None:
                shutil.rmtree(thread_temp_dir, ignore_errors=True)
        if isinstance(e, KeyError):
            logger.error(f"[GLOBAL-ARC-25] Missing engine configuration: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing engine configuration: {e}") from e
        if isinstance(e, ValueError):
            logger.error(f"[GLOBAL-ARC-23] Invalid engine parameter: {e}")
            raise ValueError(f"[GLOBAL-ARC-23] {e}") from e
        logger.error(f"[GLOBAL-ARC-23] [GLOBAL-ARC-27] DuckDB initialization failed: {e}")
        raise RuntimeError(f"[GLOBAL-ARC-23] [GLOBAL-ARC-27] DuckDB initialization failed: {e}") from e
    return TrackedDuckDBConnection(conn, context_id, thread_temp_dir)  # type: ignore


def enforce_valhalla_off_for_high_ram(
    config: Dict[str, Any],
    memory_limit_gb: float,
    *,
    threshold_gb: float = 64.0,
    max_valhalla_rss_mb: float = 2048.0,
    stats_fetcher: Optional[Callable[[str], Mapping[str, Any]]] = None,
) -> float:
    """[GLOBAL-ARC-23] [GLOBAL-ARC-42] [OPS-VALHALLA-MEM] Fail-Fast guard blocking high-RAM DuckDB stages when Dual-Valhalla holds RSS."""
    try:
        mode = str(config["engine.mode"]).lower()
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-1] [GLOBAL-ARC-25] Missing engine.mode configuration: {e}")
        raise KeyError(f"[GLOBAL-ARC-1] [GLOBAL-ARC-25] Missing engine.mode configuration: {e}") from e
    if mode not in ("memory", "disk"):
        logger.error(f"[GLOBAL-ARC-1] [GLOBAL-ARC-25] Invalid engine.mode='{mode}' (expected 'memory' or 'disk').")
        raise ValueError(f"[GLOBAL-ARC-1] [GLOBAL-ARC-25] Invalid engine.mode='{mode}' (expected 'memory' or 'disk').")
    if mode != "disk" or float(memory_limit_gb) < float(threshold_gb):
        return 0.0
    from core.utils.logging.docker_cgroup_stats import sample_valhalla_cgroup_rss

    snap = sample_valhalla_cgroup_rss(("valhalla", "valhalla-2"), stats_fetcher=stats_fetcher)
    containers = snap["containers"]
    total_mb = sum(
        max(float(containers[svc].get("ram_mb", 0.0)), float(containers[svc].get("ram_anon_mb", 0.0)))
        for svc in ("valhalla", "valhalla-2")
        if svc in containers
    )
    if total_mb > float(max_valhalla_rss_mb):
        logger.error(
            f"[GLOBAL-ARC-23] [OPS-VALHALLA-MEM] High-RAM DuckDB stage ({float(memory_limit_gb):.1f}GB >= {float(threshold_gb):.1f}GB) "
            f"blocked while Dual-Valhalla holds {total_mb:.1f} MB RSS (> {float(max_valhalla_rss_mb):.1f} MB). Run `make valhalla-stop` first."
        )
        raise RuntimeError(
            f"[GLOBAL-ARC-23] [OPS-VALHALLA-MEM] High-RAM DuckDB stage ({float(memory_limit_gb):.1f}GB >= {float(threshold_gb):.1f}GB) "
            f"blocked while Dual-Valhalla holds {total_mb:.1f} MB RSS (> {float(max_valhalla_rss_mb):.1f} MB). Run `make valhalla-stop` first."
        )
    return round(total_mb, 1)


def clean_temp_spill(config: Dict[str, Any]) -> None:
    mode = str(config["engine.mode"]).lower()
    if mode not in ("memory", "disk"):
        raise ValueError(f"[GLOBAL-ARC-1] [GLOBAL-ARC-25] Invalid engine.mode='{mode}' (expected 'memory' or 'disk').")
    if mode == "disk":
        shutil.rmtree(Path(str(config["engine.temp_dir"])), ignore_errors=True)