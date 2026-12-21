# core/telemetry_docker.py

from datetime import datetime, timezone
import json
import logging
import math
import multiprocessing
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from core.utils.logging.docker_cgroup_stats import extract_cgroup_container_metrics, scan_dir_footprint
from core.utils.logging.parquet_telemetry_sink import (
    _HEARTBEAT_BUFFER, _SINK_STATE, _TELEMETRY_LOCK,
    append_heartbeat_row, flush_telemetry_parquets, init_telemetry_parquet_sink,
)

logger = logging.getLogger(__name__)
_CONTAINERS: Tuple[str, str, str] = ("geo-etl", "valhalla", "valhalla-2")
_DOCKER_SOCK = Path("/var/run/docker.sock")
_STATS_LOCK = threading.Lock()
_DAEMON_STARTED = False
_DAEMON_PID = 0
_LAST_RESET_TS = 0.0
_ACTIVE_RUN_DIR: Optional[Path] = None
_ACTIVE_STAGE_CTX: Dict[str, Any] = {"stage_id": "", "stage_name": "", "t0": 0.0}
_ACTIVE_SUBSTEP_STACK: List[Tuple[str, str, Optional[Any], float]] = []
_TMP_DIR_ROOT = Path("tmp")
_APP_WORKSPACE_MARKER = ".app_workspace"
_APP_CHUNK_DIR_PREFIXES: Tuple[str, ...] = ("gtfs_patched_", "gtfs_qcheck_", "infra_prep_")
_DEFAULT_STAT: Dict[str, float] = {"ram_mb": 0.0, "ram_anon_mb": 0.0, "ram_cache_mb": 0.0, "pids": 0.0, "cpu_percent": 0.0, "peak_ram_mb": 0.0, "peak_cpu_percent": 0.0}
_MEM_SNAPSHOT: Dict[str, Dict[str, float]] = {c: dict(_DEFAULT_STAT) for c in _CONTAINERS}
_TICK_HISTORY: Dict[str, List[Tuple[float, float, float]]] = {}
_SLIDING_WINDOW_SEC = 5.0
_SHM_CACHE_PATH = Path("/dev/shm/geo_etl_docker_stats.json") if Path("/dev/shm").exists() else (Path(tempfile.gettempdir()) / "geo_etl_docker_stats.json")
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
    mem_m = extract_cgroup_container_metrics(stats)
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
    return {"ram_mb": mem_m["ram_mb"], "ram_anon_mb": mem_m["ram_anon_mb"], "ram_cache_mb": mem_m["ram_cache_mb"], "pids": mem_m["pids"], "cpu_percent": round(cpu_pct, 1)}
def _refresh_all_containers_once() -> None:
    updated: Dict[str, Any] = {"timestamp": time.time(), "reset_ts": _LAST_RESET_TS}
    for cname in _CONTAINERS:
        sample = _sample_single_container(cname)
        prev = _MEM_SNAPSHOT[cname]
        if sample is not None:
            cur_ram, cur_cpu = sample["ram_mb"], sample["cpu_percent"]
            pk_ram = max(float(prev.get("peak_ram_mb", 0.0)), cur_ram)
            pk_cpu = max(float(prev.get("peak_cpu_percent", 0.0)), cur_cpu)
            _MEM_SNAPSHOT[cname] = {"ram_mb": cur_ram, "ram_anon_mb": sample["ram_anon_mb"], "ram_cache_mb": sample["ram_cache_mb"], "pids": sample["pids"], "cpu_percent": cur_cpu, "peak_ram_mb": round(pk_ram, 1), "peak_cpu_percent": round(pk_cpu, 1)}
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
    if multiprocessing.current_process().name != "MainProcess" or (_DAEMON_STARTED and _DAEMON_PID == os.getpid()):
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
    default_stat = dict(_DEFAULT_STAT)
    if _DAEMON_STARTED and _DAEMON_PID == os.getpid():
        return _MEM_SNAPSHOT.get(container_name, default_stat)
    if _SHM_CACHE_PATH.is_file():
        try:
            raw = _SHM_CACHE_PATH.read_text(encoding="utf-8").strip()
            data = json.loads(raw) if raw else {}
            if time.time() - float(data.get("timestamp", 0.0)) < 5.0 and isinstance(data.get(container_name), dict):
                c = data[container_name]
                rm, cp = float(c.get("ram_mb", 0.0)), float(c.get("cpu_percent", 0.0))
                return {"ram_mb": rm, "ram_anon_mb": float(c.get("ram_anon_mb", 0.0)), "ram_cache_mb": float(c.get("ram_cache_mb", 0.0)), "pids": float(c.get("pids", 0.0)), "cpu_percent": cp, "peak_ram_mb": float(c.get("peak_ram_mb", rm)), "peak_cpu_percent": float(c.get("peak_cpu_percent", cp))}
        except (OSError, ValueError) as e:
            logger.debug(f"Telemetry shm read skipped: {e}")
    _ensure_telemetry_daemon()
    return _MEM_SNAPSHOT.get(container_name, default_stat)
def init_telemetry_db(run_dir: Path) -> Path:
    """[GLOBAL-ARC-46] Initializes per-run Parquet ZSTD telemetry tables (<run_dir>/logs/telemetry_*.parquet)."""
    global _ACTIVE_RUN_DIR
    _ACTIVE_RUN_DIR = run_dir
    hb_path = init_telemetry_parquet_sink(run_dir)
    _ensure_telemetry_daemon()
    return hb_path
def _resolve_active_run_dir(run_dir: Optional[Path] = None) -> Optional[Path]:
    if run_dir is not None and run_dir.is_dir():
        return run_dir
    if _ACTIVE_RUN_DIR is not None and _ACTIVE_RUN_DIR.is_dir():
        return _ACTIVE_RUN_DIR
    from config.settings import CONFIG
    from core.utils.dag.dag_registry import get_dag_spec, list_registered_dags

    prefixes = tuple(f"{get_dag_spec(CONFIG, d)['prefix']}_" for d in list_registered_dags(CONFIG))
    run_cands = [
        Path(getattr(h, "baseFilename", "")).parent
        for h in logging.getLogger().handlers
        if isinstance(h, logging.FileHandler) and Path(getattr(h, "baseFilename", "")).parent.name.startswith(prefixes)
    ]
    if run_cands and run_cands[-1].is_dir():
        return run_cands[-1]
    if "global.active_run_dir" in CONFIG and str(CONFIG["global.active_run_dir"]).strip():
        cand = Path(str(CONFIG["global.active_run_dir"]).strip())
        if cand.is_dir():
            return cand
    return None
def scan_temp_spill_breakdown(root_path: Path) -> Tuple[int, float, int, float, int, float]:
    """[GLOBAL-ARC-46] Dissociates DuckDB engine spill vs app_chunks workspaces under engine.temp_dir."""
    if not root_path.is_dir():
        return 0, 0.0, 0, 0.0, 0, 0.0
    cnt = [0, 0, 0, 0]
    try:
        with os.scandir(root_path) as it:
            entries = list(it)
    except OSError:
        return 0, 0.0, 0, 0.0, 0, 0.0
    for e in entries:
        try:
            if e.is_dir(follow_symlinks=False):
                off = 2 if ((Path(e.path) / _APP_WORKSPACE_MARKER).is_file() or e.name.startswith(_APP_CHUNK_DIR_PREFIXES)) else 0
                stack: List[str] = [e.path]
                while stack:
                    try:
                        with os.scandir(stack.pop()) as sub_it:
                            sub_entries = list(sub_it)
                    except OSError:
                        continue
                    for f in sub_entries:
                        try:
                            if f.is_dir(follow_symlinks=False):
                                stack.append(f.path)
                            elif f.is_file(follow_symlinks=False) and f.name != _APP_WORKSPACE_MARKER:
                                cnt[off], cnt[off + 1] = cnt[off] + 1, cnt[off + 1] + f.stat(follow_symlinks=False).st_size
                        except OSError:
                            continue
            elif e.is_file(follow_symlinks=False) and e.name != _APP_WORKSPACE_MARKER:
                cnt[0], cnt[1] = cnt[0] + 1, cnt[1] + e.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    ddb_mb, app_mb = round(cnt[1] / 1048576.0, 2), round(cnt[3] / 1048576.0, 2)
    return cnt[0] + cnt[2], round(ddb_mb + app_mb, 2), cnt[0], ddb_mb, cnt[2], app_mb
def record_heartbeat_parquet(
    stage_id: str, stage_name: str, sub_step: str, elapsed_s: float, tracker: Optional[Any] = None, run_dir: Optional[Path] = None
) -> None:
    """[GLOBAL-ARC-46] Persists a 3-container + IO + ProgressTracker heartbeat row into telemetry_heartbeats.parquet."""
    active_run_dir = _resolve_active_run_dir(run_dir)
    if active_run_dir is None:
        return
    ctx_sid, ctx_sname = str(_ACTIVE_STAGE_CTX.get("stage_id") or ""), str(_ACTIVE_STAGE_CTX.get("stage_name") or "")
    if ctx_sid and stage_id != ctx_sid:
        eff_stage_id, eff_stage_name, eff_sub_step = ctx_sid, ctx_sname or ctx_sid, f"[{stage_id}] {sub_step}"
    elif ctx_sid:
        eff_stage_id, eff_stage_name, eff_sub_step = ctx_sid, ctx_sname or stage_name or ctx_sid, sub_step
    else:
        eff_stage_id, eff_stage_name, eff_sub_step = stage_id, stage_name or stage_id, sub_step
    g, v1, v2 = get_docker_stats("geo-etl"), get_docker_stats("valhalla"), get_docker_stats("valhalla-2")
    try:
        from config.settings import CONFIG
        sp_cnt, sp_mb, ddb_cnt, ddb_mb, app_cnt, app_mb = scan_temp_spill_breakdown(Path(str(CONFIG["engine.temp_dir"]).strip()))
        tmp_cnt, tmp_mb = scan_dir_footprint(_TMP_DIR_ROOT)
        stg_dirs = list(active_run_dir.glob(f"*_{eff_stage_id}")) or [active_run_dir / eff_stage_id]
        out_files = [f for d in stg_dirs if d.is_dir() for f in d.rglob("*") if f.is_file()]
        prog_done, prog_total, rate_req_s = None, None, None
        if tracker is not None and all(hasattr(tracker, a) for a in ("done", "total", "start_time")):
            prog_done, prog_total = int(getattr(tracker, "done")), int(getattr(tracker, "total"))
            rate_req_s = round(prog_done / max(0.001, time.time() - float(getattr(tracker, "start_time"))), 2)
        row_dict: Dict[str, Any] = {
            "ts_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "elapsed_s": round(float(elapsed_s), 2), "stage_id": eff_stage_id, "stage_name": eff_stage_name, "sub_step": eff_sub_step,
            "etl_cpu_pct": float(g["cpu_percent"]), "etl_ram_mb": float(g["ram_mb"]),
            "valhalla1_cpu_pct": float(v1["cpu_percent"]), "valhalla1_ram_mb": float(v1["ram_mb"]),
            "valhalla2_cpu_pct": float(v2["cpu_percent"]), "valhalla2_ram_mb": float(v2["ram_mb"]),
            "temp_spill_files": sp_cnt, "temp_spill_mb": sp_mb, "stage_out_files": len(out_files),
            "progress_done": prog_done, "progress_total": prog_total, "rate_req_s": rate_req_s,
            "etl_ram_anon_mb": float(g.get("ram_anon_mb", 0.0)), "etl_ram_cache_mb": float(g.get("ram_cache_mb", 0.0)), "etl_pids": int(g.get("pids", 0)),
            "valhalla1_ram_anon_mb": float(v1.get("ram_anon_mb", 0.0)), "valhalla1_ram_cache_mb": float(v1.get("ram_cache_mb", 0.0)), "valhalla1_pids": int(v1.get("pids", 0)),
            "valhalla2_ram_anon_mb": float(v2.get("ram_anon_mb", 0.0)), "valhalla2_ram_cache_mb": float(v2.get("ram_cache_mb", 0.0)), "valhalla2_pids": int(v2.get("pids", 0)),
            "tmp_dir_files": tmp_cnt, "tmp_dir_mb": tmp_mb,
            "duckdb_spill_files": ddb_cnt, "duckdb_spill_mb": ddb_mb, "app_chunks_files": app_cnt, "app_chunks_mb": app_mb,
        }
        append_heartbeat_row(row_dict, run_dir=active_run_dir, force_flush=(eff_sub_step in ("STAGE_START", "STAGE_END")))
    except OSError as err:
        logger.debug(f"[GLOBAL-ARC-46] Parquet heartbeat record skipped for {eff_stage_id}: {err}")
def format_stage_initial_telemetry(stage_id: str, stage_name: str = "", run_dir: Optional[Path] = None) -> str:
    """[GLOBAL-ARC-46] Records STAGE_START in telemetry_heartbeats.parquet and formats initial 3-container telemetry line."""
    _ACTIVE_STAGE_CTX.update({"stage_id": stage_id, "stage_name": stage_name or stage_id, "t0": time.time()})
    with _TELEMETRY_LOCK:
        _SINK_STATE["stage_id"] = stage_id
    g, v1, v2 = get_docker_stats("geo-etl"), get_docker_stats("valhalla"), get_docker_stats("valhalla-2")
    record_heartbeat_parquet(stage_id, stage_name or stage_id, "STAGE_START", 0.0, run_dir=run_dir)
    return f"   🟢 [TELEMETRY START] [{stage_id}] geo-etl: {g['cpu_percent']:.1f}% CPU / {g['ram_mb']:.1f} MB | valhalla: {v1['cpu_percent']:.1f}% CPU / {v1['ram_mb']:.1f} MB | valhalla-2: {v2['cpu_percent']:.1f}% CPU / {v2['ram_mb']:.1f} MB"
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
    record_heartbeat_parquet(stage_id, stage_name or stage_id, "STAGE_END", round(time.time() - t0, 2), run_dir=run_dir)
    active_run_dir = _resolve_active_run_dir(run_dir)
    with _TELEMETRY_LOCK:
        rows: List[Tuple[float, float, float, float, float, float]] = [
            (float(r["etl_cpu_pct"]), float(r["etl_ram_mb"]), float(r["valhalla1_cpu_pct"]), float(r["valhalla1_ram_mb"]), float(r["valhalla2_cpu_pct"]), float(r["valhalla2_ram_mb"]))
            for r in _HEARTBEAT_BUFFER if str(r.get("stage_id")) == stage_id
        ]
        _ACTIVE_STAGE_CTX["stage_id"] = ""
        _SINK_STATE["stage_id"] = "GLOBAL"
        flush_telemetry_parquets(active_run_dir, force=True)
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
