# steps/step_3.py
# VERSION ID: Q8N1V
import os
import logging
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_3 import Step3Processor
from core.engine import get_duckdb_connection
from core.logic_step_1 import Step1Processor

logger = logging.getLogger(__name__)

from config.settings import OVERTURE_SCHEMAS

def _execute_clipping_and_export(config: Dict[str, Any], source_expr: str, schema: str, res: int, step3_run_dir: str, toi_name: str, prune_area: float, prune_length: float) -> int:
    """
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Establish an isolated In-Memory DuckDB connection tailored for this schema and resolution.
    2. Initialize the Step3Processor using the thread-safe connection.
    3. Dynamically retrieve the expected geometry contract from Step 1's mapping.
    4. Execute the spatial clipping (1-N) logic enforcing micro-debris pruning.
    5. Count and export the resulting lightweight fragments to a GeoParquet file.
    6. Close the connection and return the generated fragment count.
    """
    # 1. Establish an isolated In-Memory DuckDB connection tailored for this schema and resolution.
    context_id = f"{schema}_res{res}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    # 2. Initialize the Step3Processor using the thread-safe connection.
    processor = Step3Processor(conn)
    
    table_name = f"tmp_clipped_{schema}_res{res}"
    out_parquet = os.path.join(step3_run_dir, f"{schema}_clipped_res{res}_{toi_name}.parquet")
    
    # 3. Dynamically retrieve the expected geometry contract from Step 1's mapping.
    expected_geom = Step1Processor.SCHEMA_MAPPING.get(schema, {}).get("geom", "GEOMETRY")
    
    logger.info(f"Executing Spatial Clipping for {schema} at H3 Resolution {res}...")
    
    # 4. Execute the spatial clipping (1-N) logic enforcing micro-debris pruning.
    processor.process_clipping(
        source_expression=source_expr, 
        output_table_name=table_name, 
        resolution=res, 
        expected_geom_type=expected_geom,
        prune_area=prune_area,
        prune_length=prune_length
    )
    
    # 5. Count and export the resulting lightweight fragments to a GeoParquet file.
    count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    logger.info(f"Exporting 1-N clipped table for {schema} (Res {res})...")
    conn.execute(f"COPY {table_name} TO '{out_parquet}' (FORMAT PARQUET)")
    logger.info(f"Successfully clipped {schema} at Res {res} -> \033[1;92m{count}\033[0m row fragments saved.")
    
    # 6. Close the connection and return the generated fragment count.
    conn.close()
    return count

def run_step_3(config: Dict[str, Any], run_dir: str) -> None:
    """
    [GLOBAL-DOC-1] Executes the Spatial Clipping (1-N Cardinality Generation).
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Exit if Step 3 is explicitly disabled in the configuration.
    2. Extract TOI configuration, spatial parameters, and micro-debris thresholds.
    3. Validate and map the dynamic input routing directory.
    4. Filter target schemas configured for this pipeline run.
    5. Construct the output directory layout for Step 3.
    6. Launch concurrent multithreaded workers calculating the cross-product of schemas * resolutions.
    7. Aggregate fragments generated and cleanly exit.
    """
    # 1. Exit if Step 3 is explicitly disabled in the configuration.
    if not config.get("step_3.enabled", False):
        logger.info("Step 3 (Spatial Clipping) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 3: Spatial Clipping (1-N Cardinality Generation).")
    
    # 2. Extract TOI configuration, spatial parameters, and micro-debris thresholds.
    toi_name = config.get("global.toi_name", "unknown")
    h3_resolutions = config.get("step_1.h3_resolutions", [8, 9, 10])
    
    prune_area = config.get("step_3.prune_debris_area_m2", 1.0)
    prune_length = config.get("step_3.prune_debris_length_m", 0.1)
    
    # 3. Validate and map the dynamic input routing directory.
    input_dir = config.get("step_3.input_dir")
    if not input_dir: raise ValueError("step_3.input_dir must be configured.")

    # 4. Filter target schemas configured for this pipeline run.
    schemas_to_run = [s for s in OVERTURE_SCHEMAS if config.get(f"step_2.{s}", False)]
    if not schemas_to_run: return

    # 5. Construct the output directory layout for Step 3.
    step3_run_dir = os.path.join(run_dir, "step_3")
    os.makedirs(step3_run_dir, exist_ok=True)
    
    total_fragments = 0
    # 6. Launch concurrent multithreaded workers calculating the cross-product of schemas * resolutions.
    with ThreadPoolExecutor(max_workers=min(len(schemas_to_run) * len(h3_resolutions), 12)) as executor:
        futures_map = {}
        for schema in schemas_to_run:
            local_input_path = os.path.join(input_dir, f"{schema}_{toi_name}.parquet")
            
            if not os.path.exists(local_input_path):
                logger.warning(f"Source file not found: {local_input_path}. Skipping.")
                continue
            
            for res in h3_resolutions:
                future = executor.submit(
                    _execute_clipping_and_export, 
                    config, 
                    f"read_parquet('{local_input_path}')", 
                    schema, 
                    res, 
                    step3_run_dir, 
                    toi_name,
                    prune_area,
                    prune_length
                )
                futures_map[future] = f"{schema}_res{res}"
                
        # 7. Aggregate fragments generated and cleanly exit.
        for future in as_completed(futures_map):
            try: 
                total_fragments += future.result()
            except Exception as e: 
                raise e
                
    logger.info(f"Step 3 processing successfully concluded. Grand total fragments generated: \033[1;92m{total_fragments}\033[0m.")