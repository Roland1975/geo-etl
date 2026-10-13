# executors/exec_27_smooth_isochrones.py
# VERSION ID: 01
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_27_smooth_isochrones import IsochroneSmoothingProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


def _execute_and_export(
    config: Dict[str, Any],
    flat_h3_expr: str,
    table_name: str,
    out_parquet: Path,
    profile: Dict[str, Any],
    task_label: str
) -> int:
    logger.info(f"Smoothing Morphological H3 Hulls for '{profile['mode']}' ({profile['contour']}m)...")

    context_id = f"exec_smooth_{task_label}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = IsochroneSmoothingProcessor(conn=conn, config=config)

    try:
        processor.process_smoothing(
            flat_h3_expr=flat_h3_expr,
            output_table_name=table_name,
            profile=profile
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
                f"COPY (SELECT * FROM {table_name} ORDER BY origin_h3_res10, costing, contour) "
                f"TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )

            contract = ParquetContractValidator.get_smooth_hull_schema_contract()
            ParquetContractValidator.validate_file(
                conn, out_parquet, contract, require_misc=False, rule_tag="[REG-VAL-06]"
            )

        logger.info(
            f"Successfully smoothed {task_label} hulls -> \033[1;92m{count}\033[0m features saved."
        )
        return int(count)
    except Exception as e:
        logger.error(f"Critical execution error in Smoothing Executor '{task_label}': {e}")
        raise e
    finally:
        processor.cleanup()
        conn.close()


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [GLOBAL-ARC-47] Alias 27: Optional CPU-Bound Morphological Hull Engine.
    Reads flat H3 cells from Alias 26 and builds adaptive hulls via ProcessPoolExecutor [GLOBAL-ARC-48].
    """
    logger.info(f"Starting Executor: Adaptive Hull Smoothing (CPU Bound / ProcessPool) under alias '{alias_name}'.")

    try:
        routing_profiles = config["global.routing_profiles"]
        toi_name = str(config["global.toi_name"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise

    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)

    total_saved = 0

    for profile in routing_profiles:
        try:
            mode = str(profile["mode"])
            contour = int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
            raise

        task_label = f"{mode}-{contour}m"
        flat_filename = f"isochrones_{mode}_{contour}m_{toi_name}.parquet"

        flat_file = None
        for dep_dir in inputs_dict.values():
            candidate = dep_dir / flat_filename
            if candidate.exists():
                flat_file = candidate
                break

        if not flat_file:
            logger.warning(f"Flat H3 file '{flat_filename}' missing in upstream dependencies. Skipping {task_label}.")
            continue

        flat_h3_expr = f"read_parquet('{flat_file.as_posix()}')"
        out_table = f"out_smooth_{mode}_{contour}"
        out_parquet = out_dir / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"

        total_saved += _execute_and_export(
            config, flat_h3_expr, out_table, out_parquet, profile, task_label
        )

    logger.info(f"Isochrone Hull Smoothing concluded. Total hulls computed: \033[1;92m{total_saved}\033[0m.")

    exported_files = sorted(out_dir.glob("isochrones_*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)