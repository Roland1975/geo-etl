# steps/step_4.py
# VERSION ID: X8V2C
import os
import logging
from typing import Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_4 import Step4ValhallaProcessor
from core.engine import get_duckdb_connection
from core.qgis_generator import QGISWorkspaceGenerator

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: str, costing: str, contours: list, api_url: str, smoothing_profiles: dict) -> int:
    logger.info(f"Generating '{costing}' Isochrones via Valhalla...")
    
    context_id = f"step4_{costing}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step4ValhallaProcessor(conn, api_url=api_url, smoothing_profiles=smoothing_profiles)
    processor.process_isochrones(source_expression=source_expr, output_table_name=table_name, costing=costing, contours=contours)
    
    count = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    
    logger.info(f"Exporting Isochrones ({costing}) Master Table to Parquet...")
    conn.execute(f"COPY {table_name} TO '{out_parquet}' (FORMAT PARQUET)")
    
    logger.info(f"Successfully processed {costing} isochrones -> \033[1;92m{count}\033[0m features saved. (Peak RAM: {processor.peak_memory_mb:.1f} MB)")
    
    conn.close()
    return count

def run_step_4(config: Dict[str, Any], run_dir: str) -> None:
    if not config.get("step_4.enabled", False):
        logger.info("Step 4 (Valhalla) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 4: Valhalla Routing & Isochrones Analytics.")
    
    api_url = config.get("step_4.valhalla_api_url", "http://localhost:8002")
    costing_models = config.get("step_4.isochrone_costing_models", ["auto", "bicycle", "pedestrian"])
    contours = config.get("step_4.isochrone_contours_minutes", [5, 10, 15])
    smoothing_profiles = config.get("step_4.isochrone_smoothing_profiles", {})
    toi_name = config.get("global.toi_name", "unknown")
    
    # Retrieve dynamic H3 resolution for QGIS clustering (uses the coarsest available)
    h3_resolutions = config.get("step_1.h3_resolutions", [8, 9, 10])
    macro_h3_res = min(h3_resolutions) if h3_resolutions else 8
    
    step4_run_dir = os.path.join(run_dir, "step_4")
    os.makedirs(step4_run_dir, exist_ok=True)
    
    input_dir = config.get("step_4.input_dir")
    if not input_dir:
        raise ValueError("Missing mandatory config key: 'step_4.input_dir'")

    input_file = os.path.join(input_dir, f"places_place_{toi_name}.parquet")
    
    if not os.path.exists(input_file):
        logger.warning(f"Source file not found for Step 4: {input_file}. Skipping Valhalla Routing.")
        return

    total_saved = 0
    
    with ThreadPoolExecutor(max_workers=min(len(costing_models), 4)) as executor:
        futures_map = {}
        
        for costing in costing_models:
            out_table = f"out_iso_{costing}"
            out_parquet = os.path.join(step4_run_dir, f"isochrones_{costing}_{toi_name}.parquet")
            source_expr = f"read_parquet('{input_file}')"
            
            future = executor.submit(_execute_and_export, config, source_expr, out_table, out_parquet, costing, contours, api_url, smoothing_profiles)
            futures_map[future] = costing
            
        for future in as_completed(futures_map):
            costing = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing Valhalla routing for {costing}: {str(e)}")
                raise e
                
    logger.info(f"Step 4 routing processing successfully concluded. Total isochrones saved: \033[1;92m{total_saved}\033[0m.")

    # Generate QGIS Workspaces using the dynamic macro resolution
    logger.info(f"Starting automated QGIS Workspace generation for Step 4 (Clustered by Res {macro_h3_res})...")
    qgis_out_dir = os.path.join(step4_run_dir, "workspaces")
    
    conn_qgis = get_duckdb_connection(config, context_id="step4_qgis")
    try:
        generator = QGISWorkspaceGenerator(
            conn=conn_qgis,
            step4_dir=step4_run_dir,
            toi_name=toi_name,
            costing_models=costing_models,
            contours=contours,
            h3_resolution=macro_h3_res
        )
        source_expr = f"read_parquet('{input_file}')"
        files_generated = generator.generate_workspaces(source_expression=source_expr, output_dir=qgis_out_dir)
        logger.info(f"Successfully generated \033[1;92m{files_generated}\033[0m QGIS workspace(s) in {qgis_out_dir}.")
    except Exception as e:
        logger.error(f"Failed to generate QGIS workspaces: {str(e)}")
        raise e
    finally:
        conn_qgis.close()