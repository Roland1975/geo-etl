# core/utils/logging/parquet_telemetry_sink.py

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import pyarrow as pa
import pyarrow.parquet as pq

_TELEMETRY_LOCK = threading.RLock()
_HEARTBEAT_BUFFER: List[Dict[str, Any]] = []
_EVENT_BUFFER: List[Dict[str, Any]] = []
_SINK_STATE: Dict[str, Any] = {
    "run_dir": None,
    "t0": 0.0,
    "last_flush_ts": 0.0,
    "stage_id": "GLOBAL",
    "flushed_hb_len": 0,
    "flushed_ev_len": 0,
}

_SPILL_BREAKDOWN_DEFAULTS: Dict[str, Any] = {
    "duckdb_spill_files": 0,
    "duckdb_spill_mb": 0.0,
    "app_chunks_files": 0,
    "app_chunks_mb": 0.0,
}

_HEARTBEAT_SCHEMA = pa.schema(
    [
        ("id", pa.int64()),
        ("ts_utc", pa.string()),
        ("elapsed_s", pa.float64()),
        ("stage_id", pa.string()),
        ("stage_name", pa.string()),
        ("sub_step", pa.string()),
        ("etl_cpu_pct", pa.float64()),
        ("etl_ram_mb", pa.float64()),
        ("valhalla1_cpu_pct", pa.float64()),
        ("valhalla1_ram_mb", pa.float64()),
        ("valhalla2_cpu_pct", pa.float64()),
        ("valhalla2_ram_mb", pa.float64()),
        ("temp_spill_files", pa.int64()),
        ("temp_spill_mb", pa.float64()),
        ("stage_out_files", pa.int64()),
        ("progress_done", pa.int64()),
        ("progress_total", pa.int64()),
        ("rate_req_s", pa.float64()),
        ("etl_ram_anon_mb", pa.float64()),
        ("etl_ram_cache_mb", pa.float64()),
        ("etl_pids", pa.int64()),
        ("valhalla1_ram_anon_mb", pa.float64()),
        ("valhalla1_ram_cache_mb", pa.float64()),
        ("valhalla1_pids", pa.int64()),
        ("valhalla2_ram_anon_mb", pa.float64()),
        ("valhalla2_ram_cache_mb", pa.float64()),
        ("valhalla2_pids", pa.int64()),
        ("tmp_dir_files", pa.int64()),
        ("tmp_dir_mb", pa.float64()),
        ("duckdb_spill_files", pa.int64()),
        ("duckdb_spill_mb", pa.float64()),
        ("app_chunks_files", pa.int64()),
        ("app_chunks_mb", pa.float64()),
    ]
)

_EVENT_SCHEMA = pa.schema(
    [
        ("id", pa.int64()),
        ("ts_utc", pa.string()),
        ("elapsed_s", pa.float64()),
        ("stage_id", pa.string()),
        ("level", pa.string()),
        ("logger_name", pa.string()),
        ("message", pa.string()),
    ]
)


def flush_telemetry_parquets(
    run_dir: Optional[Path] = None, force: bool = False
) -> Tuple[Optional[Path], Optional[Path]]:
    """[GLOBAL-ARC-46] Atomically flushes heartbeat and event buffers to ZSTD Parquet tables."""
    with _TELEMETRY_LOCK:
        target_dir: Optional[Path] = run_dir or _SINK_STATE["run_dir"]
        if target_dir is None:
            return None, None
        logs_dir = target_dir / "logs"
        hb_path = logs_dir / "telemetry_heartbeats.parquet"
        ev_path = logs_dir / "telemetry_events.parquet"
        now_ts = time.time()
        if (
            not force
            and (now_ts - float(_SINK_STATE["last_flush_ts"] or 0.0)) < 10.0
            and hb_path.is_file()
            and ev_path.is_file()
        ):
            return hb_path, ev_path
        logs_dir.mkdir(parents=True, exist_ok=True)
        need_hb = (not hb_path.is_file()) or len(_HEARTBEAT_BUFFER) != int(_SINK_STATE.get("flushed_hb_len", -1))
        need_ev = (not ev_path.is_file()) or len(_EVENT_BUFFER) != int(_SINK_STATE.get("flushed_ev_len", -1))
        if not need_hb and not need_ev:
            _SINK_STATE["last_flush_ts"] = now_ts
            return hb_path, ev_path
        pid_tid = f"{os.getpid()}_{threading.get_ident()}"
        tmp_hb = logs_dir / f".tmp_hb_{pid_tid}.parquet"
        tmp_ev = logs_dir / f".tmp_ev_{pid_tid}.parquet"
        try:
            if need_hb:
                hb_table = pa.Table.from_pylist(list(_HEARTBEAT_BUFFER), schema=_HEARTBEAT_SCHEMA)
                pq.write_table(hb_table, tmp_hb, compression="zstd", row_group_size=100000)
                os.replace(tmp_hb, hb_path)
                _SINK_STATE["flushed_hb_len"] = len(_HEARTBEAT_BUFFER)
            if need_ev:
                ev_table = pa.Table.from_pylist(list(_EVENT_BUFFER), schema=_EVENT_SCHEMA)
                pq.write_table(ev_table, tmp_ev, compression="zstd", row_group_size=100000)
                os.replace(tmp_ev, ev_path)
                _SINK_STATE["flushed_ev_len"] = len(_EVENT_BUFFER)
        except Exception as exc:
            tmp_hb.unlink(missing_ok=True)
            tmp_ev.unlink(missing_ok=True)
            raise RuntimeError(f"[GLOBAL-ARC-46] [GLOBAL-ARC-27] Failed to flush telemetry Parquets: {exc}") from exc
        _SINK_STATE["last_flush_ts"] = now_ts
        return hb_path, ev_path


def init_telemetry_parquet_sink(run_dir: Path) -> Path:
    """[GLOBAL-ARC-46] Initializes per-run ZSTD Parquet telemetry tables in <run_dir>/logs/."""
    with _TELEMETRY_LOCK:
        hb_path = run_dir / "logs" / "telemetry_heartbeats.parquet"
        if _SINK_STATE["run_dir"] != run_dir or not hb_path.is_file():
            _HEARTBEAT_BUFFER.clear()
            _EVENT_BUFFER.clear()
            _SINK_STATE.update(
                {
                    "run_dir": run_dir,
                    "t0": time.time(),
                    "last_flush_ts": 0.0,
                    "stage_id": "GLOBAL",
                    "flushed_hb_len": 0,
                    "flushed_ev_len": 0,
                }
            )
        flush_telemetry_parquets(run_dir, force=True)
        return hb_path


def append_heartbeat_row(
    row: Dict[str, Any], run_dir: Optional[Path] = None, force_flush: bool = False
) -> None:
    """[GLOBAL-ARC-46] Appends a heartbeat record to the buffer and flushes on stage boundary or interval."""
    with _TELEMETRY_LOCK:
        target_dir: Optional[Path] = run_dir or _SINK_STATE["run_dir"]
        if target_dir is None:
            return
        if _SINK_STATE["run_dir"] != target_dir:
            _SINK_STATE["run_dir"] = target_dir
            hb_p = target_dir / "logs" / "telemetry_heartbeats.parquet"
            ev_p = target_dir / "logs" / "telemetry_events.parquet"
            reloaded_hb = pq.read_table(hb_p).to_pylist() if hb_p.is_file() else []
            for rec in reloaded_hb:
                for k, dv in _SPILL_BREAKDOWN_DEFAULTS.items():
                    if k not in rec or rec[k] is None:
                        rec[k] = dv
            _HEARTBEAT_BUFFER[:] = reloaded_hb
            _EVENT_BUFFER[:] = pq.read_table(ev_p).to_pylist() if ev_p.is_file() else []
            _SINK_STATE["flushed_hb_len"] = len(_HEARTBEAT_BUFFER) if hb_p.is_file() else 0
            _SINK_STATE["flushed_ev_len"] = len(_EVENT_BUFFER) if ev_p.is_file() else 0
        row_copy = dict(row)
        for k, dv in _SPILL_BREAKDOWN_DEFAULTS.items():
            if k not in row_copy or row_copy[k] is None:
                row_copy[k] = dv
        row_copy["id"] = len(_HEARTBEAT_BUFFER) + 1
        _HEARTBEAT_BUFFER.append(row_copy)
        sub_step = str(row_copy.get("sub_step") or "")
        flush_telemetry_parquets(
            target_dir,
            force=force_flush or sub_step in ("STAGE_START", "STAGE_END"),
        )


class ParquetRunEventHandler(logging.Handler):
    """[GLOBAL-ARC-46] Logging handler capturing all structured INFO/WARNING/ERROR events into telemetry_events.parquet."""

    def emit(self, record: logging.LogRecord) -> None:
        if _SINK_STATE["run_dir"] is None:
            return
        clean_msg = re.sub(r"\x1b\[[0-9;]*m", "", record.getMessage()).strip()
        if not clean_msg:
            return
        with _TELEMETRY_LOCK:
            t0 = float(_SINK_STATE["t0"] or time.time())
            ev_row: Dict[str, Any] = {
                "id": len(_EVENT_BUFFER) + 1,
                "ts_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "elapsed_s": round(max(0.0, time.time() - t0), 2),
                "stage_id": str(_SINK_STATE["stage_id"] or "GLOBAL"),
                "level": str(record.levelname),
                "logger_name": str(record.name),
                "message": clean_msg,
            }
            _EVENT_BUFFER.append(ev_row)
            should_flush = (
                record.levelno >= logging.ERROR
                or "STARTING GEO ETL DAG DISPATCHER" in clean_msg
                or "ETL DAG PIPELINE FINISHED" in clean_msg
                or "ETL PIPELINE ABORTED" in clean_msg
                or "[TELEMETRY SUMMARY]" in clean_msg
            )
            flush_telemetry_parquets(force=should_flush)
