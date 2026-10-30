# core/telemetry_docker.py
# VERSION ID: 05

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
_MEM_SNAPSHOT: Dict[str, Dict[str, float]] = {
    "geo-etl": {"ram_mb": 0.0, "cpu_percent": 0.0},
    "valhalla": {"ram_mb": 0.0, "cpu_percent": 0.0},
}
_PREV_TICKS: Dict[str, Tuple[float, float]] = {}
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
    usage = float(mem_stats.get("usage", 0.0))
    mem_in = mem_stats.get("stats", {})
    cache = float(mem_in.get("inactive_file", mem_in.get("cache", 0.0)))
    ram_mb = max(0.0, usage - cache) / (1024.0 * 1024.0)

    cpu_stats = stats.get("cpu_stats", {})
    cpu_u = cpu_stats.get("cpu_usage", {})
    cpu_total, sys_total = float(cpu_u.get("total_usage", 0.0)), float(cpu_stats.get("system_cpu_usage", 0.0))
    online_cpus = cpu_stats.get("online_cpus") or len(cpu_u.get("percpu_usage", [])) or 1
    prev_cpu, prev_sys = _PREV_TICKS.get(container_name, (0.0, 0.0))
    _PREV_TICKS[container_name] = (cpu_total, sys_total)
    cpu_pct = (
        ((cpu_total - prev_cpu) / (sys_total - prev_sys)) * float(online_cpus) * 100.0
        if (prev_sys > 0.0 and sys_total > prev_sys and cpu_total >= prev_cpu) else 0.0
    )
    return {"ram_mb": round(ram_mb, 1), "cpu_percent": round(cpu_pct, 1)}


def _refresh_all_containers_once() -> None:
    updated: Dict[str, Any] = {"timestamp": time.time()}
    for cname in ("geo-etl", "valhalla"):
        sample = _sample_single_container(cname)
        if sample is not None:
            _MEM_SNAPSHOT[cname] = sample
        updated[cname] = _MEM_SNAPSHOT[cname]
    try:
        _SHM_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = _SHM_CACHE_PATH.with_suffix(f".tmp.{os.getpid()}")
        tmp_path.write_text(json.dumps(updated), encoding="utf-8")
        os.replace(tmp_path, _SHM_CACHE_PATH)
    except OSError as e:
        logger.debug(f"Telemetry shm update skipped: {e}")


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
    if _DAEMON_STARTED and _DAEMON_PID == os.getpid():
        return _MEM_SNAPSHOT.get(container_name, {"ram_mb": 0.0, "cpu_percent": 0.0})
    if _SHM_CACHE_PATH.is_file():
        try:
            raw = _SHM_CACHE_PATH.read_text(encoding="utf-8").strip()
            if raw:
                data = json.loads(raw)
                if time.time() - float(data.get("timestamp", 0.0)) < 5.0 and isinstance(data.get(container_name), dict):
                    return {"ram_mb": float(data[container_name].get("ram_mb", 0.0)), "cpu_percent": float(data[container_name].get("cpu_percent", 0.0))}
        except (OSError, ValueError) as e:
            logger.debug(f"Telemetry shm read skipped: {e}")
    _ensure_telemetry_daemon()
    return _MEM_SNAPSHOT.get(container_name, {"ram_mb": 0.0, "cpu_percent": 0.0})


def get_system_cpu() -> float:
    return float(get_docker_stats("geo-etl").get("cpu_percent", 0.0))


def format_dual_docker_telemetry() -> str:
    geo, val = get_docker_stats("geo-etl"), get_docker_stats("valhalla")
    return f"geo-etl: {geo['cpu_percent']:.1f}% CPU / {geo['ram_mb']:.1f} MB | valhalla: {val['cpu_percent']:.1f}% CPU / {val['ram_mb']:.1f} MB"