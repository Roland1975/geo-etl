# core/telemetry_docker.py
# VERSION ID: 09

import json
import logging
import multiprocessing
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
logger = logging.getLogger(__name__)
_DOCKER_SOCK = Path("/var/run/docker.sock")
_STATS_LOCK = threading.Lock()
_DAEMON_STARTED = False
_DAEMON_PID = 0
_LAST_RESET_TS = 0.0
_MEM_SNAPSHOT: Dict[str, Dict[str, float]] = {
    "geo-etl": {"ram_mb": 0.0, "cpu_percent": 0.0, "peak_ram_mb": 0.0, "peak_cpu_percent": 0.0},
    "valhalla": {"ram_mb": 0.0, "cpu_percent": 0.0, "peak_ram_mb": 0.0, "peak_cpu_percent": 0.0},
}
_TICK_HISTORY: Dict[str, List[Tuple[float, float, float]]] = {}
_SLIDING_WINDOW_SEC = 5.0
_SHM_CACHE_PATH = (
    Path("/dev/shm/geo_etl_docker_stats.json")
    if Path("/dev/shm").exists()
    else Path(tempfile.gettempdir()) / "geo_etl_docker_stats.json"
)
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
    for cname in ("geo-etl", "valhalla"):
        if cname == "valhalla":
            s1, s2 = _sample_single_container("valhalla"), _sample_single_container("valhalla-2")
            sample = (
                {
                    "ram_mb": round((s1["ram_mb"] if s1 else 0.0) + (s2["ram_mb"] if s2 else 0.0), 1),
                    "cpu_percent": round((s1["cpu_percent"] if s1 else 0.0) + (s2["cpu_percent"] if s2 else 0.0), 1),
                }
                if (s1 is not None or s2 is not None) else None
            )
        else:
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
        for cname in ("geo-etl", "valhalla"):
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
def format_dual_docker_telemetry() -> str:
    geo, val = get_docker_stats("geo-etl"), get_docker_stats("valhalla")
    g_cpu, g_pk_cpu = geo["cpu_percent"], geo.get("peak_cpu_percent", geo["cpu_percent"])
    g_pk_ram = geo.get("peak_ram_mb", geo["ram_mb"])
    v_cpu, v_pk_cpu = val["cpu_percent"], val.get("peak_cpu_percent", val["cpu_percent"])
    v_pk_ram = val.get("peak_ram_mb", val["ram_mb"])
    return (
        f"geo-etl: {g_cpu:.1f}% ({g_cpu / 100.0:.1f}c, peak: {g_pk_cpu:.1f}% / {g_pk_cpu / 100.0:.1f}c) CPU / "
        f"{geo['ram_mb']:.1f} MB (peak: {g_pk_ram:.1f} MB) | "
        f"valhalla: {v_cpu:.1f}% ({v_cpu / 100.0:.1f}c, peak: {v_pk_cpu:.1f}% / {v_pk_cpu / 100.0:.1f}c) CPU / "
        f"{val['ram_mb']:.1f} MB (peak: {v_pk_ram:.1f} MB)"
    )
