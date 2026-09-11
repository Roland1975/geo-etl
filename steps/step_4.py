# steps/step_4.py
import os
import logging
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_4 import Step4ValhallaProcessor
from core.engine import get_duckdb_connection
from core.qgis_generator import QGISWorkspaceGenerator

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: str, costing: str, contours: list, api_url: str, smoothing_profiles: dict) -> int:
    """
    [GLOBAL-ARC-11] Worker function to process routing models concurrently in isolated DuckDB memory contexts.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Establish an isolated In-Memory DuckDB connection mapped to the specific routing profile.
    2. Initialize the Step4ValhallaProcessor using the isolated connection and dynamic smoothing profiles ([REG-VAL-03]).
    3. Trigger the generation of isochrones via SQL/UDF execution.
    4. Calculate the number of successfully returned features.
    5. Export the generated isochrones to a target GeoParquet file.
    6. Close the connection and log the peak memory footprint registered during execution.
    """
    logger.info(f"Generating '{costing}' Isochrones via Valhalla...")
    
    # 1. Establish an isolated In-Memory DuckDB connection mapped to the specific routing profile.
    context_id = f"step4_{costing}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    # 2. Initialize the Step4ValhallaProcessor using the isolated connection and dynamic smoothing profiles.
    processor = Step4ValhallaProcessor(conn, api_url=api_url, smoothing_profiles=smoothing_profiles)
    
    # 3. Trigger the generation of isochrones via SQL/UDF execution.
    processor.process_isochrones(source_expression=source_expr, output_table_name=table_name, costing=costing, contours=contours)
    
    # 4. Calculate the number of successfully returned features.
    count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    
    # 5. Export the generated isochrones to a target GeoParquet file.
    logger.info(f"Exporting Isochrones ({costing}) Master Table to Parquet...")
    conn.execute(f"COPY {table_name} TO '{out_parquet}' (FORMAT PARQUET)")
    
    # 6. Close the connection and log the peak memory footprint registered during execution.
    logger.info(f"Successfully processed {costing} isochrones -> \033[1;92m{count}\033[0m features saved. (Peak RAM: {processor.peak_memory_mb:.1f} MB)")
    
    conn.close()
    return count

def run_step_4(config: Dict[str, Any], run_dir: str) -> None:
    """
    [REG-VAL-02] Orchestrates Valhalla Isochrone Generation based on Step 2 semantic outputs.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Exit process if Step 4 is explicitly disabled in configuration.
    2. Extract API parameters, routing models, contours, TOI name, and smoothing profiles.
    3. Create physical output directories for the routing files.
    4. Resolve input directory dynamically based on data routing strategy.
    5. Construct expected input file path and skip if missing.
    6. Launch concurrent multithreaded workers to query the local Valhalla engine per transport mode.
    7. Aggregate total generated contours.
    8. Generate distributed QGIS workspaces bound to the current run's outputs.
    """
    # 1. Exit process if Step 4 is explicitly disabled in configuration.
    if not config.get("step_4.enabled", False):
        logger.info("Step 4 (Valhalla) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 4: Valhalla Routing & Isochrones Analytics.")
    
    # 2. Extract API parameters, routing models, contours, TOI name, and smoothing profiles.
    api_url = config.get("step_4.valhalla_api_url", "http://localhost:8002")
    costing_models = config.get("step_4.isochrone_costing_models", ["auto", "bicycle", "pedestrian"])
    contours = config.get("step_4.isochrone_contours_minutes", [5, 10, 15])
    smoothing_profiles = config.get("step_4.isochrone_smoothing_profiles", {})
    toi_name = config.get("global.toi_name", "unknown")
    
    # 3. Create physical output directories for the routing files.
    step4_run_dir = os.path.join(run_dir, "step_4")
    os.makedirs(step4_run_dir, exist_ok=True)
    
    # 4. Resolve input directory dynamically based on data routing strategy.
    input_dir = config.get("step_4.input_dir")
    if not input_dir:
        raise ValueError("Missing mandatory config key: 'step_4.input_dir'")

    # 5. Construct expected input file path and skip if missing.
    input_file = os.path.join(input_dir, f"places_place_{toi_name}.parquet")
    
    if not os.path.exists(input_file):
        logger.warning(f"Source file not found for Step 4: {input_file}. Skipping Valhalla Routing.")
        return

    total_saved = 0
    
    # 6. Launch concurrent multithreaded workers to query the local Valhalla engine per transport mode.
    with ThreadPoolExecutor(max_workers=min(len(costing_models), 4)) as executor:
        futures_map = {}
        
        for costing in costing_models:
            out_table = f"out_iso_{costing}"
            out_parquet = os.path.join(step4_run_dir, f"isochrones_{costing}_{toi_name}.parquet")
            source_expr = f"read_parquet('{input_file}')"
            
            future = executor.submit(_execute_and_export, config, source_expr, out_table, out_parquet, costing, contours, api_url, smoothing_profiles)
            futures_map[future] = costing
            
        # 7. Aggregate total generated contours.
        for future in as_completed(futures_map):
            costing = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing Valhalla routing for {costing}: {str(e)}")
                raise e
                
    logger.info(f"Step 4 routing processing successfully concluded. Total isochrones saved: \033[1;92m{total_saved}\033[0m.")

    # 8. Generate distributed QGIS workspaces bound to the current run's outputs.
    # [UI-QGIS-01] Automatically generate the presentation layer after data generation.
    logger.info("Starting automated QGIS Workspace generation for Step 4...")
    qgis_out_dir = os.path.join(step4_run_dir, "workspaces")
    
    conn_qgis = get_duckdb_connection(config, context_id="step4_qgis")
    try:
        generator = QGISWorkspaceGenerator(
            conn=conn_qgis,
            step4_dir=step4_run_dir,
            toi_name=toi_name,
            costing_models=costing_models,
            contours=contours
        )
        source_expr = f"read_parquet('{input_file}')"
        files_generated = generator.generate_workspaces(source_expression=source_expr, output_dir=qgis_out_dir)
        logger.info(f"Successfully generated \033[1;92m{files_generated}\033[0m QGIS workspace(s) in {qgis_out_dir}.")
    except Exception as e:
        logger.error(f"Failed to generate QGIS workspaces: {str(e)}")
        raise e
    finally:
        conn_qgis.close()