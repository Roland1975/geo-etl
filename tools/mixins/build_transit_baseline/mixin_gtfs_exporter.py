# tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py

import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple

from core.engine import get_duckdb_connection
from core.logic_infra_swap_and_healthcheck import check_valhalla_multimodal_health as _core_check_valhalla_multimodal_health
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
        return _core_check_valhalla_multimodal_health(
            config,
            osm_pbf_path=osm_pbf_path,
            check_http=check_http,
            quiet_errors=quiet_errors,
        )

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
