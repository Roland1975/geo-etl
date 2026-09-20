# steps/step_2.py
# VERSION ID: ST233
import logging
from pathlib import Path
from typing import Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed
from core.logic_step_2 import Step2Processor
from core.engine import get_duckdb_connection
from core.qgis_generator import QGISWorkspaceGenerator
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, theme: str, feature_type: str, cat_filter: List[str], conf: float) -> int:
    logger.info(f"Applying semantic and spatial filters for: {theme}_{feature_type}...")
    
    context_id = f"step2_{theme}_{feature_type}"
    # [GLOBAL-ARC-11] Isolation Multithread
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step2Processor(conn)
    
    try:
        processor.process_feature(source_expression=source_expr, output_table_name=table_name, theme=theme, feature_type=feature_type, categories_filter=cat_filter, confidence_threshold=conf)
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        logger.info(f"Exporting filtered {theme}_{feature_type} Master Table to Parquet...")
        conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
        logger.info(f"Successfully filtered {theme}_{feature_type} -> \033[1;92m{count}\033[0m valid entries kept.")
    except Exception as e:
        logger.error(f"Critical execution error in Step 2 Thread for '{theme}_{feature_type}': {e}")
        raise e
    finally:
        conn.close()
        
    return int(count)

def run_step_2(config: Dict[str, Any], run_dir: Path) -> None:
    if not bool(config["step_2.enabled"]):
        logger.info("Step 2 (Semantic Filtering) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 2: Spatial & Semantic Processing.")

    toi_name = str(config["global.toi_name"])
    input_dir_str = config["step_2.input_dir"]
    if not input_dir_str:
        raise ValueError("[GLOBAL-ARC-25] step_2.input_dir cannot be strictly empty.")
    input_dir = Path(str(input_dir_str))

    schemas_to_run = [s for s in OVERTURE_SCHEMAS if bool(config[f"step_2.{s}"])]
    if not schemas_to_run:
        logger.warning("Step 2 is enabled but no schemas are activated.")
        return

    step2_run_dir = run_dir / "step_2"
    step2_run_dir.mkdir(parents=True, exist_ok=True)

    total_saved = 0

    with ThreadPoolExecutor(max_workers=min(len(schemas_to_run), 12)) as executor:
        futures_map = {}
        
        for schema in schemas_to_run:
            theme, feature_type = schema.split('_', 1)
            local_input_path = input_dir / f"{schema}_{toi_name}.parquet"
            
            if not local_input_path.exists():
                continue
                
            cat_filter = config[f"step_2.{schema}_categories"]
            if not isinstance(cat_filter, list):
                cat_filter = ["*"]
                
            confidence = float(config["step_2.confidence"])
            
            source_expr = f"read_parquet('{local_input_path.as_posix()}')"
            output_table_name = f"out_filtered_{schema}"
            output_parquet_path = step2_run_dir / f"{schema}_{toi_name}.parquet"
            
            future = executor.submit(_execute_and_export, config, source_expr, output_table_name, output_parquet_path, theme, feature_type, cat_filter, confidence)
            futures_map[future] = schema
            
        for future in as_completed(futures_map):
            schema = futures_map[future]
            try:
                total_saved += future.result()
            except Exception as e:
                # [GLOBAL-ARC-27] Orchestrator Fail Fast
                logger.error(f"Critical failure while processing schema {schema}: {str(e)}")
                raise e
                
    logger.info(f"Step 2 processing successfully concluded. Grand total saved: \033[1;92m{total_saved}\033[0m entries.")

    # [UI-QGIS-07] Generate Step 2 Audit Workspace
    logger.info("Generating QGIS QA Audit Workspace for Step 2...")
    conn_qgis = get_duckdb_connection(config, context_id="step2_qgis")
    try:
        generator = QGISWorkspaceGenerator(
            conn=conn_qgis,
            step4_dir=step2_run_dir, # Safe backward compatibility mapping
            toi_name=toi_name,
            costing_models=[],
            contours=[],
            h3_resolution=10
        )
        generator.generate_audit_workspaces(step2_run_dir, "step_2")
    except Exception as e:
        logger.error(f"Failed to generate QGIS workspace for Step 2: {e}")
        raise e
    finally:
        conn_qgis.close()