# executors/exec_15_filter_entity_store.py
# VERSION ID: 05
import logging
from pathlib import Path
from typing import Dict, Any

from core.logic_15_filter_entity_store import SemanticFilteringProcessor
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
    cat_filter: list,
    conf: float,
    bldg_min_area: float,
    dedup_res: int
) -> int:
    logger.info(f"Applying semantic and spatial filters for: {theme}_{feature_type}...")

    # [GLOBAL-ARC-42] Master connection (no 'worker' in context_id) unlocks all cpu_max_workers C++ threads
    context_id = f"exec_flt_{theme}_{feature_type}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = SemanticFilteringProcessor(conn)

    try:
        processor.process_feature(
            source_expression=source_expr,
            output_table_name=table_name,
            theme=theme,
            feature_type=feature_type,
            categories_filter=cat_filter,
            confidence_threshold=conf,
            building_min_area_m2=bldg_min_area,
            dedup_h3_resolution=dedup_res
        )

        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0

        # [GLOBAL-ARC-25] & [GLOBAL-ARC-43] Strict lookup & Parquet Writer Throttling
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            row_group_clause = (
                f", ROW_GROUP_SIZE {int(config['global.parquet_row_group_size'])}"
                if "global.parquet_row_group_size" in config
                else ""
            )
            logger.info(f"Exporting filtered {theme}_{feature_type} Master Table to Parquet...")
            conn.execute(
                f"COPY {table_name} TO '{out_parquet.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD'{row_group_clause})"
            )

            h3_resolutions = config["global.h3_resolutions"]
            contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=True)
            ParquetContractValidator.validate_file(
                conn, out_parquet, contract, require_misc=True, rule_tag="[REG-H3-SCH-01]"
            )

        telemetry_str = format_dual_docker_telemetry()
        logger.info(
            f"Successfully filtered {theme}_{feature_type} -> \033[1;92m{count}\033[0m valid entries kept. | {telemetry_str}"
        )
    except Exception as e:
        logger.error(f"Critical execution error in Semantic Filtering for '{theme}_{feature_type}': {e}")
        raise e
    finally:
        conn.close()
    return int(count)


def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Semantic Pruning & Quality Filtering.
    [GLOBAL-ARC-42] & [GLOBAL-ARC-49] Sequential Master execution per theme: allocates 100% of C++ threads
    for fast GROUP BY anti-stacking and vectorized H3 indexing without RAM over-subscription.
    [REG-FLT-SEM-01] Evaluates <schema>_filter_values coupled with the SSOT filter_in definition.
    """
    logger.info(f"Starting Executor: Semantic & Spatial Processing under alias '{alias_name}'.")

    try:
        toi_name = str(config["global.toi_name"])
        bldg_min_area = float(config[f"{alias_name}.building_min_area_m2"])
        dedup_res = int(config[f"{alias_name}.dedup_h3_resolution"])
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

        if not local_input_path:
            logger.warning(f"Source file for {schema} not found in any upstream dependency. Skipping.")
            continue

        try:
            cat_filter = config[f"{alias_name}.{schema}_filter_values"]
            if not isinstance(cat_filter, list):
                raise TypeError(f"{alias_name}.{schema}_filter_values must be a list.")
            confidence = float(config[f"{alias_name}.confidence"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required semantic configuration for active schema {schema}: {e}")
            raise

        source_expr = f"read_parquet('{local_input_path.as_posix()}')"
        output_table_name = f"out_filtered_{schema}"
        output_parquet_path = out_dir / f"{schema}_{toi_name}.parquet"

        total_saved += _execute_and_export(
            config,
            source_expr,
            output_table_name,
            output_parquet_path,
            theme,
            feature_type,
            cat_filter,
            confidence,
            bldg_min_area,
            dedup_res
        )

    logger.info(
        f"Semantic Filtering processing successfully concluded. Grand total saved: \033[1;92m{total_saved}\033[0m entries."
    )

    exported_files = sorted(out_dir.glob("*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)