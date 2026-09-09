# steps/step_1.py
import os
import logging
import duckdb
from typing import Dict, Any, Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_1 import Step1Processor

logger = logging.getLogger(__name__)

def _execute_and_export(conn: duckdb.DuckDBPyConnection, func: Callable, source_expr: str, table_name: str, out_parquet: str, theme: str) -> int:
    logger.info(f"Executing H3 Indexing & Geometry processing for theme: {theme}...")
    
    # Execute the core logic (Spatial filtering, Reprojection, H3 Polyfill)
    func(source_expr, table_name)
    
    # Extract the row count
    count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    
    logger.info(f"Exporting {theme} Master Table to Parquet...")
    conn.execute(f"COPY {table_name} TO '{out_parquet}' (FORMAT PARQUET)")
    logger.info(f"Successfully processed {theme} -> \033[1;92m{count}\033[0m entries saved with H3 indexes.")
    return count

def run_step_1(config: Dict[str, Any], run_dir: str) -> None:
    """
    [GLOBAL-DOC-1] Orchestrates Step 1: H3 Indexation & Lambert 2008 Reprojection.
    Generates the Master Tables (1-1 cardinality).
    """
    if not config.get("step_1.enabled", False):
        logger.info("Step 1 (H3 Indexation) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 1: Spatial Anchoring, H3 Polyfill & Master Table Generation.")

    toi_name = config.get("global.toi_name", "unknown")
    toi_bbox = config.get("global.toi", [])
    
    # [REG-H3-RES-01] & [REG-H3-POLY-02] Extract H3 config
    h3_resolutions = config.get("step_1.h3_resolutions", [8, 9, 10, 11])
    segmentize_step_m = config.get("step_1.segmentize_step_m", 5.0)
    
    conn = duckdb.connect(':memory:')
    processor = Step1Processor(conn, toi_bbox, h3_resolutions, segmentize_step_m)
    themes_to_run = []
    
    for theme in ["buildings", "transportation", "places"]:
        if config.get(f"step_1.{theme}", False):
            # Map dynamic wrapper to corresponding core method
            method = getattr(processor, f'process_{theme}')
            def wrapper(src, out_name, f_method=method):
                return f_method(src, out_name)
                
            themes_to_run.append((theme, wrapper))
        
    if not themes_to_run:
        logger.warning("Step 1 is enabled but no themes are activated.")
        return

    # [REG-GEN-SRC-01] Data routing
    input_dir = config.get("step_1.input_dir")
    if not input_dir:
        logger.error("Missing mandatory config key: 'step_1.input_dir'")
        raise ValueError("step_1.input_dir must be configured.")

    total_saved = 0
    with ThreadPoolExecutor(max_workers=len(themes_to_run)) as executor:
        futures_map = {}
        
        for theme, func in themes_to_run:
            local_input_path = os.path.join(input_dir, f"{theme}_{toi_name}.parquet")
            
            if not os.path.exists(local_input_path):
                logger.error(f"Missing local source file: {local_input_path}. Check 'step_1.input_dir' or enable Step 0.")
                raise FileNotFoundError(local_input_path)
            
            source_expr = f"read_parquet('{local_input_path}')"
            step1_run_dir = os.path.join(run_dir, "step_1")
            os.makedirs(step1_run_dir, exist_ok=True)
            
            output_table_name = f"out_master_{theme}"
            output_parquet_path = os.path.join(step1_run_dir, f"{theme}_{toi_name}.parquet")
            
            future = executor.submit(_execute_and_export, conn, func, source_expr, output_table_name, output_parquet_path, theme)
            futures_map[future] = theme
            
        for future in as_completed(futures_map):
            theme = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing theme {theme}: {str(e)}")
                raise e
                
    conn.close()
    logger.info(f"Step 1 Master Table processing successfully concluded. Total base geometries processed: \033[1;92m{total_saved}\033[0m.")