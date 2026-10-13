# executors/exec_26_polyfill_isochrones.py
# VERSION ID: 01
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_26_polyfill_isochrones import IsochronePolyfillProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


def _execute_and_export(
    config: Dict[str, Any],
    raw_iso_expr: str,
    table_name: str,
    out_parquet: Path,
    profile: Dict[str, Any],
    task_label: str
) -> int:
    target_res = int(profile["target_res"])
    logger.info(f"Computing Flat H3 Polyfill '{profile['mode']}' ({profile['contour']}m) at Resolution {target_res}...")

    context_id = f"exec_polyfill_{task_label}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = IsochronePolyfillProcessor(conn=conn, config=config)

    try:
        processor.process_polyfill(
            raw_iso_expr=raw_iso_expr,
            output_table_name=table_name,
            target_res=target_res
        )

        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0

        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            try:
                row_group_size = int(config["global.parquet_row_group_size"])
            except KeyError:
                raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")

            conn.execute(
                f"COPY (SELECT * FROM {table_name} ORDER BY origin_h3_res10, isochrone_h3_cell) "
                f"TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )

            contract = ParquetContractValidator.get_flat_h3_schema_contract()
            ParquetContractValidator.validate_file(
                conn, out_parquet, contract, require_misc=False, rule_tag="[REG-H3-SCH-03]"
            )

        logger.info(
            f"Successfully polyfilled {task_label} -> \033[1;92m{count}\033[0m flat H3 cells saved."
        )
        return int(count)
    except Exception as e:
        logger.error(f"Critical execution error in Polyfill Executor '{task_label}': {e}")
        raise e
    finally:
        processor.cleanup()
        conn.close()


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [GLOBAL-ARC-47] Alias 26: CPU-Bound H3 Polyfill Engine.
    Reads raw WKB geometries from Alias 25 and generates the Z-Ordered Flat H3 Coverage Matrix
    using ProcessPoolExecutor [GLOBAL-ARC-48] and PyArrow Zero-Copy [GLOBAL-ARC-49].
    """
    logger.info(f"Starting Executor: H3 Polyfill Engine (CPU Bound / ProcessPool) under alias '{alias_name}'.")

    try:
        routing_profiles = config["global.routing_profiles"]
        toi_name = str(config["global.toi_name"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise

    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)

    total_cells_saved = 0

    for profile in routing_profiles:
        try:
            mode = str(profile["mode"])
            contour = int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
            raise

        task_label = f"{mode}-{contour}m"
        raw_filename = f"isochrones_{mode}_{contour}m_{toi_name}.parquet"

        raw_file = None
        for dep_dir in inputs_dict.values():
            candidate = dep_dir / raw_filename
            if candidate.exists():
                raw_file = candidate
                break

        if not raw_file:
            logger.warning(f"Raw WKB Isochrone file '{raw_filename}' missing in upstream dependencies. Skipping {task_label}.")
            continue

        raw_iso_expr = f"read_parquet('{raw_file.as_posix()}')"
        out_table = f"out_polyfill_{mode}_{contour}"
        out_parquet = out_dir / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"

        total_cells_saved += _execute_and_export(
            config, raw_iso_expr, out_table, out_parquet, profile, task_label
        )

    logger.info(
        f"H3 Polyfill processing concluded. Total flat H3 cells saved: \033[1;92m{total_cells_saved}\033[0m."
    )

    exported_files = sorted(out_dir.glob("isochrones_*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)