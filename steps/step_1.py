# steps/step_1.py
import os
import logging
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_1 import Step1Processor
from core.engine import get_duckdb_connection
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: str, theme: str, feature_type: str, toi_bbox: list, h3_resolutions: list, segmentize_step_m: float) -> int:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Instantiate an isolated In-Memory DuckDB connection for thread safety.
    2. Initialize the Step1Processor with the connection and spatial parameters.
    3. Execute the core feature processing logic to filter, reproject, and compute H3 indices.
    4. Count the number of successful rows generated in the master table.
    5. Export the resulting DuckDB table to a physical GeoParquet file.
    6. Close the connection and return the processed row count.
    """
    logger.info(f"Executing H3 Indexing & Geometry processing for: {theme}_{feature_type}...")
    
    # 1. Instantiate an isolated In-Memory DuckDB connection for thread safety.
    context_id = f"step1_{theme}_{feature_type}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    # 2. Initialize the Step1Processor with the connection and spatial parameters.
    processor = Step1Processor(conn, toi_bbox, h3_resolutions, segmentize_step_m)
    
    # 3. Execute the core feature processing logic to filter, reproject, and compute H3 indices.
    processor.process_feature(source_expression=source_expr, output_table_name=table_name, theme=theme, feature_type=feature_type)
    
    # 4. Count the number of successful rows generated in the master table.
    count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    
    # 5. Export the resulting DuckDB table to a physical GeoParquet file.
    logger.info(f"Exporting {theme}_{feature_type} Master Table to Parquet...")
    conn.execute(f"COPY {table_name} TO '{out_parquet}' (FORMAT PARQUET)")
    logger.info(f"Successfully processed {theme}_{feature_type} -> \033[1;92m{count}\033[0m entries saved.")
    
    # 6. Close the connection and return the processed row count.
    conn.close()
    return count

def run_step_1(config: Dict[str, Any], run_dir: str) -> None:
    """
    [GLOBAL-DOC-1] Executes the H3 Indexing and Master Table generation logic.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Abort execution if Step 1 is disabled in the configuration.
    2. Extract Area of Interest (TOI) and spatial parameters (H3 resolutions, step).
    3. Validate and resolve the input directory based on the routing strategy.
    4. Filter the list of schemas to process based on configuration flags.
    5. Create the output directory structure for Step 1.
    6. Launch concurrent threads using ThreadPoolExecutor to process schemas in parallel.
    7. Aggregate the total number of saved geometries and finalize the step.
    """
    # 1. Abort execution if Step 1 is disabled in the configuration.
    if not config.get("step_1.enabled", False):
        logger.info("Step 1 (H3 Indexation) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 1: Spatial Anchoring, H3 Polyfill & Master Table Generation.")

    # 2. Extract Area of Interest (TOI) and spatial parameters (H3 resolutions, step).
    toi_name = config.get("global.toi_name", "unknown")
    toi_bbox = config.get("global.toi", [])
    h3_resolutions = config.get("step_1.h3_resolutions", [8, 9, 10, 11])
    segmentize_step_m = config.get("step_1.segmentize_step_m", 5.0)
    
    # 3. Validate and resolve the input directory based on the routing strategy.
    input_dir = config.get("step_1.input_dir")
    if not input_dir:
        raise ValueError("Missing mandatory config key: 'step_1.input_dir'")

    # 4. Filter the list of schemas to process based on configuration flags.
    schemas_to_run = [s for s in OVERTURE_SCHEMAS if config.get(f"step_1.{s}", False)]
    if not schemas_to_run:
        logger.warning("Step 1 is enabled but no schemas are activated in settings.ini.")
        return

    # 5. Create the output directory structure for Step 1.
    step1_run_dir = os.path.join(run_dir, "step_1")
    os.makedirs(step1_run_dir, exist_ok=True)

    total_saved = 0

    # 6. Launch concurrent threads using ThreadPoolExecutor to process schemas in parallel.
    with ThreadPoolExecutor(max_workers=min(len(schemas_to_run), 12)) as executor:
        futures_map = {}
        
        for schema in schemas_to_run:
            theme, feature_type = schema.split('_', 1)
            local_input_path = os.path.join(input_dir, f"{schema}_{toi_name}.parquet")
            
            if not os.path.exists(local_input_path):
                logger.warning(f"Source file not found: {local_input_path}. Skipping.")
                continue
            
            source_expr = f"read_parquet('{local_input_path}')"
            output_table_name = f"out_master_{schema}"
            output_parquet_path = os.path.join(step1_run_dir, f"{schema}_{toi_name}.parquet")
            
            future = executor.submit(_execute_and_export, config, source_expr, output_table_name, output_parquet_path, theme, feature_type, toi_bbox, h3_resolutions, segmentize_step_m)
            futures_map[future] = schema
            
        # 7. Aggregate the total number of saved geometries and finalize the step.
        for future in as_completed(futures_map):
            schema = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing schema {schema}: {str(e)}")
                raise e
                
    logger.info(f"Step 1 processing successfully concluded. Total geometries processed: \033[1;92m{total_saved}\033[0m.")