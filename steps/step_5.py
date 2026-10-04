# steps/step_5.py
# VERSION ID: 03
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_step_5 import Step5MetricsProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], matrix_expr: str, fs_expr: str, table_name: str, out_parquet: Path, target_res: int, task_label: str) -> int:
    logger.info(f"Processing Accessibility Metrics for {task_label} (Target Res {target_res})...")
    
    context_id = f"step5_{task_label}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step5MetricsProcessor(conn)
    
    try:
        processor.process_metrics(
            matrix_expr=matrix_expr, 
            fs_expr=fs_expr, 
            output_table_name=table_name, 
            target_res=target_res
        )
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        if bool(config["global.export_parquet"]):
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
            
            # [GLOBAL-ARC-36] Zero Trust Pre-Export Validation (SSOT Shield)
            contract = ParquetContractValidator.get_metrics_schema_contract()
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False, rule_tag="[REG-METRICS-01]")
            logger.info(f"   [✔] Data Contract [REG-METRICS-01] validated successfully.")
            
        logger.info(f"Successfully processed metrics for {task_label} -> \033[1;92m{count}\033[0m origins consolidated.")
        return int(count)
        
    except Exception as e:
        logger.error(f"Critical execution error in Step 5 Thread '{task_label}': {e}")
        raise e
    finally:
        conn.close()

def run_step_5(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-METRICS-01] Analytical Consolidation & Metrics.
    Loops through dynamically generated Step 4 Macro/Micro tables and joins them against the Step 3 Feature Store.
    """
    if not bool(config["step_5.enabled"]):
        logger.info("Step 5 (Metrics Consolidation) is explicitly disabled. Skipping.")
        return

    logger.info("📈 Starting Step 5: Analytical Consolidation & Multimodal Metrics Generation.")

    routing_profiles = config["step_4.routing_profiles"]
    if not isinstance(routing_profiles, list):
        raise ValueError("[GLOBAL-ARC-25] step_4.routing_profiles must be a valid list.")
        
    toi_name = str(config["global.toi_name"])
    
    step5_run_dir = run_dir / "step_5"
    step5_run_dir.mkdir(parents=True, exist_ok=True)
    
    # Routing Strategies
    step3_input_dir = Path(str(config["step_5.input_dir_step_3"])) if str(config["step_5.input_dir_step_3"]) else run_dir / "step_3"
    step4_input_dir = Path(str(config["step_5.input_dir_step_4"])) if str(config["step_5.input_dir_step_4"]) else run_dir / "step_4"

    matrix_files = list(step4_input_dir.glob("isochrones_*.parquet"))
    if not matrix_files:
        logger.warning(f"No Macro/Micro Coverage tables found in {step4_input_dir}. Skipping Step 5.")
        return

    # [GLOBAL-ARC-31] Centralized task dispatching
    tasks = []
    for matrix_file in matrix_files:
        # isochrones_auto_5m_uccle.parquet -> auto_5m
        parts = matrix_file.name.replace("isochrones_", "").replace(f"_{toi_name}.parquet", "").replace(".parquet", "")
        task_label = parts
        
        # Dynamically map the correct target_res from the routing profile
        target_res = 9
        task_costing = task_label.split('_')[0]
        task_contour = task_label.split('_')[1].replace('m', '')
        for p in routing_profiles:
            if str(p.get("mode")) == task_costing and str(p.get("contour")) == task_contour:
                target_res = int(p.get("target_res", 9))
                break
                
        fs_file = list(step3_input_dir.glob(f"feature_store_res{target_res}_*.parquet"))
        if not fs_file:
            logger.warning(f"Feature Store file for resolution {target_res} not found in {step3_input_dir} for {task_label}. Skipping.")
            continue
            
        fs_expr = f"read_parquet('{fs_file[0].as_posix()}')"
        out_table = f"out_metrics_{task_label.replace('-', '_')}"
        out_parquet = step5_run_dir / f"metrics_{task_label}_{toi_name}.parquet"
        matrix_expr = f"read_parquet('{matrix_file.as_posix()}')"
        
        args = (config, matrix_expr, fs_expr, out_table, out_parquet, target_res, task_label)
        tasks.append((_execute_and_export, args, task_label))
        
    total_saved = execute_concurrent_batch(tasks, max_workers=min(len(matrix_files), 6))
    logger.info(f"Step 5 metrics processing successfully concluded. Total origins exported: \033[1;92m{total_saved}\033[0m.")