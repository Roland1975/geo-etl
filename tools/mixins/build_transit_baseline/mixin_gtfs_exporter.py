# tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py

import logging
from pathlib import Path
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

        api_urls = [str(u).rstrip("/") for u in config["probe_regional_macro_routes.valhalla_api_urls"]]
        timeout_s = int(config["probe_regional_macro_routes.valhalla_timeout_sec"])
        ref_d = str(config["global.transit_reference_date"]).strip().strip('"').strip("'")
        ref_t = str(config["global.transit_reference_time"]).strip().strip('"').strip("'")
        dt_val = f"{ref_d}T{ref_t}"
        results_by_url: Dict[str, Dict[str, Any]] = {}
        session = requests.Session()
        try:
            for api_url in api_urls:
                r_avail: Any = None
                avail_body: Any = None
                try:
                    r_avail = session.post(
                        f"{api_url}/transit_available",
                        json={"locations": [{"lat": 50.8456, "lon": 4.3571, "radius": 5000}]},
                        timeout=timeout_s,
                    )
                    avail_body = r_avail.json() if r_avail.status_code == 200 else getattr(r_avail, "text", "")
                    is_transit = (
                        r_avail.status_code == 200
                        and isinstance(avail_body, list)
                        and len(avail_body) > 0
                        and isinstance(avail_body[0], dict)
                        and bool(avail_body[0].get("istransit")) is True
                    )
                except Exception as exc:
                    avail_body, is_transit = str(exc), False
                if not is_transit:
                    logger.error(f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla /transit_available probe failed on {api_url}: {avail_body}")
                    raise RuntimeError(
                        f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla /transit_available probe failed on {api_url}: istransit=False or invalid response (status={getattr(r_avail, 'status_code', 'ERR')}, body={avail_body})"
                    )

                r_route: Any = None
                route_body: Any = None
                route_time_s = 0.0
                try:
                    r_route = session.post(
                        f"{api_url}/route",
                        json={
                            "locations": [{"lat": 50.8456, "lon": 4.3571}, {"lat": 50.8126, "lon": 4.3547}],
                            "costing": "multimodal",
                            "date_time": {"type": 1, "value": dt_val},
                        },
                        timeout=timeout_s,
                    )
                    route_body = r_route.json() if r_route.status_code == 200 else getattr(r_route, "text", "")
                    if r_route.status_code == 200 and isinstance(route_body, dict):
                        route_time_s = float(route_body.get("trip", {}).get("summary", {}).get("time", 0) or 0)
                except Exception as exc:
                    route_body, route_time_s = str(exc), 0.0
                if getattr(r_route, "status_code", 0) != 200 or route_time_s <= 0:
                    logger.error(f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla multimodal /route probe failed on {api_url}: {route_body}")
                    raise RuntimeError(
                        f"[REG-VAL-06] [GLOBAL-ARC-27] Valhalla multimodal /route probe failed on {api_url} at {dt_val} (status={getattr(r_route, 'status_code', 'ERR')}, body={route_body})"
                    )

                results_by_url[api_url] = {"istransit": True, "multimodal_time_s": route_time_s}
                logger.info(f"[REG-VAL-06] Valhalla multimodal health OK on {api_url} (istransit=True, time={route_time_s:.1f}s).")
        finally:
            session.close()
        return {"prereqs_ok": True, "date_time": dt_val, "endpoints": results_by_url}

    @classmethod
    def _extract_gtfs_parquets(cls: Any, config: Dict[str, Any], baseline_dir: Path) -> None:
        base_dir = Path(str(config["global.gtfs_base_dir"]))
        folders = config["global.gtfs_folders"]
        rt_map = config["global.transit_route_types"]
        rg_size = int(config["global.parquet_row_group_size"])

        stop_cases = " ".join([
            f"WHEN CAST(r.route_type AS VARCHAR) = '{k}' THEN '{v['stop_label']}'"
            for k, v in rt_map.items()
        ])
        route_cases = " ".join([
            f"WHEN CAST(r.route_type AS VARCHAR) = '{k}' THEN '{v['route_label']}'"
            for k, v in rt_map.items()
        ])
        stops_queries: List[str] = []
        routes_queries: List[str] = []

        conn = get_duckdb_connection(config, context_id="gtfs_extraction")
        try:
            for operator_name, folder_name in folders.items():
                op_dir = base_dir / folder_name
                if not op_dir.exists() or not op_dir.is_dir():
                    raise FileNotFoundError(
                        f"[GLOBAL-ARC-27] GTFS directory missing for '{operator_name}': {op_dir}"
                    )
                stops_queries.append(
                    cls.build_operator_stop_query(conn, operator_name, op_dir, stop_cases)
                )
                route_q = cls.build_operator_route_query(operator_name, op_dir, route_cases)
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
        base_dir = Path(str(config["global.gtfs_base_dir"]))
        folders = config["global.gtfs_folders"]
        baseline_dir = Path(str(config["global.transit_baseline_dir"]))
        baseline_dir.mkdir(parents=True, exist_ok=True)

        cls._unzip_and_set_permissions(base_dir, folders)
        ref_date = str(config["global.transit_reference_date"])
        conn = get_duckdb_connection(config, context_id="gtfs_patch")
        try:
            for _, folder_name in folders.items():
                op_dir = base_dir / folder_name
                if op_dir.exists() and op_dir.is_dir():
                    cls._prune_and_patch_gtfs(op_dir, conn, ref_date)
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}")
            raise RuntimeError(
                f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}"
            ) from e
        finally:
            conn.close()
        cls._extract_gtfs_parquets(config, baseline_dir)
