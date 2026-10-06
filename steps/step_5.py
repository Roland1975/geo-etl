# steps/step_5.py
# VERSION ID: 15
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_step_5 import Step5MetricsProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch
from core.utils_execution import generate_txt_audit_step
from steps.utils_audit import export_step_audit_yaml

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
        
        # [GLOBAL-ARC-25] Strict Config Enforcement
        export_pq = bool(config["global.export_parquet"])
            
        if export_pq:
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
            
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
    Loops strictly over defined routing profiles to predict and assert file existence.
    No globbing fallback is used.
    """
    # [GLOBAL-ARC-25] Strict lookup
    if not bool(config["step_5.enabled"]):
        return

    logger.info("📈 Starting Step 5: Analytical Consolidation & Multimodal Metrics Generation.")

    try:
        # [GLOBAL-ARC-25] Cross-step parameter promoted to global
        routing_profiles = config["global.routing_profiles"]
        if not isinstance(routing_profiles, list):
            raise ValueError("[GLOBAL-ARC-25] global.routing_profiles must be a valid list.")
            
        toi_name = str(config["global.toi_name"])
        
        # [REG-GEN-SRC-01] Encapsulated Data Routing Strategy
        load_s3_current = bool(config["step_5.load_step_3_current_run"])
        load_s4_current = bool(config["step_5.load_step_4_current_run"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in Step 5 initialization: {e}")
        raise
    
    step5_run_dir = run_dir / "step_5"
    step5_run_dir.mkdir(parents=True, exist_ok=True)
    
    # ---------------------------------------------------------
    # STRICT INI-DRIVEN FALLBACK RESOLUTION (No Globbing)
    # ---------------------------------------------------------
    if not load_s3_current:
        try:
            step3_input_dir = Path(str(config["step_5.in_fallback_dir_step_3"]))
            logger.info(f"   🔄 Fallback Routing Activated: Reading Feature Store strictly from INI -> {step3_input_dir}")
        except KeyError:
            logger.error("[GLOBAL-ARC-25] 'step_5.in_fallback_dir_step_3' missing.")
            raise
    else:
        step3_input_dir = run_dir / "step_3"

    if not load_s4_current:
        try:
            step4_input_dir = Path(str(config["step_5.in_fallback_dir_step_4"]))
            logger.info(f"   🔄 Fallback Routing Activated: Reading Isochrones strictly from INI -> {step4_input_dir}")
        except KeyError:
            logger.error("[GLOBAL-ARC-25] 'step_5.in_fallback_dir_step_4' missing.")
            raise
    else:
        step4_input_dir = run_dir / "step_4"

    # [GLOBAL-ARC-31] Centralized task dispatching via Strict Prediction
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
        
        # Predict EXACT filenames
        fs_filename = f"feature_store_res{target_res}_{toi_name}.parquet"
        matrix_filename = f"isochrones_{task_label}_{toi_name}.parquet"
        
        fs_file = step3_input_dir / fs_filename
        matrix_file = step4_input_dir / matrix_filename
        
        if not matrix_file.exists():
            logger.warning(f"Isochrone matrix missing: {matrix_file}. Skipping {task_label}.")
            continue
            
        if not fs_file.exists():
            logger.warning(f"Feature Store missing: {fs_file}. Skipping {task_label}.")
            continue
            
        fs_expr = f"read_parquet('{fs_file.as_posix()}')"
        out_table = f"out_metrics_{task_label.replace('-', '_')}"
        out_parquet = step5_run_dir / f"metrics_{task_label}_{toi_name}.parquet"
        matrix_expr = f"read_parquet('{matrix_file.as_posix()}')"
        
        args = (config, matrix_expr, fs_expr, out_table, out_parquet, target_res, task_label)
        tasks.append((_execute_and_export, args, task_label))
        
    if not tasks:
        logger.warning(f"No valid Matrix and Feature Store pairs matched in targeted directories. Exiting Step 5.")
        return
        
    try:
        max_workers = int(config["global.max_threads"])
    except KeyError:
        logger.error("[GLOBAL-ARC-25] Missing global.max_threads in config.")
        raise
        
    total_saved = execute_concurrent_batch(tasks, max_workers=min(len(tasks), max_workers))
    logger.info(f"Step 5 metrics processing successfully concluded. Total origins exported: \033[1;92m{total_saved}\033[0m.")

    # [TOOL-AUDIT-00] Continuous Audit generation for Step 5
    exported_files = list(step5_run_dir.glob("metrics_*.parquet"))
    if exported_files:
        conn_audit = get_duckdb_connection(config, context_id="audit_step_5")
        try:
            audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id="5")
            logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
        finally:
            conn_audit.close()
            
        yaml_path = export_step_audit_yaml(config, run_dir, "5", exported_files)
        logger.info(f"✅ Continuous YAML Audit successfully generated at: {yaml_path.as_posix()}")