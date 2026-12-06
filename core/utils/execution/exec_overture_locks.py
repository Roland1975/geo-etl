# core/utils/execution/exec_overture_locks.py

from contextlib import contextmanager
import fcntl
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Iterator, Mapping, Union

logger = logging.getLogger(__name__)
VALID_BRAND_KINDS = frozenset({"RETAIL_LOCOMOTIVE", "HOSPITALITY_CHAIN", "SERVICE_UTILITY", "PARCEL_LOCKER", "EV_CHARGING", "BETTING_GAMBLING", "ATM_KIOSK"})
NON_COMMERCIAL_BRAND_KINDS = frozenset({"PARCEL_LOCKER", "EV_CHARGING", "ATM_KIOSK", "BETTING_GAMBLING"})
ELIGIBLE_COMMERCIAL_LOCO_CATS = (
    "food_and_beverage_store", "supermarket", "fashion_and_apparel_store", "department_store",
    "shopping_mall", "discount_store", "hardware_home_and_garden_store", "electronics_store",
    "sporting_goods_store", "personal_care_and_beauty_store", "bookstore", "pharmacy",
    "pharmacy_and_drug_store", "coffee_shop", "casual_eatery", "restaurant", "movie_theater", "gym", "fitness_studio",
)
UTILITY_BRAND_EXCL_RX = r"locker|pakket|parcel|paketshop|pickup|mondial relay|vinted go|amazon|bpost|postnl|la poste|dhl|dpd|gls|charging|vianeo|allego|chargy|ionity|fastned|supercharger|photomaton|wash me|revolution laundry|lotto|betting|atm|cash|bancontact|versicherung|insurance|assurance|parking|bepark|fotofix|ups access point|hermes paket|hermes shop|hermes parcel|hermes depot"


def resolve_overture_swap_lock_path(config: Mapping[str, Any]) -> Path:
    """[GLOBAL-ARC-52] [REG-DL-03] Resolves the POSIX inter-process lock file path for atomic Overture release swaps."""
    base_dir = str(config["global.overture_base_dir"]).strip().strip('"').strip("'")
    if not base_dir:
        logger.error("[GLOBAL-ARC-25] [REG-DL-03] Empty 'global.overture_base_dir' configuration value.")
        raise ValueError("[GLOBAL-ARC-25] [REG-DL-03] Empty 'global.overture_base_dir' configuration value.")
    return Path(base_dir) / ".overture_swap.lock"


@contextmanager
def overture_swap_lock(
    config: Union[Mapping[str, Any], Path],
    exclusive: bool = True,
    timeout_sec: float = 0.0,
) -> Iterator[Path]:
    """[GLOBAL-ARC-52] [REG-DL-03] Acquires a POSIX fcntl.flock (LOCK_EX or LOCK_SH) protecting Overture swaps."""
    lock_path = config if isinstance(config, Path) else resolve_overture_swap_lock_path(config)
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
                            f"[GLOBAL-ARC-52] [REG-DL-03] Timeout ({timeout_sec:.2f}s) acquiring Overture lock "
                            f"{lock_path} (exclusive={exclusive})."
                        )
                        raise TimeoutError(
                            f"[GLOBAL-ARC-52] [REG-DL-03] Timeout ({timeout_sec:.2f}s) acquiring Overture lock "
                            f"{lock_path} (exclusive={exclusive})."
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


def resolve_overture_manifest_path(config: Mapping[str, Any]) -> Path:
    """[GLOBAL-ARC-25] [REG-DL-03] Resolves the configured overture_v1 manifest JSON path in Fail-Fast mode."""
    raw_path = str(config["global.overture_manifest_path"]).strip().strip('"').strip("'")
    if not raw_path:
        logger.error("[GLOBAL-ARC-25] [REG-DL-03] Empty 'global.overture_manifest_path' configuration value.")
        raise ValueError("[GLOBAL-ARC-25] [REG-DL-03] Empty 'global.overture_manifest_path' configuration value.")
    return Path(raw_path)


def resolve_active_overture_release(config: Mapping[str, Any]) -> str:
    """[GLOBAL-ARC-14] [REG-DL-03] Resolves 'active' to a concrete Overture release tag via manifest or active symlink."""
    rel_key = "global.overture_release" if "global.overture_release" in config else "ingest_overture_transit.overture_release"
    raw_rel = str(config[rel_key]).strip().strip('"').strip("'")
    if not raw_rel:
        logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Empty '{rel_key}' configuration value.")
        raise ValueError(
            f"[GLOBAL-ARC-14] [REG-DL-03] Empty '{rel_key}' configuration value."
        )
    if raw_rel.lower() != "active":
        return raw_rel

    manifest_path = resolve_overture_manifest_path(config)
    if manifest_path.is_file():
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in Overture manifest {manifest_path}: {err}")
            raise ValueError(
                f"[GLOBAL-ARC-14] [REG-DL-03] Invalid JSON in Overture manifest {manifest_path}: {err}"
            ) from err
        if not isinstance(payload, dict) or "active_release" not in payload:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Missing 'active_release' in Overture manifest {manifest_path}.")
            raise ValueError(
                f"[GLOBAL-ARC-14] [REG-DL-03] Missing 'active_release' in Overture manifest {manifest_path}."
            )
        resolved = str(payload["active_release"]).strip()
        if not resolved:
            logger.error(f"[GLOBAL-ARC-14] [REG-DL-03] Empty 'active_release' in Overture manifest {manifest_path}.")
            raise ValueError(
                f"[GLOBAL-ARC-14] [REG-DL-03] Empty 'active_release' in Overture manifest {manifest_path}."
            )
        return resolved

    base_dir = str(config["global.overture_base_dir"]).strip().strip('"').strip("'")
    active_link = Path(base_dir) / "active"
    if active_link.is_symlink():
        target = active_link.resolve()
        if target.is_dir() and target.name.strip():
            return target.name.strip()

    logger.error(
        f"[GLOBAL-ARC-14] [REG-DL-03] Cannot resolve active Overture release: manifest missing ({manifest_path}) "
        f"and active symlink invalid or missing ({active_link})."
    )
    raise FileNotFoundError(
        f"[GLOBAL-ARC-14] [REG-DL-03] Cannot resolve active Overture release: manifest missing ({manifest_path}) "
        f"and active symlink invalid or missing ({active_link})."
    )
