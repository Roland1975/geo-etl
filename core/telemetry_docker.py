# core/telemetry_docker.py
# VERSION ID: 10

from datetime import datetime, timezone
import json
import logging
import math
import multiprocessing
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
logger = logging.getLogger(__name__)
_CONTAINERS: Tuple[str, str, str] = ("geo-etl", "valhalla", "valhalla-2")
_DOCKER_SOCK = Path("/var/run/docker.sock")
_STATS_LOCK = threading.Lock()
_SQLITE_LOCK = threading.Lock()
_DAEMON_STARTED = False
_DAEMON_PID = 0
_LAST_RESET_TS = 0.0
_ACTIVE_RUN_DIR: Optional[Path] = None
_ACTIVE_STAGE_CTX: Dict[str, Any] = {"stage_id": "", "stage_name": "", "t0": 0.0}
_ACTIVE_SUBSTEP_STACK: List[Tuple[str, str, Optional[Any]]] = []
_MEM_SNAPSHOT: Dict[str, Dict[str, float]] = {
    "geo-etl": {"ram_mb": 0.0, "cpu_percent": 0.0, "peak_ram_mb": 0.0, "peak_cpu_percent": 0.0},
    "valhalla": {"ram_mb": 0.0, "cpu_percent": 0.0, "peak_ram_mb": 0.0, "peak_cpu_percent": 0.0},
    "valhalla-2": {"ram_mb": 0.0, "cpu_percent": 0.0, "peak_ram_mb": 0.0, "peak_cpu_percent": 0.0},
}
_TICK_HISTORY: Dict[str, List[Tuple[float, float, float]]] = {}
_SLIDING_WINDOW_SEC = 5.0
_SHM_CACHE_PATH = (
    Path("/dev/shm/geo_etl_docker_stats.json")
    if Path("/dev/shm").exists()
    else Path(tempfile.gettempdir()) / "geo_etl_docker_stats.json"
)
_CREATE_HEARTBEATS_SQL = (
    "CREATE TABLE IF NOT EXISTS heartbeats ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT, elapsed_s REAL, "
    "stage_id TEXT, stage_name TEXT, sub_step TEXT, "
    "etl_cpu_pct REAL, etl_ram_mb REAL, "
    "valhalla1_cpu_pct REAL, valhalla1_ram_mb REAL, "
    "valhalla2_cpu_pct REAL, valhalla2_ram_mb REAL, "
    "temp_spill_files INTEGER, temp_spill_mb REAL, stage_out_files INTEGER, "
    "progress_done INTEGER, progress_total INTEGER, rate_req_s REAL)"
)
_CREATE_HB_IDX_SQL = "CREATE INDEX IF NOT EXISTS idx_heartbeats_stage_ts ON heartbeats(stage_id, ts_utc)"
def _fetch_raw_container_stats(target_id: str) -> Dict[str, Any]:
    """[GLOBAL-ARC-46] Non-blocking one-shot HTTP/1.0 query on /var/run/docker.sock."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2.0)
    try:
        sock.connect(_DOCKER_SOCK.as_posix())
        req = f"GET /containers/{target_id}/stats?stream=false&one-shot=true HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        sock.sendall(req.encode("utf-8"))
        chunks: List[bytes] = []
        while True:
            data = sock.recv(8192)
            if not data:
                break
            chunks.append(data)
    finally:
        sock.close()
    parts = b"".join(chunks).split(b"\r\n\r\n", 1)
    if len(parts) < 2 or "200 OK" not in parts[0].decode("utf-8", errors="ignore"):
        raise ValueError(f"[GLOBAL-ARC-46] Docker API non-200 status for {target_id}")
    return json.loads(parts[1].decode("utf-8", errors="ignore").strip())
def _sample_single_container(container_name: str) -> Optional[Dict[str, float]]:
    if not _DOCKER_SOCK.exists():
        return None
    try:
        stats = _fetch_raw_container_stats(container_name)
    except (OSError, ValueError):
        if container_name != "geo-etl":
            return None
        try:
            stats = _fetch_raw_container_stats(socket.gethostname())
        except (OSError, ValueError):
            return None
    mem_stats = stats.get("memory_stats", {})
    mem_in = mem_stats.get("stats", {})
    cache = float(mem_in.get("inactive_file", mem_in.get("cache", 0.0)))
    ram_mb = max(0.0, float(mem_stats.get("usage", 0.0)) - cache) / (1024.0 * 1024.0)
    cpu_stats = stats.get("cpu_stats", {})
    cpu_u = cpu_stats.get("cpu_usage", {})
    cpu_total, sys_total = float(cpu_u.get("total_usage", 0.0)), float(cpu_stats.get("system_cpu_usage", 0.0))
    online_cpus = cpu_stats.get("online_cpus") or len(cpu_u.get("percpu_usage", [])) or 1
    now_ts = time.time()
    hist = _TICK_HISTORY.setdefault(container_name, [])
    hist.append((now_ts, cpu_total, sys_total))
    while len(hist) > 2 and (now_ts - hist[0][0]) > _SLIDING_WINDOW_SEC:
        hist.pop(0)
    _, prev_cpu, prev_sys = hist[0] if len(hist) > 1 else (now_ts, 0.0, 0.0)
    cpu_pct = (((cpu_total - prev_cpu) / (sys_total - prev_sys)) * float(online_cpus) * 100.0) if (prev_sys > 0.0 and sys_total > prev_sys and cpu_total >= prev_cpu) else 0.0
    return {"ram_mb": round(ram_mb, 1), "cpu_percent": round(cpu_pct, 1)}
def _refresh_all_containers_once() -> None:
    updated: Dict[str, Any] = {"timestamp": time.time(), "reset_ts": _LAST_RESET_TS}
    for cname in _CONTAINERS:
        sample = _sample_single_container(cname)
        prev = _MEM_SNAPSHOT[cname]
        if sample is not None:
            cur_ram, cur_cpu = sample["ram_mb"], sample["cpu_percent"]
            pk_ram = max(float(prev.get("peak_ram_mb", 0.0)), cur_ram)
            pk_cpu = max(float(prev.get("peak_cpu_percent", 0.0)), cur_cpu)
            _MEM_SNAPSHOT[cname] = {
                "ram_mb": cur_ram, "cpu_percent": cur_cpu,
                "peak_ram_mb": round(pk_ram, 1), "peak_cpu_percent": round(pk_cpu, 1),
            }
        updated[cname] = _MEM_SNAPSHOT[cname]
    try:
        _SHM_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = _SHM_CACHE_PATH.with_suffix(f".tmp.{os.getpid()}")
        tmp_path.write_text(json.dumps(updated), encoding="utf-8")
        os.replace(tmp_path, _SHM_CACHE_PATH)
    except OSError as e:
        logger.debug(f"Telemetry shm update skipped: {e}")
def reset_docker_peaks() -> None:
    """[GLOBAL-ARC-46] Resets peak CPU and RAM counters to current instantaneous values."""
    global _LAST_RESET_TS
    with _STATS_LOCK:
        _LAST_RESET_TS = time.time()
        for cname in _CONTAINERS:
            cur = _MEM_SNAPSHOT[cname]
            cur["peak_ram_mb"] = float(cur.get("ram_mb", 0.0))
            cur["peak_cpu_percent"] = float(cur.get("cpu_percent", 0.0))
def _telemetry_daemon_loop() -> None:
    while True:
        _refresh_all_containers_once()
        time.sleep(1.0)
def _ensure_telemetry_daemon() -> None:
    """[GLOBAL-ARC-46] Starts a single background daemon thread strictly in MainProcess."""
    global _DAEMON_STARTED, _DAEMON_PID
    if multiprocessing.current_process().name != "MainProcess":
        return
    if _DAEMON_STARTED and _DAEMON_PID == os.getpid():
        return
    with _STATS_LOCK:
        if _DAEMON_STARTED and _DAEMON_PID == os.getpid():
            return
        _refresh_all_containers_once()
        time.sleep(0.05)
        _refresh_all_containers_once()
        threading.Thread(target=_telemetry_daemon_loop, name="docker_telemetry", daemon=True).start()
        _DAEMON_STARTED, _DAEMON_PID = True, os.getpid()
def get_docker_stats(container_name: str = "valhalla") -> Dict[str, float]:
    default_stat = {"ram_mb": 0.0, "cpu_percent": 0.0, "peak_ram_mb": 0.0, "peak_cpu_percent": 0.0}
    if _DAEMON_STARTED and _DAEMON_PID == os.getpid():
        return _MEM_SNAPSHOT.get(container_name, default_stat)
    if _SHM_CACHE_PATH.is_file():
        try:
            raw = _SHM_CACHE_PATH.read_text(encoding="utf-8").strip()
            data = json.loads(raw) if raw else {}
            if time.time() - float(data.get("timestamp", 0.0)) < 5.0 and isinstance(data.get(container_name), dict):
                c = data[container_name]
                rm, cp = float(c.get("ram_mb", 0.0)), float(c.get("cpu_percent", 0.0))
                return {
                    "ram_mb": rm, "cpu_percent": cp,
                    "peak_ram_mb": float(c.get("peak_ram_mb", rm)),
                    "peak_cpu_percent": float(c.get("peak_cpu_percent", cp)),
                }
        except (OSError, ValueError) as e:
            logger.debug(f"Telemetry shm read skipped: {e}")
    _ensure_telemetry_daemon()
    return _MEM_SNAPSHOT.get(container_name, default_stat)
def get_system_cpu() -> float:
    return float(get_docker_stats("geo-etl").get("cpu_percent", 0.0))
def _fmt_container_stat(cname: str) -> str:
    st = get_docker_stats(cname)
    cpu, pk_cpu = st["cpu_percent"], st.get("peak_cpu_percent", st["cpu_percent"])
    ram, pk_ram = st["ram_mb"], st.get("peak_ram_mb", st["ram_mb"])
    return (
        f"{cname}: {cpu:.1f}% ({cpu / 100.0:.1f}c, peak: {pk_cpu:.1f}% / {pk_cpu / 100.0:.1f}c) CPU / "
        f"{ram:.1f} MB (peak: {pk_ram:.1f} MB)"
    )
def format_dual_docker_telemetry() -> str:
    return " | ".join(_fmt_container_stat(c) for c in _CONTAINERS)
def _init_db_unlocked(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path.as_posix(), timeout=10.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(_CREATE_HEARTBEATS_SQL)
        conn.execute(_CREATE_HB_IDX_SQL)
        conn.commit()
    finally:
        conn.close()
def init_telemetry_db(run_dir: Path) -> Path:
    """[GLOBAL-ARC-46] Initializes per-run SQLite WAL telemetry database (<run_dir>/logs/telemetry.sqlite)."""
    global _ACTIVE_RUN_DIR
    _ACTIVE_RUN_DIR = run_dir
    db_path = run_dir / "logs" / "telemetry.sqlite"
    with _SQLITE_LOCK:
        _init_db_unlocked(db_path)
    _ensure_telemetry_daemon()
    return db_path
def _resolve_active_run_dir(run_dir: Optional[Path] = None) -> Optional[Path]:
    if run_dir is not None and run_dir.is_dir():
        return run_dir
    if _ACTIVE_RUN_DIR is not None and _ACTIVE_RUN_DIR.is_dir():
        return _ACTIVE_RUN_DIR
    run_cands = [
        Path(getattr(h, "baseFilename", "")).parent
        for h in logging.getLogger().handlers
        if isinstance(h, logging.FileHandler)
        and Path(getattr(h, "baseFilename", "")).parent.name.startswith("ISO_")
    ]
    if run_cands and run_cands[-1].is_dir():
        return run_cands[-1]
    from config.settings import CONFIG
    if "global.active_run_dir" in CONFIG and str(CONFIG["global.active_run_dir"]).strip():
        cand = Path(str(CONFIG["global.active_run_dir"]).strip())
        if cand.is_dir():
            return cand
    return None
def record_heartbeat_sqlite(
    stage_id: str,
    stage_name: str,
    sub_step: str,
    elapsed_s: float,
    tracker: Optional[Any] = None,
    run_dir: Optional[Path] = None,
) -> None:
    """[GLOBAL-ARC-46] Persists a 3-container + IO + ProgressTracker heartbeat row into telemetry.sqlite."""
    active_run_dir = _resolve_active_run_dir(run_dir)
    if active_run_dir is None:
        return
    ctx_sid = str(_ACTIVE_STAGE_CTX.get("stage_id") or "")
    ctx_sname = str(_ACTIVE_STAGE_CTX.get("stage_name") or "")
    if ctx_sid and stage_id != ctx_sid:
        eff_stage_id, eff_stage_name, eff_sub_step = ctx_sid, ctx_sname or ctx_sid, f"[{stage_id}] {sub_step}"
    elif ctx_sid:
        eff_stage_id, eff_stage_name, eff_sub_step = ctx_sid, ctx_sname or stage_name or ctx_sid, sub_step
    else:
        eff_stage_id, eff_stage_name, eff_sub_step = stage_id, stage_name or stage_id, sub_step
    g, v1, v2 = get_docker_stats("geo-etl"), get_docker_stats("valhalla"), get_docker_stats("valhalla-2")
    try:
        from config.settings import CONFIG
        spill_root = (
            Path(str(CONFIG["engine.temp_dir"]).strip())
            if ("engine.temp_dir" in CONFIG and str(CONFIG["engine.temp_dir"]).strip())
            else Path("data/temp_spill")
        )
        sp_files = [f for f in spill_root.rglob("*") if f.is_file()] if spill_root.is_dir() else []
        sp_mb = round(sum(f.stat().st_size for f in sp_files) / (1024.0 * 1024.0), 2)
        stg_dirs = list(active_run_dir.glob(f"*_{eff_stage_id}")) or [active_run_dir / eff_stage_id]
        out_files = [f for d in stg_dirs if d.is_dir() for f in d.rglob("*") if f.is_file()]
        prog_done: Optional[int] = None
        prog_total: Optional[int] = None
        rate_req_s: Optional[float] = None
        if tracker is not None and all(hasattr(tracker, a) for a in ("done", "total", "start_time")):
            prog_done, prog_total = int(getattr(tracker, "done")), int(getattr(tracker, "total"))
            rate_req_s = round(prog_done / max(0.001, time.time() - float(getattr(tracker, "start_time"))), 2)
        ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        db_path = active_run_dir / "logs" / "telemetry.sqlite"
        insert_sql = (
            "INSERT INTO heartbeats ("
            "ts_utc, elapsed_s, stage_id, stage_name, sub_step, "
            "etl_cpu_pct, etl_ram_mb, valhalla1_cpu_pct, valhalla1_ram_mb, valhalla2_cpu_pct, valhalla2_ram_mb, "
            "temp_spill_files, temp_spill_mb, stage_out_files, progress_done, progress_total, rate_req_s"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        with _SQLITE_LOCK:
            if not db_path.is_file():
                _init_db_unlocked(db_path)
            conn = sqlite3.connect(db_path.as_posix(), timeout=10.0)
            try:
                conn.execute(
                    insert_sql,
                    (
                        ts_utc, round(float(elapsed_s), 2), eff_stage_id, eff_stage_name, eff_sub_step,
                        float(g["cpu_percent"]), float(g["ram_mb"]),
                        float(v1["cpu_percent"]), float(v1["ram_mb"]),
                        float(v2["cpu_percent"]), float(v2["ram_mb"]),
                        len(sp_files), sp_mb, len(out_files), prog_done, prog_total, rate_req_s,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
    except (OSError, sqlite3.Error) as err:
        logger.debug(f"[GLOBAL-ARC-46] SQLite heartbeat record skipped for {eff_stage_id}: {err}")
def format_stage_initial_telemetry(stage_id: str, stage_name: str = "", run_dir: Optional[Path] = None) -> str:
    """[GLOBAL-ARC-46] Records STAGE_START in telemetry.sqlite and formats initial 3-container telemetry line."""
    _ACTIVE_STAGE_CTX.update({"stage_id": stage_id, "stage_name": stage_name or stage_id, "t0": time.time()})
    g, v1, v2 = get_docker_stats("geo-etl"), get_docker_stats("valhalla"), get_docker_stats("valhalla-2")
    record_heartbeat_sqlite(stage_id, stage_name or stage_id, "STAGE_START", 0.0, run_dir=run_dir)
    return (
        f"   🟢 [TELEMETRY START] [{stage_id}] "
        f"geo-etl: {g['cpu_percent']:.1f}% CPU / {g['ram_mb']:.1f} MB | "
        f"valhalla: {v1['cpu_percent']:.1f}% CPU / {v1['ram_mb']:.1f} MB | "
        f"valhalla-2: {v2['cpu_percent']:.1f}% CPU / {v2['ram_mb']:.1f} MB"
    )
def _calc_series_stats(vals: List[float]) -> Tuple[float, float, float, float]:
    if not vals:
        return 0.0, 0.0, 0.0, 0.0
    n = float(len(vals))
    mean_v = sum(vals) / n
    std_v = math.sqrt(sum((x - mean_v) ** 2 for x in vals) / n)
    return min(vals), max(vals), mean_v, std_v
def format_stage_summary_telemetry(stage_id: str, stage_name: str = "", run_dir: Optional[Path] = None) -> str:
    """[GLOBAL-ARC-46] Records STAGE_END and formats min/max/mean/std CPU & RAM across all 3 containers."""
    t0 = float(_ACTIVE_STAGE_CTX.get("t0") or time.time())
    record_heartbeat_sqlite(stage_id, stage_name or stage_id, "STAGE_END", round(time.time() - t0, 2), run_dir=run_dir)
    _ACTIVE_STAGE_CTX["stage_id"] = ""
    active_run_dir = _resolve_active_run_dir(run_dir)
    rows: List[Tuple[float, float, float, float, float, float]] = []
    if active_run_dir is not None and (active_run_dir / "logs" / "telemetry.sqlite").is_file():
        db_path = active_run_dir / "logs" / "telemetry.sqlite"
        sel_sql = (
            "SELECT etl_cpu_pct, etl_ram_mb, valhalla1_cpu_pct, valhalla1_ram_mb, "
            "valhalla2_cpu_pct, valhalla2_ram_mb FROM heartbeats WHERE stage_id = ? ORDER BY id ASC"
        )
        try:
            with _SQLITE_LOCK:
                conn = sqlite3.connect(db_path.as_posix(), timeout=10.0)
                try:
                    rows = conn.execute(sel_sql, (stage_id,)).fetchall()
                finally:
                    conn.close()
        except (OSError, sqlite3.Error) as err:
            logger.debug(f"[GLOBAL-ARC-46] SQLite summary query skipped for {stage_id}: {err}")
    if not rows:
        g, v1, v2 = get_docker_stats("geo-etl"), get_docker_stats("valhalla"), get_docker_stats("valhalla-2")
        rows = [(g["cpu_percent"], g["ram_mb"], v1["cpu_percent"], v1["ram_mb"], v2["cpu_percent"], v2["ram_mb"])]
    lines = [f"   📈 [TELEMETRY SUMMARY] [{stage_id}] (samples={len(rows)}):"]
    for idx, cname in enumerate(_CONTAINERS):
        c_min, c_max, c_mean, c_std = _calc_series_stats([float(r[idx * 2]) for r in rows])
        r_min, r_max, r_mean, r_std = _calc_series_stats([float(r[idx * 2 + 1]) for r in rows])
        lines.append(
            f"      - {cname:<10} | CPU (%): min={c_min:.1f}, max={c_max:.1f}, mean={c_mean:.1f}, std={c_std:.1f} | "
            f"RAM (MB): min={r_min:.1f}, max={r_max:.1f}, mean={r_mean:.1f}, std={r_std:.1f}"
        )
    return "\n".join(lines)
