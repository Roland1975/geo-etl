# executors/exec_25_build_isochrones.py
# VERSION ID: 13
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_25_build_isochrones import ValhallaRoutingProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


def _execute_and_export(
    config: Dict[str, Any],
    source_expr: str,
    table_name: str,
    out_parquet: Path,
    profile: Dict[str, Any],
    task_label: str
) -> int:
    logger.info(f"Extracting Raw WKB '{profile['mode']}' ({profile['contour']}m) Isochrones via Origin Preparator (Res 10)...")

    context_id = f"exec_valhalla_{task_label}"
    conn = get_duckdb_connection(config, context_id=context_id)

    processor = ValhallaRoutingProcessor(
        conn=conn,
        config=config
    )

    try:
        processor.process_isochrones(source_expression=source_expr, output_table_name=table_name, profile=profile)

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

            contract = ParquetContractValidator.get_raw_isochrone_schema_contract()
            ParquetContractValidator.validate_file(
                conn, out_parquet, contract, require_misc=False, rule_tag="[GLOBAL-ARC-47]"
            )

        peak_ram = processor.peak_memory_mb
        logger.info(
            f"Successfully extracted {task_label} raw WKB isochrones -> \033[1;92m{count}\033[0m features saved. "
            f"(Peak RAM: {peak_ram:.1f} MB)"
        )
        return int(count)
    except Exception as e:
        logger.error(f"Critical execution error in Valhalla Routing Worker '{task_label}': {e}")
        raise e
    finally:
        processor.cleanup()
        conn.close()


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [GLOBAL-ARC-47] Alias 25: Pure I/O Valhalla WKB Extractor.
    Executes routing profiles sequentially so each profile utilizes 100% of the 128 I/O threads
    without thread-pool multiplication.
    """
    logger.info(f"Starting Executor: Valhalla Raw WKB Extraction (I/O Bound) under alias '{alias_name}'.")

    try:
        routing_profiles = config["global.routing_profiles"]
        toi_name = str(config["global.toi_name"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise

    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)

    src_filename = f"routing_origins_{toi_name}.parquet"
    src_file = None
    for dep_dir in inputs_dict.values():
        candidate_src = dep_dir / src_filename
        if candidate_src.exists():
            src_file = candidate_src
            break

    if not src_file:
        logger.warning(f"Routing Origins output '{src_filename}' missing in upstream dependencies. Exiting.")
        return

    source_expr = f"read_parquet('{src_file.as_posix()}')"
    total_saved = 0

    for profile in routing_profiles:
        try:
            mode = str(profile["mode"])
            contour = int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
            raise

        task_label = f"{mode}-{contour}m"
        out_table = f"out_iso_raw_{mode}_{contour}"
        out_parquet = out_dir / f"isochrones_{mode}_{contour}m_{toi_name}.parquet"

        total_saved += _execute_and_export(config, source_expr, out_table, out_parquet, profile, task_label)

    logger.info(f"Valhalla WKB Extraction concluded. Total raw isochrones saved: \033[1;92m{total_saved}\033[0m.")

    exported_files = sorted(out_dir.glob("isochrones_*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)