# tools/build_transit_baseline.py
# VERSION ID: 11

import logging
from pathlib import Path
import sys
from typing import Any, Dict, List

sys.path.append(str(Path(__file__).parent.parent))

from config.settings import CONFIG
from core.engine import get_duckdb_connection
from tools.gtfs_pruner import _prune_and_patch_gtfs, _unzip_and_set_permissions
from tools.mixins.build_transit_baseline import (
    build_operator_route_query,
    build_operator_stop_query,
)

logger = logging.getLogger(__name__)

__all__ = [
    "_unzip_and_set_permissions",
    "_prune_and_patch_gtfs",
    "_extract_gtfs_parquets",
    "build_baseline",
]


def _extract_gtfs_parquets(config: Dict[str, Any], baseline_dir: Path) -> None:
    logger.info(f"Extracting Multi-Operator National GTFS Parquets to {baseline_dir.as_posix()}...")
    base_dir = Path(str(config["global.gtfs_base_dir"]))
    folders = config["global.gtfs_folders"]
    rt_map = config["global.transit_route_types"]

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
                build_operator_stop_query(conn, operator_name, op_dir, stop_cases)
            )
            route_q = build_operator_route_query(operator_name, op_dir, route_cases)
            if route_q is not None:
                routes_queries.append(route_q)

        targets = (
            (stops_queries, "transit_stop_baseline.parquet", "Stops"),
            (routes_queries, "transit_route_baseline.parquet", "Routes"),
        )
        for queries, fname, label in targets:
            if queries:
                out_file = baseline_dir / fname
                conn.execute(
                    f"COPY (WITH combined AS ({' UNION ALL '.join(queries)}) SELECT * FROM combined) "
                    f"TO '{out_file.as_posix()}' (FORMAT PARQUET)"
                )
                res_cnt = conn.execute(
                    f"SELECT COUNT(*) FROM read_parquet('{out_file.as_posix()}')"
                ).fetchone()
                cnt_val = res_cnt[0] if res_cnt else 0
                logger.info(
                    f"   -> [REG-GTFS-01] Extracted National Multi-GTFS {label} -> "
                    f"\033[1;92m{cnt_val}\033[0m entries."
                )
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] GTFS Parquet Extraction failed: {e}")
        raise e
    finally:
        conn.close()


def build_baseline(config: Dict[str, Any]) -> None:
    logger.info("Starting Transit Baseline Build (Valhalla & GTFS Preparation).")
    base_dir = Path(str(config["global.gtfs_base_dir"]))
    folders = config["global.gtfs_folders"]
    baseline_dir = Path(str(config["global.transit_baseline_dir"]))
    baseline_dir.mkdir(parents=True, exist_ok=True)

    _unzip_and_set_permissions(base_dir, folders)
    ref_date = str(config["global.transit_reference_date"])
    conn = get_duckdb_connection(config, context_id="gtfs_patch")
    try:
        for _, folder_name in folders.items():
            op_dir = base_dir / folder_name
            if op_dir.exists() and op_dir.is_dir():
                _prune_and_patch_gtfs(op_dir, conn, ref_date)
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Critical failure during GTFS calendar patching: {e}")
        raise e
    finally:
        conn.close()
    _extract_gtfs_parquets(config, baseline_dir)
    logger.info("Transit Baseline completed successfully.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    build_baseline(CONFIG)