# executors/exec_10_build_entity_store.py
# VERSION ID: 06
import logging
from pathlib import Path
from typing import Dict, Any

from core.logic_10_build_entity_store import SpatialIndexingProcessor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import (
    trigger_continuous_audits,
    format_dual_docker_telemetry
)
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)


def _execute_and_export(
    config: Dict[str, Any],
    source_expr: str,
    table_name: str,
    out_parquet: Path,
    theme: str,
    feature_type: str,
    toi_bbox: list,
    h3_resolutions: list,
    segmentize_step_m: float
) -> int:
    logger.info(f"Executing H3 Indexing & Geometry processing for: {theme}_{feature_type}...")

    # [GLOBAL-ARC-42] Master connection (no 'worker' in context_id) unlocks all cpu_max_workers C++ threads
    context_id = f"exec_idx_{theme}_{feature_type}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = SpatialIndexingProcessor(
        conn,
        toi_bbox,
        h3_resolutions,
        segmentize_step_m,
        config=config
    )

    try:
        processor.process_feature(
            source_expression=source_expr,
            output_table_name=table_name,
            theme=theme,
            feature_type=feature_type,
            stream_view=True
        )
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0

        # [GLOBAL-ARC-25], [GLOBAL-ARC-43] & [GLOBAL-ARC-44] Zero-RAM VIEW Streaming & Parquet Throttling
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            row_group_clause = (
                f", ROW_GROUP_SIZE {int(config['global.parquet_row_group_size'])}"
                if "global.parquet_row_group_size" in config
                else ""
            )
            logger.info(f"Exporting {theme}_{feature_type} Master Table to Parquet...")
            conn.execute(
                f"COPY (SELECT * FROM {table_name}) TO '{out_parquet.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD'{row_group_clause})"
            )

            contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=False)
            ParquetContractValidator.validate_file(
                conn, out_parquet, contract, require_misc=True, rule_tag="[REG-H3-SCH-01]"
            )

        telemetry_str = format_dual_docker_telemetry()
        logger.info(
            f"Successfully processed {theme}_{feature_type} -> \033[1;92m{count}\033[0m entries saved. | {telemetry_str}"
        )
    except Exception as e:
        logger.error(f"Critical execution error in Spatial Indexing for '{theme}_{feature_type}': {e}")
        raise e
    finally:
        processor.cleanup()
        conn.close()
    return int(count)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Spatial Anchoring, Master Densification & Smart Routing.
    [GLOBAL-ARC-42], [GLOBAL-ARC-48] & [GLOBAL-ARC-49] Combines Master C++ multi-threading
    for spatial clipping/reprojection with ProcessPoolExecutor ('spawn') workers for H3 indexing.
    """
    logger.info(f"Starting Executor: Spatial Indexing & H3 Polyfill under alias '{alias_name}'.")

    try:
        toi_name = str(config["global.toi_name"])
        toi_bbox = config["global.toi"]
        h3_resolutions = config["global.h3_resolutions"]
        segmentize_step_m = float(config["global.segmentize_step_m"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise

    schemas_to_run = [
        s for s in OVERTURE_SCHEMAS
        if (f"{alias_name}.{s}" in config and bool(config[f"{alias_name}.{s}"]))
    ]

    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)

    total_saved = 0
    for schema in schemas_to_run:
        theme, feature_type = schema.split("_", 1)

        # [REG-GEN-SRC-01] Interrogate all upstream dependencies resolved by the DAG Dispatcher
        local_input_path = None
        for dep_dir in inputs_dict.values():
            candidate = dep_dir / f"{schema}_{toi_name}.parquet"
            if candidate.exists():
                local_input_path = candidate
                break
            candidate_raw = dep_dir / f"raw_{schema}_{toi_name}.parquet"
            if candidate_raw.exists():
                local_input_path = candidate_raw
                break

        if not local_input_path:
            logger.warning(f"Source file for {schema} not found in any upstream dependency. Skipping.")
            continue

        source_expr = f"read_parquet('{local_input_path.as_posix()}')"
        output_table_name = f"out_master_{schema}"
        output_parquet_path = out_dir / f"{schema}_{toi_name}.parquet"

        total_saved += _execute_and_export(
            config,
            source_expr,
            output_table_name,
            output_parquet_path,
            theme,
            feature_type,
            toi_bbox,
            h3_resolutions,
            segmentize_step_m
        )

    logger.info(
        f"Spatial Indexing processing successfully concluded. Total geometries processed: \033[1;92m{total_saved}\033[0m."
    )

    exported_files = sorted(out_dir.glob("*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)