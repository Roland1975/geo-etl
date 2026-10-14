# steps/utils_execution.py
# VERSION ID: 19
import os
import logging
import time
import socket
import json
import threading
import multiprocessing
import tempfile
from typing import Callable, List, Tuple, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

logger = logging.getLogger(__name__)

_STATS_LOCK = threading.Lock()
_DAEMON_STARTED = False
_DAEMON_PID = 0
_MEM_SNAPSHOT: Dict[str, Dict[str, float]] = {
    "geo-etl": {"ram_mb": 0.0, "cpu_percent": 0.0},
    "valhalla": {"ram_mb": 0.0, "cpu_percent": 0.0}
}
_PREV_TICKS: Dict[str, Tuple[float, float]] = {}
_SHM_CACHE_PATH = (
    Path("/dev/shm/geo_etl_docker_stats.json")
    if Path("/dev/shm").exists()
    else Path(tempfile.gettempdir()) / "geo_etl_docker_stats.json"
)


def _fetch_raw_container_stats(target_id: str) -> Dict[str, Any]:
    """
    [GLOBAL-ARC-46] Non-blocking one-shot HTTP/1.0 query on /var/run/docker.sock (~2ms response time).
    """
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2.0)
    try:
        sock.connect("/var/run/docker.sock")
        request = (
            f"GET /containers/{target_id}/stats?stream=false&one-shot=true HTTP/1.0\r\n"
            f"Host: localhost\r\n"
            f"Connection: close\r\n\r\n"
        )
        sock.sendall(request.encode("utf-8"))

        chunks: List[bytes] = []
        while True:
            data = sock.recv(8192)
            if not data:
                break
            chunks.append(data)
    finally:
        sock.close()

    raw_response = b"".join(chunks)
    parts = raw_response.split(b"\r\n\r\n", 1)
    if len(parts) < 2:
        raise ValueError("Invalid HTTP response from Docker socket")

    header_block = parts[0].decode("utf-8", errors="ignore")
    if "200 OK" not in header_block:
        raise ValueError(f"Docker API returned non-200 status for {target_id}")

    body_str = parts[1].decode("utf-8", errors="ignore").strip()
    return json.loads(body_str)


def _sample_single_container(container_name: str) -> Optional[Dict[str, float]]:
    try:
        stats = _fetch_raw_container_stats(container_name)
    except Exception:
        if container_name == "geo-etl":
            try:
                stats = _fetch_raw_container_stats(socket.gethostname())
            except Exception:
                return None
        else:
            return None

    mem_stats = stats.get("memory_stats", {})
    usage = float(mem_stats.get("usage", 0.0))
    cache = float(mem_stats.get("stats", {}).get("inactive_file", mem_stats.get("stats", {}).get("cache", 0.0)))
    ram_mb = max(0.0, usage - cache) / (1024.0 * 1024.0)

    cpu_stats = stats.get("cpu_stats", {})
    cpu_total = float(cpu_stats.get("cpu_usage", {}).get("total_usage", 0.0))
    sys_total = float(cpu_stats.get("system_cpu_usage", 0.0))

    online_cpus = cpu_stats.get("online_cpus")
    if not online_cpus:
        percpu = cpu_stats.get("cpu_usage", {}).get("percpu_usage", [])
        online_cpus = len(percpu) if percpu else 1

    prev_cpu, prev_sys = _PREV_TICKS.get(container_name, (0.0, 0.0))
    _PREV_TICKS[container_name] = (cpu_total, sys_total)

    cpu_percent = 0.0
    if prev_sys > 0.0 and sys_total > prev_sys and cpu_total >= prev_cpu:
        cpu_delta = cpu_total - prev_cpu
        sys_delta = sys_total - prev_sys
        cpu_percent = (cpu_delta / sys_delta) * float(online_cpus) * 100.0

    return {"ram_mb": round(ram_mb, 1), "cpu_percent": round(cpu_percent, 1)}


def _refresh_all_containers_once() -> None:
    now = time.time()
    updated: Dict[str, Any] = {"timestamp": now}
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
    except Exception:
        pass


def _telemetry_daemon_loop() -> None:
    while True:
        _refresh_all_containers_once()
        time.sleep(1.0)


def _ensure_telemetry_daemon() -> None:
    """
    [GLOBAL-ARC-46] Starts a single background daemon thread strictly in MainProcess
    so worker threads and spawned child processes never block on Docker socket I/O.
    """
    global _DAEMON_STARTED, _DAEMON_PID
    if multiprocessing.current_process().name != "MainProcess":
        return

    current_pid = os.getpid()
    if _DAEMON_STARTED and _DAEMON_PID == current_pid:
        return

    with _STATS_LOCK:
        if _DAEMON_STARTED and _DAEMON_PID == current_pid:
            return
        _refresh_all_containers_once()
        time.sleep(0.05)
        _refresh_all_containers_once()
        t = threading.Thread(target=_telemetry_daemon_loop, name="docker_telemetry_daemon", daemon=True)
        t.start()
        _DAEMON_STARTED = True
        _DAEMON_PID = current_pid


def get_docker_stats(container_name: str = "valhalla") -> Dict[str, float]:
    """
    [GLOBAL-ARC-46] Zero-Wait Docker Telemetry Reader.
    Reads the latest snapshot from RAM or atomically replaced /dev/shm file.
    """
    if _DAEMON_STARTED and _DAEMON_PID == os.getpid():
        return _MEM_SNAPSHOT.get(container_name, {"ram_mb": 0.0, "cpu_percent": 0.0})

    if _SHM_CACHE_PATH.exists():
        try:
            raw = _SHM_CACHE_PATH.read_text(encoding="utf-8").strip()
            if raw:
                data = json.loads(raw)
                if time.time() - float(data.get("timestamp", 0.0)) < 5.0:
                    entry = data.get(container_name)
                    if isinstance(entry, dict):
                        return {
                            "ram_mb": float(entry.get("ram_mb", 0.0)),
                            "cpu_percent": float(entry.get("cpu_percent", 0.0))
                        }
        except Exception:
            pass

    _ensure_telemetry_daemon()
    return _MEM_SNAPSHOT.get(container_name, {"ram_mb": 0.0, "cpu_percent": 0.0})


def get_system_cpu() -> float:
    """
    [GLOBAL-ARC-46] Returns real-time CPU usage percentage of the geo-etl container via Docker API.
    """
    stats = get_docker_stats("geo-etl")
    return float(stats.get("cpu_percent", 0.0))


def format_dual_docker_telemetry() -> str:
    """
    [GLOBAL-ARC-46] Formats unified real-time telemetry for both geo-etl and valhalla containers.
    Signature: geo-etl: XX.X% CPU / XX.X MB | valhalla: XX.X% CPU / XX.X MB
    """
    geo = get_docker_stats("geo-etl")
    val = get_docker_stats("valhalla")
    return (
        f"geo-etl: {geo['cpu_percent']:.1f}% CPU / {geo['ram_mb']:.1f} MB | "
        f"valhalla: {val['cpu_percent']:.1f}% CPU / {val['ram_mb']:.1f} MB"
    )


def log_perf(stage: str, start_time: float, context_id: str, conn: Optional[Any] = None) -> float:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-46] Real-Time Docker Cgroups Telemetry + DuckDB Buffer Manager introspection.
    """
    elapsed = time.time() - start_time
    telemetry_str = format_dual_docker_telemetry()

    db_mem_str = ""
    if conn is not None:
        try:
            res = conn.execute(
                "SELECT tag, memory_usage_bytes FROM duckdb_memory() ORDER BY memory_usage_bytes DESC LIMIT 2"
            ).fetchall()
            if res:
                details = [f"{tag}: {m_bytes / (1024 * 1024):.1f}MB" for tag, m_bytes in res]
                db_mem_str = f" | DDB: [{', '.join(details)}]"
        except Exception:
            pass

    logger.info(f"   📊 [{context_id}] {stage} completed in {elapsed:.2f}s | {telemetry_str}{db_mem_str}")
    return time.time()


def execute_concurrent_batch(tasks: List[Tuple[Callable, Tuple, str]], max_workers: int) -> int:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralizes ThreadPoolExecutor loop logic across pipeline aliases.
    [GLOBAL-ARC-27] Enforces strict exception bubbling and immediate task cancellation.
    """
    total_saved = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures_map = {}

        for func, args, task_name in tasks:
            future = executor.submit(func, *args)
            futures_map[future] = task_name

        for future in as_completed(futures_map):
            task_name = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing task '{task_name}': {str(e)}")
                logger.warning("🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                for f in futures_map.keys():
                    f.cancel()
                executor.shutdown(wait=False, cancel_futures=True)
                raise e

    return total_saved


def get_max_threads(config: Dict[str, Any]) -> int:
    return int(config["global.max_threads"])


def resolve_dependencies(config: Dict[str, Any], run_dir: Path, alias_name: str) -> Dict[str, Path]:
    """
    [REG-GEN-SRC-01] Resolves DAG input directories per alias.
    Supports local fallback overrides (<alias_name>.fallback_<dep>_dir) as well as upstream <dep>.fallback_dir.
    """
    inputs_dict: Dict[str, Path] = {}
    depends_on_key = f"{alias_name}.depends_on"

    if depends_on_key not in config:
        return inputs_dict

    dependencies = config[depends_on_key]
    if not isinstance(dependencies, list):
        raise TypeError(f"[GLOBAL-ARC-25] '{depends_on_key}' must be a strictly evaluated list.")

    for dep in dependencies:
        routing_key = f"{alias_name}.load_{dep}_current_run"
        try:
            use_current = bool(config[routing_key])
        except KeyError:
            raise KeyError(f"[GLOBAL-ARC-25] Missing routing strategy key: {routing_key}")

        if use_current:
            inputs_dict[dep] = run_dir / dep
        else:
            local_fallback_key = f"{alias_name}.fallback_{dep}_dir"
            upstream_fallback_key = f"{dep}.fallback_dir"
            if local_fallback_key in config:
                fallback_dir = Path(str(config[local_fallback_key]))
            elif upstream_fallback_key in config:
                fallback_dir = Path(str(config[upstream_fallback_key]))
            else:
                raise KeyError(f"[GLOBAL-ARC-25] Missing fallback directory key: {upstream_fallback_key}")

            logger.info(f"   🔄 Fallback Routing Activated for {dep}: Reading from {fallback_dir}")
            inputs_dict[dep] = fallback_dir

    return inputs_dict


def trigger_continuous_audits(config: Dict[str, Any], run_dir: Path, step_id: str, exported_files: List[Path]) -> None:
    if not exported_files:
        return

    from core.engine import get_duckdb_connection
    from steps.utils_audit import export_step_audit_yaml, generate_txt_audit_step

    conn_audit = get_duckdb_connection(config, context_id=f"audit_step_{step_id}")
    try:
        audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id=step_id)
        logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
    finally:
        conn_audit.close()

    yaml_path = export_step_audit_yaml(config, run_dir, step_id, exported_files)
    logger.info(f"✅ Continuous YAML Audit successfully generated at: {yaml_path.as_posix()}")