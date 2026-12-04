# core/utils/execution/exec_infra_locks.py

from contextlib import contextmanager
import fcntl
import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, Iterator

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
