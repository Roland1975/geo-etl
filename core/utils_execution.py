# core/utils_execution.py
# VERSION ID: 03
import logging
import time
import psutil
import duckdb
import pandas as pd
from typing import Dict, Any, Callable, List, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core.engine import get_duckdb_connection

logger = logging.getLogger(__name__)

def log_perf(stage: str, start_time: float, context_id: str) -> float:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralized performance tracking to prevent method duplication across StepXProcessors.
    """
    elapsed = time.time() - start_time
    mem_mb = psutil.Process().memory_info().rss / (1024 * 1024)
    logger.info(f"   📊 [{context_id}] {stage} completed in {elapsed:.2f}s | RAM: {mem_mb:.1f} MB")
    return time.time()

def execute_concurrent_batch(tasks: List[Tuple[Callable, Tuple, str]], max_workers: int = 12) -> int:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    Centralizes ThreadPoolExecutor loop logic across all pipeline steps.
    Enforces strict exception bubbling [GLOBAL-ARC-27].
    Returns the total count of successfully processed elements.
    """
    total_saved = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures_map = {}
        
        for func, args, task_name in tasks:
            future = executor.submit(func, *args)
            futures_map[future] = task_name
            
        for future in as_completed(futures_map):
            task_name = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing task '{task_name}': {str(e)}")
                # [GLOBAL-ARC-27] Strict Exception Bubbling
                raise e
                
    return total_saved

def generate_txt_audit_step(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, parquet_files: List[Path], step_id: str) -> Path:
    """
    [TOOL-AUDIT] Generates an ultra-light TXT representation of the Semantic Audit for a specific step.
    Extracted from Step 99 to allow Continuous Auditing right after Step 0 data ingestion.
    """
    run_dir = base_dir / "data" / "runs" / run_name
    output_file = run_dir / f"audit_step_{step_id}.txt"

    if not parquet_files:
        logger.warning(f"No .parquet files found for Step {step_id} TXT audit.")
        return output_file

    logger.info(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files) for Step {step_id}...")
    HEAVY_COLS_TO_DROP = ['geometry', 'orig_wgs84', 'geom_3812', 'clipped_geom', 'isochrone_geom', 'geom_valhalla', 'geom_h3_hull']
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT (STEP {step_id}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n")
        for filepath in parquet_files:
            try:
                relative_path_str = filepath.relative_to(base_dir).as_posix()
            except ValueError:
                relative_path_str = filepath.name
                
            f.write("=" * 100 + "\n" + f"📁 FILE: {relative_path_str}\n" + "=" * 100 + "\n\n")

            try:
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath.as_posix()}');").df()
                columns_to_keep = ['column_name', 'column_type', 'null_percentage']
                summary_df = summary_df[[c for c in columns_to_keep if c in summary_df.columns]]
                f.write(summary_df.to_string(index=False) + "\n\n")

                f.write("--- 🎲 DATA PREVIEW (2 Random Rows) ---\n")
                sample_df = conn.sql(f"SELECT * FROM read_parquet('{filepath.as_posix()}') USING SAMPLE 2 ROWS;").df()
                
                drop_targets = [c for c in HEAVY_COLS_TO_DROP if c in sample_df.columns]
                if drop_targets: 
                    sample_df = sample_df.drop(columns=drop_targets)
                    
                sample_df = sample_df.dropna(axis=1, how='all')
                for col in sample_df.columns: 
                    sample_df[col] = sample_df[col].astype(str).str.slice(0, 40)
                    
                f.write(sample_df.to_string(index=False) + "\n\n\n")
            except Exception as e:
                logger.error(f"Error reading file {filepath.name} for TXT Audit: {e}")
                raise e
                
    return output_file