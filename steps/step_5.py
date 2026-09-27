# steps/step_5.py
# VERSION ID: ST540
import logging
from pathlib import Path
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.engine import get_duckdb_connection
from core.logic_step_5 import Step5MetricsProcessor
from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], matrix_expr: str, fs_expr: str, table_name: str, out_parquet: Path, resolution: int, task_label: str) -> int:
    logger.info(f"Processing Accessibility Metrics for {task_label} (Base Res {resolution})...")
    
    context_id = f"step5_{task_label}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step5MetricsProcessor(conn)
    
    try:
        processor.process_metrics(
            matrix_expr=matrix_expr, 
            fs_expr=fs_expr, 
            output_table_name=table_name, 
            resolution=resolution
        )
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        if bool(config["global.export_parquet"]):
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
            
            # [GLOBAL-ARC-27] Enforce Step 5 Data Contract
            contract = ParquetContractValidator.get_metrics_schema_contract()
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False)
            
        logger.info(f"Successfully processed metrics for {task_label} -> \033[1;92m{count}\033[0m origins consolidated.")
        return int(count)
        
    except Exception as e:
        logger.error(f"Critical execution error in Step 5 Thread '{task_label}': {e}")
        raise e
    finally:
        conn.close()

def run_step_5(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-METRICS-01] Analytical Consolidation & Accessibility Metrics.
    Loops through dynamically generated Step 4 Isochrones and joins them against the Step 3 Feature Store.
    """
    if not bool(config["step_5.enabled"]):
        logger.info("Step 5 (Metrics Consolidation) is explicitly disabled. Skipping.")
        return

    logger.info("📈 Starting Step 5: Analytical Consolidation & Metrics Generation.")

    h3_resolutions = config["step_1.h3_resolutions"]
    if not isinstance(h3_resolutions, list) or not h3_resolutions:
        raise ValueError("[GLOBAL-ARC-25] step_1.h3_resolutions must be a non-empty list.")
    
    # We use the widest/base resolution defined in the pipeline to maximize network reach evaluation
    base_res = int(h3_resolutions[0])
    toi_name = str(config["global.toi_name"])
    
    step5_run_dir = run_dir / "step_5"
    step5_run_dir.mkdir(parents=True, exist_ok=True)
    
    # Routing Strategies
    step3_input_dir = Path(str(config["step_5.input_dir_step_3"])) if str(config["step_5.input_dir_step_3"]) else run_dir / "step_3"
    step4_input_dir = Path(str(config["step_5.input_dir_step_4"])) if str(config["step_5.input_dir_step_4"]) else run_dir / "step_4"

    fs_file = list(step3_input_dir.glob(f"feature_store_res{base_res}_*.parquet"))
    if not fs_file:
        logger.warning(f"Feature Store file for resolution {base_res} not found in {step3_input_dir}. Skipping Step 5.")
        return
    fs_expr = f"read_parquet('{fs_file[0].as_posix()}')"

    matrix_files = list(step4_input_dir.glob("isochrones_*.parquet"))
    if not matrix_files:
        logger.warning(f"No Coverage Matrix files found in {step4_input_dir}. Skipping Step 5.")
        return

    total_saved = 0
    
    with ThreadPoolExecutor(max_workers=min(len(matrix_files), 6)) as executor:
        futures_map = {}
        
        for matrix_file in matrix_files:
            # isochrones_auto_5m_uccle.parquet -> auto_5m
            parts = matrix_file.name.replace("isochrones_", "").replace(f"_{toi_name}.parquet", "").replace(".parquet", "")
            task_label = parts
            
            out_table = f"out_metrics_{task_label.replace('-', '_')}"
            out_parquet = step5_run_dir / f"metrics_{task_label}_{toi_name}.parquet"
            matrix_expr = f"read_parquet('{matrix_file.as_posix()}')"
            
            future = executor.submit(_execute_and_export, config, matrix_expr, fs_expr, out_table, out_parquet, base_res, task_label)
            futures_map[future] = task_label
            
        for future in as_completed(futures_map):
            task_id = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing metrics for {task_id}: {str(e)}")
                raise e
                
    logger.info(f"Step 5 metrics processing successfully concluded. Total origins exported: \033[1;92m{total_saved}\033[0m.")