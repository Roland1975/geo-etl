# steps/utils_execution.py
# VERSION ID: 12
import logging
import time
import psutil
import socket
import json
import threading
from typing import Callable, List, Tuple, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

logger = logging.getLogger(__name__)

# Initialisation du compteur CPU de psutil pour le baseline
psutil.cpu_percent(interval=None)

_STATS_LOCK = threading.Lock()
_DOCKER_CACHE: Dict[str, Tuple[float, Dict[str, Optional[float]]]] = {}
_OS_CPU_CACHE = {"time": 0.0, "value": 0.0}

def get_system_cpu() -> float:
    """
    [GLOBAL-ARC-42] Thread-Safe OS CPU Monitor.
    Prevents 0.0% anomalies by caching the CPU reading over a 1-second interval
    to satisfy psutil's delta requirements in hyper-threaded contexts.
    """
    global _OS_CPU_CACHE
    with _STATS_LOCK:
        now = time.time()
        if now - _OS_CPU_CACHE["time"] > 1.0:
            _OS_CPU_CACHE["value"] = psutil.cpu_percent(interval=None)
            _OS_CPU_CACHE["time"] = now
        return _OS_CPU_CACHE["value"]

def get_docker_stats(container_name: str = "valhalla") -> Dict[str, Optional[float]]:
    """
    [GLOBAL-ARC-42] Cgroups Observability via Docker Socket with Thread-Safe Caching.
    Prevents socket saturation (DDoS-like connection refusals) when 128 workers 
    request telemetry simultaneously.
    """
    global _DOCKER_CACHE
    with _STATS_LOCK:
        now = time.time()
        if container_name in _DOCKER_CACHE:
            cached_time, cached_data = _DOCKER_CACHE[container_name]
            if now - cached_time < 2.0:
                return cached_data
        
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(2.0)
            sock.connect("/var/run/docker.sock")
            request = f"GET /containers/{container_name}/stats?stream=false HTTP/1.0\r\n\r\n"
            sock.sendall(request.encode('utf-8'))
            
            response = b""
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                response += data
            sock.close()
            
            parts = response.split(b"\r\n\r\n", 1)
            if len(parts) < 2:
                raise ValueError("Invalid Docker API response")
                
            stats = json.loads(parts[1].decode('utf-8'))
            
            usage = stats.get("memory_stats", {}).get("usage", 0)
            ram_mb = usage / (1024 * 1024)
            
            cpu_stats = stats.get("cpu_stats", {})
            precpu_stats = stats.get("precpu_stats", {})
            
            cpu_delta = cpu_stats.get("cpu_usage", {}).get("total_usage", 0) - precpu_stats.get("cpu_usage", {}).get("total_usage", 0)
            system_delta = cpu_stats.get("system_cpu_usage", 0) - precpu_stats.get("system_cpu_usage", 0)
            
            cpu_percent = 0.0
            if system_delta > 0.0 and cpu_delta > 0.0:
                online_cpus = cpu_stats.get("online_cpus")
                if not online_cpus:
                    percpu = cpu_stats.get("cpu_usage", {}).get("percpu_usage", [])
                    online_cpus = len(percpu) if percpu else 1
                cpu_percent = (cpu_delta / system_delta) * online_cpus * 100.0
                
            result: Dict[str, Optional[float]] = {"ram_mb": ram_mb, "cpu_percent": cpu_percent}
            _DOCKER_CACHE[container_name] = (now, result)
            return result
        except Exception:
            # Anti-spam: Keep a None result for 2 seconds to avoid freezing the app on socket failure
            # Explicit type mapping to satisfy Mypy invariance
            err_result: Dict[str, Optional[float]] = {"ram_mb": None, "cpu_percent": None}
            _DOCKER_CACHE[container_name] = (now, err_result)
            return err_result

def log_perf(stage: str, start_time: float, context_id: str, conn: Optional[Any] = None) -> float:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-23] Anti-OOM: Mixed monitoring (OS RAM, OS CPU, DuckDB Buffer Manager & Docker Cgroups).
    """
    elapsed = time.time() - start_time
    mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
    os_cpu = get_system_cpu()
    
    db_mem_str = ""
    if conn is not None:
        try:
            res = conn.execute("SELECT tag, memory_usage_bytes FROM duckdb_memory() ORDER BY memory_usage_bytes DESC LIMIT 2").fetchall()
            if res:
                details = [f"{tag}: {m_bytes / (1024*1024):.1f}MB" for tag, m_bytes in res]
                db_mem_str = f" | DDB: [{', '.join(details)}]"
        except Exception:
            pass

    d_stats = get_docker_stats("valhalla")
    docker_str = ""
    if d_stats["ram_mb"] is not None and d_stats["cpu_percent"] is not None:
        docker_str = f" | Valhalla: {d_stats['ram_mb']:.1f} MB / {d_stats['cpu_percent']:.1f}% CPU"

    logger.info(f"   📊 [{context_id}] {stage} completed in {elapsed:.2f}s | OS: {mem_mb:.1f} MB / {os_cpu:.1f}% CPU{db_mem_str}{docker_str}")
    return time.time()

def execute_concurrent_batch(tasks: List[Tuple[Callable, Tuple, str]], max_workers: int) -> int:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralizes ThreadPoolExecutor loop logic across all pipeline aliases.
    [GLOBAL-ARC-27] Enforces strict exception bubbling and immediate task cancellation to prevent cascading OOMs.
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
                logger.warning(f"🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                for f in futures_map.keys():
                    f.cancel()
                executor.shutdown(wait=False, cancel_futures=True)
                raise e
                
    return total_saved

def get_max_threads(config: Dict[str, Any]) -> int:
    return int(config["global.max_threads"])

def resolve_dependencies(config: Dict[str, Any], run_dir: Path, alias_name: str) -> Dict[str, Path]:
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
            fallback_key = f"{dep}.fallback_dir"
            try:
                fallback_dir = Path(str(config[fallback_key]))
            except KeyError:
                raise KeyError(f"[GLOBAL-ARC-25] Missing fallback directory key: {fallback_key}")
            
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