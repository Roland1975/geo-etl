# core/logic_infra_swap_and_healthcheck.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb
import requests

from core.base_processor import BaseProcessor
from core.mixins.infra_swap_and_healthcheck import InfraAtomicSwapMixin
from core.utils.config.infra_prepared_resolver import resolve_active_infra_prepared_dir
from core.utils.execution.exec_gtfs_profiles import resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.execution.exec_valhalla_cache import compute_valhalla_graph_fingerprint

logger = logging.getLogger(__name__)


def check_valhalla_multimodal_health(
    config: Dict[str, Any],
    osm_pbf_path: Optional[Path] = None,
    check_http: bool = True,
    quiet_errors: bool = False,
) -> Dict[str, Any]:
    """[REG-VAL-06] [GLOBAL-ARC-27] Verifies Valhalla OSM/GTFS prerequisites and live multimodal HTTP endpoints."""
    resolved_pbf = osm_pbf_path if osm_pbf_path is not None else Path(str(config["global.valhalla_osm_pbf_path"]))
    prep_dir = resolve_active_infra_prepared_dir(config)
    if prep_dir is not None and (prep_dir / "gtfs_normalized").is_dir():
        gtfs_dir = prep_dir / "gtfs_normalized"
    elif "global.gtfs_root_dir" in config:
        gtfs_dir = Path(str(config["global.gtfs_root_dir"]))
    else:
        gtfs_dir = Path(str(config["global.infra_prepared_dir"])) / "active" / "gtfs_normalized"
    if not resolved_pbf.is_file() or not gtfs_dir.is_dir():
        logger.error(f"[REG-VAL-06] [GLOBAL-ARC-27] Missing Valhalla build prerequisite: pbf={resolved_pbf}, gtfs={gtfs_dir}")
        raise FileNotFoundError(
            f"[REG-VAL-06] [GLOBAL-ARC-27] Missing Valhalla build prerequisite: pbf={resolved_pbf} (exists={resolved_pbf.is_file()}), gtfs={gtfs_dir}"
        )
    if not check_http:
        logger.info("[REG-VAL-06] Valhalla compilation prerequisites verified (OSM PBF & GTFS folder OK).")
        return {"prereqs_ok": True, "endpoints": {}}

    api_urls = [str(u).rstrip("/") for u in config["global.valhalla_health_api_urls"]]
    timeout_s = int(config["global.valhalla_health_timeout_sec"])
    orig_lat, orig_lon = float(config["global.valhalla_health_probe_origin_lat"]), float(config["global.valhalla_health_probe_origin_lon"])
    tgt_lat, tgt_lon = float(config["global.valhalla_health_probe_target_lat"]), float(config["global.valhalla_health_probe_target_lon"])
    transit_radius_m = int(config["global.valhalla_health_transit_radius_m"])
    min_route_time_s = float(config["global.valhalla_health_min_route_time_sec"])
    dt_val = str(resolve_active_gtfs_profile(config)["transit_reference_datetime"])
    results_by_url: Dict[str, Dict[str, Any]] = {}
    session = requests.Session()
    try:
        for api_url in api_urls:
            r_avail: Any = None
            avail_body: Any = None
            avail_status: Any = "ERR"
            try:
                r_avail = session.post(
                    f"{api_url}/transit_available",
                    json={"locations": [{"lat": orig_lat, "lon": orig_lon, "radius": transit_radius_m}]},
                    timeout=timeout_s,
                )
                avail_status = getattr(r_avail, "status_code", "ERR")
                avail_body = r_avail.json() if avail_status == 200 else getattr(r_avail, "text", "")
                is_transit = (
                    avail_status == 200 and isinstance(avail_body, list) and len(avail_body) > 0
                    and isinstance(avail_body[0], dict) and bool(avail_body[0].get("istransit")) is True
                )
            except Exception as exc:
                avail_body, is_transit = str(exc), False
            finally:
                if r_avail is not None:
                    r_avail.close()
            if not is_transit:
                if not quiet_errors:
                    logger.error(f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla /transit_available probe failed on {api_url}: {avail_body}")
                raise RuntimeError(
                    f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla /transit_available probe failed on {api_url}: istransit=False or invalid response (status={avail_status}, body={avail_body})"
                )

            r_route: Any = None
            route_body: Any = None
            route_status: Any = "ERR"
            route_time_s = 0.0
            try:
                r_route = session.post(
                    f"{api_url}/route",
                    json={"locations": [{"lat": orig_lat, "lon": orig_lon}, {"lat": tgt_lat, "lon": tgt_lon}], "costing": "multimodal", "date_time": {"type": 1, "value": dt_val}},
                    timeout=timeout_s,
                )
                route_status = getattr(r_route, "status_code", "ERR")
                route_body = r_route.json() if route_status == 200 else getattr(r_route, "text", "")
                if route_status == 200 and isinstance(route_body, dict):
                    route_time_s = float(route_body.get("trip", {}).get("summary", {}).get("time", 0) or 0)
            except Exception as exc:
                route_body, route_time_s = str(exc), 0.0
            finally:
                if r_route is not None:
                    r_route.close()
            if route_status != 200 or route_time_s < min_route_time_s:
                if not quiet_errors:
                    logger.error(f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla multimodal /route probe failed on {api_url}: {route_body}")
                raise RuntimeError(
                    f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla multimodal /route probe failed on {api_url} at {dt_val} (status={route_status}, body={route_body})"
                )
            results_by_url[api_url] = {"istransit": True, "multimodal_time_s": route_time_s}
            logger.info(f"[REG-VAL-06] Valhalla multimodal health OK on {api_url} (istransit=True, time={route_time_s:.1f}s).")
    finally:
        session.close()
    return {"prereqs_ok": True, "date_time": dt_val, "endpoints": results_by_url}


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
