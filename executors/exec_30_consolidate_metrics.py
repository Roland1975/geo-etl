# executors/exec_30_consolidate_metrics.py
# VERSION ID: 10
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_30_consolidate_metrics import MetricsConsolidationProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import (
    execute_concurrent_batch,
    get_max_threads,
    trigger_continuous_audits
)

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], matrix_expr: str, fs_expr: str, table_name: str, out_parquet: Path, target_res: int, task_label: str) -> int:
    logger.info(f"Processing Accessibility Metrics for {task_label} (Target Res {target_res})...")
    
    context_id = f"exec_metrics_{task_label}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    # [GLOBAL-ARC-24] Fix: The configuration dict is passed directly to the processor
    processor = MetricsConsolidationProcessor(conn, config)
    
    try:
        processor.process_metrics(
            matrix_expr=matrix_expr, 
            fs_expr=fs_expr, 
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
                
            # [GLOBAL-ARC-43] Parquet Row Group sizing (Anti-Spike)
            logger.info(f"       -> Streaming final GeoParquet from flushed intermediate chunks...")
            conn.execute(f"COPY (SELECT * FROM {table_name}) TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})")
            
            # [GLOBAL-ARC-36] Zero Trust Pre-Export Validation
            contract = ParquetContractValidator.get_metrics_schema_contract()
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False, rule_tag="[REG-METRICS-01]")
            logger.info(f"   [✔] Data Contract [REG-METRICS-01] validated successfully.")
            
        logger.info(f"Successfully processed metrics for {task_label} -> \033[1;92m{count}\033[0m origins consolidated.")
        return int(count)
        
    except Exception as e:
        logger.error(f"Critical execution error in Metrics Consolidation Thread '{task_label}': {e}")
        raise e
    finally:
        processor.cleanup()
        conn.close()

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    logger.info(f"Starting Executor: Analytical Consolidation & Multimodal Metrics under alias '{alias_name}'.")

    try:
        routing_profiles = config["global.routing_profiles"]
        if not isinstance(routing_profiles, list):
            raise ValueError("[GLOBAL-ARC-25] global.routing_profiles must be a valid list.")
            
        toi_name = str(config["global.toi_name"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise
    
    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)

    tasks = []
    for profile in routing_profiles:
        try:
            costing = str(profile["mode"])
            contour = int(profile["contour"])
            target_res = int(profile["target_res"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Profile missing mandatory key: {e}")
            raise
            
        task_label = f"{costing}_{contour}m"
        fs_filename = f"feature_store_res{target_res}_{toi_name}.parquet"
        matrix_filename = f"isochrones_{task_label}_{toi_name}.parquet"
        
        fs_file = None
        matrix_file = None
        
        for dep_dir in inputs_dict.values():
            if not fs_file:
                candidate_fs = dep_dir / fs_filename
                if candidate_fs.exists():
                    fs_file = candidate_fs
            if not matrix_file:
                candidate_matrix = dep_dir / matrix_filename
                if candidate_matrix.exists():
                    matrix_file = candidate_matrix
        
        if not matrix_file:
            logger.warning(f"Isochrone matrix missing for {task_label} in upstream dependencies. Skipping.")
            continue
            
        if not fs_file:
            logger.warning(f"Feature Store missing for target_res={target_res} in upstream dependencies. Skipping.")
            continue
            
        fs_expr = f"read_parquet('{fs_file.as_posix()}')"
        out_table = f"out_metrics_{task_label.replace('-', '_')}"
        out_parquet = out_dir / f"metrics_{task_label}_{toi_name}.parquet"
        matrix_expr = f"read_parquet('{matrix_file.as_posix()}')"
        
        args = (config, matrix_expr, fs_expr, out_table, out_parquet, target_res, task_label)
        tasks.append((_execute_and_export, args, task_label))
        
    if not tasks:
        logger.warning(f"No valid Matrix and Feature Store pairs matched in upstream dependencies. Exiting.")
        return
        
    # [GLOBAL-ARC-23] ANTI-OOM PROTECTION
    safe_max_workers = 1
    
    total_saved = execute_concurrent_batch(tasks, max_workers=safe_max_workers)
    logger.info(f"Metrics processing successfully concluded. Total origins exported: \033[1;92m{total_saved}\033[0m.")

    exported_files = list(out_dir.glob("metrics_*.parquet"))
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)