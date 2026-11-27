# tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py

import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple
import requests

from core.engine import get_duckdb_connection
from core.utils.config.infra_prepared_resolver import resolve_active_infra_prepared_dir
from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile

logger = logging.getLogger(__name__)


class GtfsExporterMixin:
    """[REG-GTFS-01], [REG-VAL-06], [REG-VAL-10] & [GLOBAL-ARC-27] Multi-operator GTFS Parquet extractor, baseline orchestrator and Valhalla multimodal health guard mixin."""

    @classmethod
    def check_valhalla_multimodal_health(
        cls: Any,
        config: Dict[str, Any],
        osm_pbf_path: Optional[Path] = None,
        check_http: bool = True,
        quiet_errors: bool = False,
    ) -> Dict[str, Any]:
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

    @classmethod
    def _extract_gtfs_parquets(
        cls: Any,
        config: Dict[str, Any],
        baseline_dir: Path,
        gtfs_source_dir: Optional[Path] = None,
    ) -> None:
        active_profile = resolve_active_gtfs_profile(config)
        min_stops = int(active_profile["gtfs_min_stops_per_trip"])
        rg_size = int(config["global.parquet_row_group_size"])
        rt_rows = [r for r in cls.load_gtfs_route_types_cfg(config) if r["enabled"] == "true"]
        stop_cases = " ".join(f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['stop_label']}'" for rt in rt_rows)
        route_cases = " ".join(f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['route_label']}'" for rt in rt_rows)
        op_items: List[Tuple[str, Path, str, str, str]] = []
        if gtfs_source_dir is not None:
            for src in (r for r in cls.load_gtfs_sources_cfg(config) if r["enabled"] == "true"):
                op_items.append((src["operator_name"], gtfs_source_dir / src["folder_name"], src["id_prefix"], src["default_stop_label"], src["default_route_label"]))
        else:
            for op in cls.resolve_all_operator_sources(config, active_profile):
                op_items.append((op["operator_name"], Path(str(op["source_path"])), op["id_prefix"], op["default_stop_label"], op["default_route_label"]))

        stops_queries: List[str] = []
        routes_queries: List[str] = []
        conn = get_duckdb_connection(config, context_id="gtfs_extraction")
        try:
            for operator_name, op_dir, id_prefix, def_stop, def_route in op_items:
                if not op_dir.exists() or not op_dir.is_dir():
                    raise FileNotFoundError(f"[GLOBAL-ARC-27] GTFS directory missing for '{operator_name}': {op_dir}")
                stops_queries.append(cls.build_operator_stop_query(conn, operator_name, op_dir, stop_cases, id_prefix, def_stop))
                route_q = cls.build_operator_route_query(operator_name, op_dir, route_cases, id_prefix, def_route, min_stops)
                if route_q is not None:
                    routes_queries.append(route_q)
            for queries, fname in ((stops_queries, "transit_stop_baseline.parquet"), (routes_queries, "transit_route_baseline.parquet")):
                if queries:
                    out_file = baseline_dir / fname
                    conn.execute(
                        f"COPY (WITH combined AS ({' UNION ALL '.join(queries)}) SELECT * FROM combined) "
                        f"TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
                    )
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] GTFS Parquet Extraction failed: {e}")
            raise RuntimeError(f"[GLOBAL-ARC-27] GTFS Parquet Extraction failed: {e}") from e
        finally:
            conn.close()

    @classmethod
    def build_baseline(cls: Any, config: Dict[str, Any]) -> None:
        active_profile = resolve_active_gtfs_profile(config)
        ref_date, st_win = str(active_profile["transit_reference_date"]), str(active_profile["stop_times_window"])
        patched_root = Path(str(config["global.gtfs_patched_base_dir"]))
        temp_root = Path(str(config["engine.temp_dir"]))
        stage_dir = temp_root / f"gtfs_patched_stage_{os.getpid()}"
        conn = get_duckdb_connection(config, context_id="gtfs_patch")
        try:
            resolved_ops = cls.resolve_all_operator_sources(config, active_profile, conn=conn)
            bundle_hash, _ = compute_gtfs_bundle_fingerprint(config, operators_resolved=resolved_ops)
            patched_dir = patched_root / bundle_hash
            baseline_dir = Path(str(config["global.transit_baseline_dir"])) / bundle_hash
            baseline_dir.mkdir(parents=True, exist_ok=True)
            patched_root.mkdir(parents=True, exist_ok=True)
            for op in resolved_ops:
                src_p = Path(str(op["source_path"]))
                cls._unzip_and_set_permissions(src_p.parent, {op["operator_name"]: op["folder_name"]}, target_dir=stage_dir)
                op_dir = stage_dir / op["folder_name"]
                if op_dir.is_dir():
                    cls._prune_and_patch_gtfs(op_dir, conn, ref_date, config, prune_wkt=str(op["prune_wkt"]), stop_times_window=st_win)
            if patched_dir.exists():
                shutil.rmtree(patched_dir)
            shutil.move(stage_dir.as_posix(), patched_dir.as_posix())
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}")
            raise RuntimeError(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}") from e
        finally:
            conn.close()
            if stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)
        cls._extract_gtfs_parquets(config, baseline_dir, gtfs_source_dir=patched_dir)
