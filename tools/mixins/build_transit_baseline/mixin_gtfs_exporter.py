# tools/mixins/build_transit_baseline/mixin_gtfs_exporter.py
# VERSION ID: 04

import logging
from pathlib import Path
from typing import Any, Dict, List

from core.engine import get_duckdb_connection

logger = logging.getLogger(__name__)


class GtfsExporterMixin:
    """[REG-GTFS-01] & [GLOBAL-ARC-27] Multi-operator GTFS Parquet extractor and baseline orchestrator mixin."""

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
