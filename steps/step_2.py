# steps/step_2.py
import os
import logging
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_2 import Step2Processor
from core.engine import get_duckdb_connection
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: str, theme: str, feature_type: str, cat_filter: list, conf: float) -> int:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Instantiate an isolated In-Memory DuckDB connection for thread safety.
    2. Initialize the Step2Processor with the active connection.
    3. Execute the semantic and spatial feature processing logic.
    4. Count the number of successfully filtered rows surviving the process.
    5. Export the filtered DuckDB table to a target GeoParquet file.
    6. Close the connection and return the processed row count.
    """
    logger.info(f"Applying semantic and spatial filters for: {theme}_{feature_type}...")
    
    # 1. Instantiate an isolated In-Memory DuckDB connection for thread safety.
    context_id = f"step2_{theme}_{feature_type}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    # 2. Initialize the Step2Processor with the active connection.
    processor = Step2Processor(conn)
    
    # 3. Execute the semantic and spatial feature processing logic.
    processor.process_feature(source_expression=source_expr, output_table_name=table_name, theme=theme, feature_type=feature_type, categories_filter=cat_filter, confidence_threshold=conf)
    
    # 4. Count the number of successfully filtered rows surviving the process.
    count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    
    # 5. Export the filtered DuckDB table to a target GeoParquet file.
    logger.info(f"Exporting filtered {theme}_{feature_type} Master Table to Parquet...")
    conn.execute(f"COPY {table_name} TO '{out_parquet}' (FORMAT PARQUET)")
    logger.info(f"Successfully filtered {theme}_{feature_type} -> \033[1;92m{count}\033[0m valid entries kept.")
    
    # 6. Close the connection and return the processed row count.
    conn.close()
    return count

def run_step_2(config: Dict[str, Any], run_dir: str) -> None:
    """
    [GLOBAL-DOC-1] Executes the Spatial & Semantic Filtering logic.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Abort execution if Step 2 is explicitly disabled in the configuration.
    2. Extract Area of Interest name and resolve the input directory configuration.
    3. Filter the active Overture Maps schemas intended for processing.
    4. Set up the output directory structure for Step 2 execution.
    5. Launch concurrent threads using ThreadPoolExecutor for schema processing.
    6. Aggregate total saved entries and conclude the step execution.
    """
    # 1. Abort execution if Step 2 is explicitly disabled in the configuration.
    if not config.get("step_2.enabled", False):
        logger.info("Step 2 (Semantic Filtering) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 2: Spatial & Semantic Processing.")

    # 2. Extract Area of Interest name and resolve the input directory configuration.
    toi_name = config.get("global.toi_name", "unknown")
    input_dir = config.get("step_2.input_dir")
    if not input_dir:
        raise ValueError("Missing mandatory config key: 'step_2.input_dir'")

    # 3. Filter the active Overture Maps schemas intended for processing.
    schemas_to_run = [s for s in OVERTURE_SCHEMAS if config.get(f"step_2.{s}", False)]
    if not schemas_to_run:
        logger.warning("Step 2 is enabled but no schemas are activated.")
        return

    # 4. Set up the output directory structure for Step 2 execution.
    step2_run_dir = os.path.join(run_dir, "step_2")
    os.makedirs(step2_run_dir, exist_ok=True)

    total_saved = 0

    # 5. Launch concurrent threads using ThreadPoolExecutor for schema processing.
    with ThreadPoolExecutor(max_workers=min(len(schemas_to_run), 12)) as executor:
        futures_map = {}
        
        for schema in schemas_to_run:
            theme, feature_type = schema.split('_', 1)
            local_input_path = os.path.join(input_dir, f"{schema}_{toi_name}.parquet")
            
            if not os.path.exists(local_input_path):
                logger.warning(f"Source file not found: {local_input_path}. Skipping.")
                continue
                
            cat_filter = config.get(f"step_2.{schema}_categories", ["*"])
            confidence = config.get("step_2.confidence", 0.70)
            
            source_expr = f"read_parquet('{local_input_path}')"
            output_table_name = f"out_filtered_{schema}"
            output_parquet_path = os.path.join(step2_run_dir, f"{schema}_{toi_name}.parquet")
            
            future = executor.submit(_execute_and_export, config, source_expr, output_table_name, output_parquet_path, theme, feature_type, cat_filter, confidence)
            futures_map[future] = schema
            
        # 6. Aggregate total saved entries and conclude the step execution.
        for future in as_completed(futures_map):
            schema = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing schema {schema}: {str(e)}")
                raise e
                
    logger.info(f"Step 2 processing successfully concluded. Grand total saved: \033[1;92m{total_saved}\033[0m entries.")