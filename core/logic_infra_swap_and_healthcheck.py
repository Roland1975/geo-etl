# core/logic_infra_swap_and_healthcheck.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.infra_swap_and_healthcheck import InfraAtomicSwapMixin
from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint

logger = logging.getLogger(__name__)


class InfraSwapAndHealthcheckProcessor(InfraAtomicSwapMixin, BaseProcessor):
    """[REG-VAL-06], [REG-VAL-10], [REG-VAL-11] & [GLOBAL-ARC-52] Atomic Valhalla symlink swap with rollback & health probes."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=False)

    def _update_tiles_manifest_verified(self, manifest_path: Path, run_id: str, verified_at: str) -> None:
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError(f"[REG-VAL-11] [GLOBAL-ARC-27] Invalid JSON object in {manifest_path}")
        doc["health_verified_at_utc"] = verified_at
        doc["producer_run_id"] = run_id
        tmp_path = manifest_path.parent / f".{manifest_path.name}.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, manifest_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Failed updating {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-VAL-11] [GLOBAL-ARC-27] Failed updating {manifest_path}: {exc}"
            ) from exc

    def process_swap_and_healthcheck(self, run_dir: Path, out_dir: Path) -> Dict[str, Any]:
        graph_hash = compute_valhalla_graph_fingerprint(self.config)[0]
        tiles_base = Path(str(self.config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        tiles_dir = tiles_base / graph_hash
        tar_path = tiles_dir / "valhalla_tiles.tar"
        vjson_path = tiles_dir / "valhalla.json"
        manifest_path = tiles_dir / "valhalla_tiles_manifest.json"
        for req_p in (tar_path, vjson_path, manifest_path):
            if not req_p.is_file():
                logger.error(f"[REG-VAL-11] [GLOBAL-ARC-27] Missing compiled Valhalla artifact for swap: {req_p}")
                raise FileNotFoundError(
                    f"[REG-VAL-11] [GLOBAL-ARC-27] Missing compiled Valhalla artifact for swap: {req_p}"
                )

        compose_file = str(self.config["infra_swap_and_healthcheck.compose_file"]).strip().strip('"').strip("'")
        services: List[str] = [str(s).strip() for s in self.config["infra_swap_and_healthcheck.valhalla_services"]]
        wait_max_sec = int(self.config["infra_swap_and_healthcheck.health_wait_max_sec"])
        retry_interval_sec = int(self.config["infra_swap_and_healthcheck.health_retry_interval_sec"])
        skip_recreate = bool(self.config["infra_swap_and_healthcheck.skip_docker_recreate"])
        active_link = tiles_base / "active"
        lock_path = resolve_infra_swap_lock_path(self.config)

        with infra_swap_lock(lock_path, exclusive=True):
            prev_target = self.atomic_swap_symlink(active_link, graph_hash)
            logger.info(f"[GLOBAL-ARC-52] Atomic symlink swapped: {active_link.as_posix()} -> {graph_hash} (prev={prev_target})")
            try:
                if not skip_recreate:
                    self.run_docker_compose_recreate(compose_file, services)
                health_res = self.poll_valhalla_multimodal_health(self.config, wait_max_sec, retry_interval_sec)
            except Exception as exc:
                if prev_target is not None and prev_target != graph_hash:
                    logger.warning(
                        f"[REG-VAL-06] [GLOBAL-ARC-52] Rolling back symlink {active_link.as_posix()} -> {prev_target}..."
                    )
                    self.atomic_swap_symlink(active_link, prev_target)
                    if not skip_recreate:
                        try:
                            self.run_docker_compose_recreate(compose_file, services)
                        except Exception as rb_exc:
                            logger.warning(f"[REG-VAL-06] [GLOBAL-ARC-52] Rollback docker recreate warning: {rb_exc}")
                logger.error(
                    f"[REG-VAL-06] [GLOBAL-ARC-52] Atomic swap & healthcheck failed (rolled_back_to={prev_target}): {exc}"
                )
                raise RuntimeError(
                    f"[REG-VAL-06] [GLOBAL-ARC-52] Atomic swap & healthcheck failed (rolled_back_to={prev_target}): {exc}"
                ) from exc

            verified_at = datetime.now(timezone.utc).isoformat()
            self._update_tiles_manifest_verified(manifest_path, run_dir.name, verified_at)

        summary: Dict[str, Any] = {
            "graph_hash": graph_hash,
            "previous_target": prev_target,
            "active_link": active_link.as_posix(),
            "skip_docker_recreate": skip_recreate,
            "health_verified_at_utc": verified_at,
            "endpoints": health_res["endpoints"],
        }
        if bool(self.config["infra_swap_and_healthcheck.export_ascii_reports"]):
            self.generate_infra_swap_report(out_dir, summary)
        return summary
