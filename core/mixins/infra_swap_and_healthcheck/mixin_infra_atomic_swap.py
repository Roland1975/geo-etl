# core/mixins/infra_swap_and_healthcheck/mixin_infra_atomic_swap.py

import logging
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class InfraAtomicSwapMixin:
    """[REG-VAL-06], [GLOBAL-ARC-27] & [GLOBAL-ARC-52] Atomic symlink swap, Docker Compose recreate & health polling."""

    @staticmethod
    def atomic_swap_symlink(active_link: Path, target_rel: str) -> Optional[str]:
        active_link.parent.mkdir(parents=True, exist_ok=True)
        prev_target = os.readlink(active_link) if active_link.is_symlink() else None
        tmp_link = active_link.parent / f".{active_link.name}.tmp.{os.getpid()}.{time.time_ns()}"
        try:
            os.symlink(target_rel, tmp_link)
            os.replace(tmp_link, active_link)
        except Exception as exc:
            tmp_link.unlink(missing_ok=True)
            logger.error(f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Atomic symlink swap failed ({active_link} -> {target_rel}): {exc}")
            raise RuntimeError(
                f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Atomic symlink swap failed ({active_link} -> {target_rel}): {exc}"
            ) from exc
        return prev_target

    @staticmethod
    def run_docker_compose_recreate(compose_file: str, services: List[str], action: str = "recreate") -> None:
        action_cmds: Dict[str, Tuple[str, List[str]]] = {
            "recreate": ("Recreating", ["up", "-d", "--no-deps", "--force-recreate"]),
            "start": ("Starting", ["up", "-d", "--no-deps"]),
            "stop": ("Stopping", ["stop"]),
        }
        if action not in action_cmds:
            logger.error(f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Unsupported docker compose action={action!r} (expected 'recreate', 'start', 'stop').")
            raise ValueError(f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Unsupported docker compose action={action!r} (expected 'recreate', 'start', 'stop').")
        compose_path = Path(compose_file)
        if not compose_path.is_absolute():
            compose_path = Path.cwd().resolve() / compose_path
        host_pwd = os.environ.get("HOST_PWD", "").strip()
        cmd: List[str] = ["docker", "compose"]
        if host_pwd:
            cmd.extend(["--project-directory", host_pwd])
        verb, sub_cmd = action_cmds[action]
        cmd.extend(["-f", compose_path.as_posix(), *sub_cmd, *services])
        logger.info(f"[GLOBAL-ARC-52] {verb} Valhalla services: {' '.join(services)}...")
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        for stream in (res.stdout, res.stderr):
            for ln in stream.splitlines():
                if ln.strip():
                    logger.info(f"[docker-compose] {ln.strip()}")
        if res.returncode != 0:
            err_msg = (res.stderr or res.stdout or "").strip()
            logger.error(f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] docker compose {action} failed (rc={res.returncode}): {err_msg}")
            raise RuntimeError(
                f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] docker compose {action} failed (rc={res.returncode}): {err_msg}"
            )

    @staticmethod
    def poll_valhalla_multimodal_health(
        config: Dict[str, Any], wait_max_sec: int, retry_interval_sec: int
    ) -> Dict[str, Any]:
        from core.logic_infra_swap_and_healthcheck import check_valhalla_multimodal_health

        deadline = time.monotonic() + max(0, int(wait_max_sec))
        interval = max(1, int(retry_interval_sec))
        attempt = 0
        last_err = ""
        while True:
            attempt += 1
            try:
                return check_valhalla_multimodal_health(
                    config, check_http=True, quiet_errors=True
                )
            except Exception as exc:
                last_err = str(exc)
                if time.monotonic() >= deadline:
                    logger.error(
                        f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla healthcheck failed after {attempt} attempt(s): {last_err}"
                    )
                    raise RuntimeError(
                        f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla healthcheck failed after {attempt} attempt(s): {last_err}"
                    ) from exc
                logger.info(
                    f"[REG-VAL-06] Waiting for Valhalla services (attempt {attempt}, retrying in {interval}s): {last_err}"
                )
                time.sleep(interval)

    @staticmethod
    def generate_infra_swap_report(out_dir: Path, summary: Dict[str, Any]) -> Path:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / "01_report_infra_swap_and_healthcheck.txt"
        endpoints = summary["endpoints"]
        ep_str = ", ".join(
            f"{u} (istransit={v['istransit']}, time={v['multimodal_time_s']}s)"
            for u, v in sorted(endpoints.items())
        )
        rows: List[Tuple[str, ...]] = [
            ("graph_hash", str(summary["graph_hash"])),
            ("previous_target", str(summary["previous_target"])),
            ("active_link", str(summary["active_link"])),
            ("skip_docker_recreate", str(summary["skip_docker_recreate"])),
            ("health_verified_at_utc", str(summary["health_verified_at_utc"])),
            ("endpoints", ep_str),
        ]
        tbl = format_ascii_table(("Metric", "Value"), rows)
        report_path.write_text(
            f"=== INFRA STAGE 30: ATOMIC VALHALLA SWAP & MULTIMODAL HEALTHCHECK ===\n\n{tbl}\n",
            encoding="utf-8",
        )
        return report_path
