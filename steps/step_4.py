# steps/step_4.py
# VERSION ID: ST439
import logging
from pathlib import Path
from typing import Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.logic_step_4 import Step4ValhallaProcessor
from core.engine import get_duckdb_connection
from core.qgis_workspaces import QGISWorkspaceGenerator
from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, costing: str, contour: int, api_url: str, smoothing_profiles: Dict[str, Any], target_res: int, h3_resolutions: List[int]) -> int:
    logger.info(f"Generating '{costing}' ({contour}m) Isochrones via Network-Centric Seed (Res {target_res})...")
    
    context_id = f"step4_{costing}_{contour}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step4ValhallaProcessor(conn, api_url=api_url, smoothing_profiles=smoothing_profiles)
    
    try:
        processor.process_isochrones(source_expression=source_expr, output_table_name=table_name, costing=costing, contour=contour, target_res=target_res, h3_resolutions=h3_resolutions)
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        if bool(config["global.export_parquet"]):
            logger.info(f"Exporting Base Coverage Matrix ({costing}-{contour}m) to Parquet...")
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
            
            # [GLOBAL-ARC-27] Enforce Data Contract via Fail-Fast natively linked to dynamic resolutions
            contract = ParquetContractValidator.get_coverage_schema_contract(h3_resolutions)
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=False)
            
        logger.info(f"Successfully processed {costing}-{contour}m isochrones -> \033[1;92m{count}\033[0m features saved. (Peak RAM: {processor.peak_memory_mb:.1f} MB)")
        
    except Exception as e:
        logger.error(f"Critical execution error in Valhalla Thread '{costing}-{contour}m': {e}")
        raise e
    finally:
        conn.close()
        
    return int(count)

def run_step_4(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-H3-SCH-03] Network-Centric Routing & Adaptative Coverage.
    Iterates strictly on (costing, contour) tuples.
    """
    if not bool(config["step_4.enabled"]):
        logger.info("Step 4 (Valhalla) is explicitly disabled. Skipping.")
        return

    logger.info("🗺️  Starting Step 4: Network-Centric Valhalla Routing & Adaptative Origins.")
    
    # [GLOBAL-ARC-25] Strictly extracting configurations from settings.ini
    h3_resolutions = config["step_1.h3_resolutions"]
    if not isinstance(h3_resolutions, list) or not h3_resolutions:
        raise ValueError("[GLOBAL-ARC-25] step_1.h3_resolutions must be a non-empty list.")
    
    api_url = str(config["step_4.valhalla_api_url"])
    costing_models = config["step_4.isochrone_costing_models"]
    contours = config["step_4.isochrone_contours_minutes"]
    
    if not isinstance(costing_models, list): costing_models = ["auto"]
    if not isinstance(contours, list): contours = [5]
    
    smoothing_profiles = config["step_4.isochrone_smoothing_profiles"]
    if not isinstance(smoothing_profiles, dict): smoothing_profiles = {}
        
    toi_name = str(config["global.toi_name"])
    
    step4_run_dir = run_dir / "step_4"
    step4_run_dir.mkdir(parents=True, exist_ok=True)
    
    input_dir_str = config["step_4.input_dir"]
    if not input_dir_str:
        raise ValueError("[GLOBAL-ARC-25] step_4.input_dir cannot be strictly empty.")
    input_dir = Path(str(input_dir_str))

    # [REG-H3-SCH-03] Using Road Networks for accurate origins instead of isolated POIs
    input_file = input_dir / f"transportation_segment_{toi_name}.parquet"
    
    if not input_file.exists():
        logger.warning(f"Source Network file not found: {input_file}. Skipping Valhalla Routing.")
        return

    total_saved = 0
    
    with ThreadPoolExecutor(max_workers=min(len(costing_models) * len(contours), 6)) as executor:
        futures_map = {}
        
        for costing in costing_models:
            for contour in contours:
                # [REG-VAL-04] Dynamic Origin Resolution based on effort profile
                target_res = 11 if costing == 'pedestrian' else 9 if costing == 'bicycle' else 8
                
                out_table = f"out_iso_{costing}_{contour}"
                out_parquet = step4_run_dir / f"isochrones_{costing}_{contour}m_{toi_name}.parquet"
                source_expr = f"read_parquet('{input_file.as_posix()}')"
                
                future = executor.submit(_execute_and_export, config, source_expr, out_table, out_parquet, str(costing), int(contour), api_url, smoothing_profiles, target_res, h3_resolutions)
                futures_map[future] = f"{costing}_{contour}m"
            
        for future in as_completed(futures_map):
            task_id = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                logger.error(f"Critical failure while processing Valhalla routing for {task_id}: {str(e)}")
                raise e
                
    logger.info(f"Step 4 routing processing successfully concluded. Total origins routed: \033[1;92m{total_saved}\033[0m.")

    logger.info("Starting automated QGIS Workspace generation for Step 4 (Coverage Matrix)...")
    conn_qgis = get_duckdb_connection(config, context_id="step4_qgis")
    try:
        # Utilizing the base (widest) resolution for QGIS representation of the coverage matrix
        base_res = h3_resolutions[0]
        generator = QGISWorkspaceGenerator(
            conn=conn_qgis,
            step4_dir=step4_run_dir,
            toi_name=toi_name,
            costing_models=[str(c) for c in costing_models],
            contours=contours,
            h3_resolution=int(base_res)
        )
        if hasattr(generator, "generate_matrix_workspaces"):
            files_generated = generator.generate_matrix_workspaces(step4_run_dir)
            logger.info(f"Successfully generated \033[1;92m{files_generated}\033[0m QGIS matrix workspace(s).")
        else:
            logger.warning("QGISWorkspaceGenerator.generate_matrix_workspaces method not yet implemented (Pending Iteration 5). Skipping UI generation.")
    except Exception as e:
        logger.error(f"Failed to generate QGIS workspaces: {str(e)}")
        raise e
    finally:
        conn_qgis.close()