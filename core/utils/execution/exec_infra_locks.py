# core/utils/execution/exec_infra_locks.py

from contextlib import contextmanager
import fcntl
import logging
import os
from pathlib import Path
import time
from typing import Any, Callable, ContextManager, Dict, Iterator, Optional

logger = logging.getLogger(__name__)


def resolve_infra_swap_lock_path(config: Dict[str, Any]) -> Path:
    """[GLOBAL-ARC-52] Resolves the shared inter-process lock file path for atomic Valhalla tile swaps."""
    tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
    return tiles_base.parent / ".infra_swap.lock"


@contextmanager
def infra_swap_lock(
    lock_path: Path, exclusive: bool = True, timeout_sec: float = 0.0
) -> Iterator[Path]:
    """[GLOBAL-ARC-52] Acquires a POSIX fcntl.flock (LOCK_EX or LOCK_SH) on the infra swap lock file."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
    fd = os.open(lock_path.as_posix(), os.O_CREAT | os.O_RDWR, 0o664)
    locked = False
    try:
        if timeout_sec > 0.0:
            deadline = time.monotonic() + float(timeout_sec)
            while True:
                try:
                    fcntl.flock(fd, mode | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError as err:
                    if time.monotonic() >= deadline:
                        logger.error(
                            f"[GLOBAL-ARC-52] Timeout ({timeout_sec:.2f}s) acquiring infra lock {lock_path} (exclusive={exclusive})."
                        )
                        raise TimeoutError(
                            f"[GLOBAL-ARC-52] Timeout ({timeout_sec:.2f}s) acquiring infra lock {lock_path} (exclusive={exclusive})."
                        ) from err
                    time.sleep(0.05)
        else:
            fcntl.flock(fd, mode)
            locked = True
        yield lock_path
    finally:
        if locked:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@contextmanager
def valhalla_cache_write_lock(cache_dir: Path, timeout_sec: float = 0.0) -> Iterator[Path]:
    """[GLOBAL-ARC-52] & [REG-VAL-11] Acquires an exclusive fcntl.flock protecting atomic Valhalla cache writes."""
    lock_path = cache_dir / ".cache_write.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path.as_posix(), os.O_CREAT | os.O_RDWR, 0o664)
    locked = False
    try:
        if timeout_sec > 0.0:
            deadline = time.monotonic() + float(timeout_sec)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError as err:
                    if time.monotonic() >= deadline:
                        logger.error(
                            f"[GLOBAL-ARC-52] [REG-VAL-11] Timeout ({timeout_sec:.2f}s) acquiring cache write lock {lock_path}."
                        )
                        raise TimeoutError(
                            f"[GLOBAL-ARC-52] [REG-VAL-11] Timeout ({timeout_sec:.2f}s) acquiring cache write lock {lock_path}."
                        ) from err
                    time.sleep(0.05)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        yield lock_path
    finally:
        if locked:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def restart_valhalla_services(
    config: Dict[str, Any],
    skip_docker_recreate: Optional[bool] = None,
    action: str = "recreate",
    *,
    lock_ctx_factory: Optional[Callable[..., ContextManager[Any]]] = None,
    log: Optional[logging.Logger] = None,
) -> Dict[str, Any]:
    """[REG-VAL-10] [REG-VAL-06] [TOOL-DEVEX-06] [GLOBAL-ARC-46] [GLOBAL-ARC-52] Recreates, starts or stops Dual-Valhalla containers under infra_swap_lock with cgroup v2 RSS telemetry."""
    eff_log = log if log is not None else logger
    eff_lock = lock_ctx_factory if lock_ctx_factory is not None else infra_swap_lock
    if action not in ("recreate", "start", "stop"):
        eff_log.error(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Unsupported Valhalla lifecycle action={action!r} (expected 'recreate', 'start', 'stop')."
        )
        raise ValueError(
            f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Unsupported Valhalla lifecycle action={action!r} (expected 'recreate', 'start', 'stop')."
        )
    from core.mixins.infra_swap_and_healthcheck.mixin_infra_atomic_swap import InfraAtomicSwapMixin
    from core.utils.logging.docker_cgroup_stats import sample_valhalla_cgroup_rss

    compose_file = str(config["infra_swap_and_healthcheck.compose_file"]).strip().strip('"').strip("'")
    services = [str(s).strip() for s in config["infra_swap_and_healthcheck.valhalla_services"] if str(s).strip()]
    w_max = int(config["infra_swap_and_healthcheck.health_wait_max_sec"])
    r_int = int(config["infra_swap_and_healthcheck.health_retry_interval_sec"])
    eff_skip = (
        bool(config["infra_swap_and_healthcheck.skip_docker_recreate"])
        if skip_docker_recreate is None
        else bool(skip_docker_recreate)
    )
    with eff_lock(resolve_infra_swap_lock_path(config), exclusive=True):
        rss_before = sample_valhalla_cgroup_rss(services)
        if not eff_skip:
            InfraAtomicSwapMixin.run_docker_compose_recreate(compose_file, services, action=action)
        endpoints: Dict[str, Any] = (
            {} if action == "stop" else InfraAtomicSwapMixin.poll_valhalla_multimodal_health(config, w_max, r_int)
        )
        rss_telemetry = sample_valhalla_cgroup_rss(services, before=rss_before)
    eff_log.info(
        f"[REG-VAL-10] [REG-VAL-06] [TOOL-DEVEX-06] [GLOBAL-ARC-46] Dual-Valhalla {action} complete "
        f"(services={services}, docker_recreated={not eff_skip}, endpoints={len(endpoints)}, rss=({rss_telemetry['summary']}))."
    )
    return {
        "action": action,
        "services": services,
        "compose_file": compose_file,
        "docker_recreated": not eff_skip,
        "endpoints": endpoints,
        "cgroup_rss": rss_telemetry,
    }
