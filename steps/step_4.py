# steps/step_4.py
# VERSION ID: ST431
import logging
from pathlib import Path
from typing import Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_4 import Step4ValhallaProcessor
from core.engine import get_duckdb_connection
from core.qgis_generator import QGISWorkspaceGenerator

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, costing: str, contours: List[int], api_url: str, smoothing_profiles: Dict[str, Any]) -> int:
    logger.info(f"Generating '{costing}' Isochrones via Valhalla...")
    
    context_id = f"step4_{costing}"
    # [GLOBAL-ARC-11] Isolation Multithread
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step4ValhallaProcessor(conn, api_url=api_url, smoothing_profiles=smoothing_profiles)
    
    try:
        processor.process_isochrones(source_expression=source_expr, output_table_name=table_name, costing=costing, contours=contours)
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        if bool(config["global.export_parquet"]):
            logger.info(f"Exporting Isochrones ({costing}) Master Table to Parquet...")
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
            
        logger.info(f"Successfully processed {costing} isochrones -> \033[1;92m{count}\033[0m features saved. (Peak RAM: {processor.peak_memory_mb:.1f} MB)")
        
    except Exception as e:
        # [GLOBAL-ARC-27] Catch and Raise (Fail Fast)
        logger.error(f"Critical execution error in Valhalla Thread '{costing}': {e}")
        raise e
    finally:
        conn.close()
        
    return int(count)

def run_step_4(config: Dict[str, Any], run_dir: Path) -> None:
    if not bool(config["step_4.enabled"]):
        logger.info("Step 4 (Valhalla) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 4: Valhalla Routing & Isochrones Analytics.")
    
    api_url = str(config["step_4.valhalla_api_url"])
    costing_models = config["step_4.isochrone_costing_models"]
    contours = config["step_4.isochrone_contours_minutes"]
    
    if not isinstance(costing_models, list): costing_models = ["auto"]
    if not isinstance(contours, list): contours = [5]
    
    smoothing_profiles = config["step_4.isochrone_smoothing_profiles"]
    if not isinstance(smoothing_profiles, dict): smoothing_profiles = {}
        
    toi_name = str(config["global.toi_name"])
    
    h3_resolutions = config["step_1.h3_resolutions"]
    if not isinstance(h3_resolutions, list): h3_resolutions = [8]
    macro_h3_res = min(h3_resolutions) if h3_resolutions else 8
    
    step4_run_dir = run_dir / "step_4"
    step4_run_dir.mkdir(parents=True, exist_ok=True)
    
    input_dir_str = config["step_4.input_dir"]
    if not input_dir_str:
        raise ValueError("[GLOBAL-ARC-25] step_4.input_dir cannot be strictly empty.")
    input_dir = Path(str(input_dir_str))

    input_file = input_dir / f"places_place_{toi_name}.parquet"
    
    if not input_file.exists():
        logger.warning(f"Source file not found for Step 4: {input_file}. Skipping Valhalla Routing.")
        return

    total_saved = 0
    
    with ThreadPoolExecutor(max_workers=min(len(costing_models), 4)) as executor:
        futures_map = {}
        
        for costing in costing_models:
            out_table = f"out_iso_{costing}"
            out_parquet = step4_run_dir / f"isochrones_{costing}_{toi_name}.parquet"
            source_expr = f"read_parquet('{input_file.as_posix()}')"
            
            future = executor.submit(_execute_and_export, config, source_expr, out_table, out_parquet, str(costing), contours, api_url, smoothing_profiles)
            futures_map[future] = costing
            
        for future in as_completed(futures_map):
            costing = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                # [GLOBAL-ARC-27] Orchestrator Fail Fast
                logger.error(f"Critical failure while processing Valhalla routing for {costing}: {str(e)}")
                raise e
                
    logger.info(f"Step 4 routing processing successfully concluded. Total isochrones saved: \033[1;92m{total_saved}\033[0m.")

    logger.info(f"Starting automated QGIS Workspace generation for Step 4 (Clustered by Res {macro_h3_res})...")
    qgis_out_dir = step4_run_dir / "workspaces"
    
    conn_qgis = get_duckdb_connection(config, context_id="step4_qgis")
    try:
        generator = QGISWorkspaceGenerator(
            conn=conn_qgis,
            step4_dir=step4_run_dir,
            toi_name=toi_name,
            costing_models=[str(c) for c in costing_models],
            contours=contours,
            h3_resolution=macro_h3_res
        )
        source_expr = f"read_parquet('{input_file.as_posix()}')"
        files_generated = generator.generate_workspaces(source_expression=source_expr, output_dir=qgis_out_dir)
        logger.info(f"Successfully generated \033[1;92m{files_generated}\033[0m QGIS workspace(s) in {qgis_out_dir}.")
    except Exception as e:
        logger.error(f"Failed to generate QGIS workspaces: {str(e)}")
        raise e
    finally:
        conn_qgis.close()