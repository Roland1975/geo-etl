# tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py

import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional
import requests

from core.engine import get_duckdb_connection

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
        gtfs_dir = Path(str(config["global.gtfs_base_dir"]))
        if not resolved_pbf.is_file() or not gtfs_dir.is_dir():
            logger.error(f"[REG-VAL-06] [GLOBAL-ARC-27] Missing Valhalla build prerequisite: pbf={resolved_pbf}, gtfs={gtfs_dir}")
            raise FileNotFoundError(
                f"[REG-VAL-06] [GLOBAL-ARC-27] Missing Valhalla build prerequisite: pbf={resolved_pbf} (exists={resolved_pbf.is_file()}), gtfs={config['global.gtfs_base_dir']}"
            )
        if not check_http:
            logger.info("[REG-VAL-06] Valhalla compilation prerequisites verified (OSM PBF & GTFS folder OK).")
            return {"prereqs_ok": True, "endpoints": {}}

        api_urls = [str(u).rstrip("/") for u in config["global.valhalla_health_api_urls"]]
        timeout_s = int(config["global.valhalla_health_timeout_sec"])
        orig_lat = float(config["global.valhalla_health_probe_origin_lat"])
        orig_lon = float(config["global.valhalla_health_probe_origin_lon"])
        tgt_lat = float(config["global.valhalla_health_probe_target_lat"])
        tgt_lon = float(config["global.valhalla_health_probe_target_lon"])
        transit_radius_m = int(config["global.valhalla_health_transit_radius_m"])
        min_route_time_s = float(config["global.valhalla_health_min_route_time_sec"])
        ref_d = str(config["global.transit_reference_date"]).strip().strip('"').strip("'")
        ref_t = str(config["global.transit_reference_time"]).strip().strip('"').strip("'")
        dt_val = f"{ref_d}T{ref_t}"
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
                        avail_status == 200
                        and isinstance(avail_body, list)
                        and len(avail_body) > 0
                        and isinstance(avail_body[0], dict)
                        and bool(avail_body[0].get("istransit")) is True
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
                        json={
                            "locations": [{"lat": orig_lat, "lon": orig_lon}, {"lat": tgt_lat, "lon": tgt_lon}],
                            "costing": "multimodal",
                            "date_time": {"type": 1, "value": dt_val},
                        },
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
        base_dir = gtfs_source_dir if gtfs_source_dir is not None else Path(str(config["global.gtfs_base_dir"]))
        sources = [r for r in cls.load_gtfs_sources_cfg(config) if r["enabled"] == "true"]
        rt_rows = [r for r in cls.load_gtfs_route_types_cfg(config) if r["enabled"] == "true"]
        min_stops = int(config["global.gtfs_min_stops_per_trip"])
        rg_size = int(config["global.parquet_row_group_size"])

        stop_cases = " ".join([
            f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['stop_label']}'"
            for rt in rt_rows
        ])
        route_cases = " ".join([
            f"WHEN CAST(r.route_type AS VARCHAR) = '{rt['gtfs_route_type_code']}' THEN '{rt['route_label']}'"
            for rt in rt_rows
        ])
        stops_queries: List[str] = []
        routes_queries: List[str] = []

        conn = get_duckdb_connection(config, context_id="gtfs_extraction")
        try:
            for src in sources:
                operator_name = src["operator_name"]
                op_dir = base_dir / src["folder_name"]
                if not op_dir.exists() or not op_dir.is_dir():
                    raise FileNotFoundError(
                        f"[GLOBAL-ARC-27] GTFS directory missing for '{operator_name}': {op_dir}"
                    )
                stops_queries.append(
                    cls.build_operator_stop_query(
                        conn, operator_name, op_dir, stop_cases, src["id_prefix"], src["default_stop_label"]
                    )
                )
                route_q = cls.build_operator_route_query(
                    operator_name, op_dir, route_cases, src["id_prefix"], src["default_route_label"], min_stops
                )
                if route_q is not None:
                    routes_queries.append(route_q)

            for queries, fname in (
                (stops_queries, "transit_stop_baseline.parquet"),
                (routes_queries, "transit_route_baseline.parquet"),
            ):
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
        raw_gtfs_dir = Path(str(config["global.gtfs_base_dir"]))
        gtfs_release = str(config["global.gtfs_release"]).strip().strip('"').strip("'")
        ref_date = str(config["global.transit_reference_date"]).strip().strip('"').strip("'")
        patched_root = Path(str(config["global.gtfs_patched_base_dir"]))
        baseline_dir = Path(str(config["global.transit_baseline_dir"])) / gtfs_release
        temp_root = Path(str(config["engine.temp_dir"]))
        sources = [r for r in cls.load_gtfs_sources_cfg(config) if r["enabled"] == "true"]
        folders = {r["operator_name"]: r["folder_name"] for r in sources}
        baseline_dir.mkdir(parents=True, exist_ok=True)
        patched_root.mkdir(parents=True, exist_ok=True)
        stage_dir = temp_root / f"gtfs_patched_stage_{os.getpid()}"
        patched_dir = patched_root / f"{gtfs_release}_{ref_date}"
        conn = get_duckdb_connection(config, context_id="gtfs_patch")
        try:
            cls._unzip_and_set_permissions(raw_gtfs_dir, folders, target_dir=stage_dir)
            for folder_name in folders.values():
                op_dir = stage_dir / folder_name
                if op_dir.is_dir():
                    cls._prune_and_patch_gtfs(op_dir, conn, ref_date, config)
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
