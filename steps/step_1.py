# steps/step_1.py
# VERSION ID: 04
import logging
from pathlib import Path
from typing import Dict, Any, List

from core.logic_step_1 import Step1Processor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch, trigger_qgis_generation
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, theme: str, feature_type: str, toi_bbox: List[float], h3_resolutions: List[int], segmentize_step_m: float) -> int:
    logger.info(f"Executing H3 Indexing & Geometry processing for: {theme}_{feature_type}...")
    
    context_id = f"step1_{theme}_{feature_type}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step1Processor(conn, toi_bbox, h3_resolutions, segmentize_step_m)
    
    try:
        processor.process_feature(source_expression=source_expr, output_table_name=table_name, theme=theme, feature_type=feature_type)
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        logger.info(f"Exporting {theme}_{feature_type} Master Table to Parquet...")
        conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
        
        # [GLOBAL-ARC-36] Zero Trust Pre-Export Validation (SSOT Shield)
        contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=False)
        ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=True, rule_tag="[REG-H3-SCH-01]")
        
        logger.info(f"Successfully processed {theme}_{feature_type} -> \033[1;92m{count}\033[0m entries saved.")
    except Exception as e:
        logger.error(f"Critical execution error in Step 1 Thread for '{theme}_{feature_type}': {e}")
        raise e
    finally:
        conn.close()
        
    return int(count)

def run_step_1(config: Dict[str, Any], run_dir: Path) -> None:
    if not bool(config["step_1.enabled"]):
        logger.info("Step 1 (H3 Indexation) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 1: Spatial Anchoring, H3 Polyfill & Master Table Generation.")

    toi_name = str(config["global.toi_name"])
    toi_bbox = config["global.toi"]
    if not isinstance(toi_bbox, list):
        raise ValueError("[GLOBAL-ARC-25] global.toi must be a list of floats.")
        
    h3_resolutions = config["step_1.h3_resolutions"]
    if not isinstance(h3_resolutions, list):
        h3_resolutions = [8, 9, 10]
        
    segmentize_step_m = float(config["step_1.segmentize_step_m"])
    
    input_dir_str = config["step_1.input_dir"]
    if not input_dir_str:
        raise ValueError("[GLOBAL-ARC-25] step_1.input_dir cannot be strictly empty.")
    input_dir = Path(str(input_dir_str))

    transit_baseline_dir = Path(str(config["global.transit_baseline_dir"]))

    schemas_to_run = [s for s in OVERTURE_SCHEMAS if bool(config[f"step_1.{s}"])]
    if not schemas_to_run:
        logger.warning("Step 1 is enabled but no schemas are activated in settings.ini.")
        return

    step1_run_dir = run_dir / "step_1"
    step1_run_dir.mkdir(parents=True, exist_ok=True)

    # [GLOBAL-ARC-31] Centralized task dispatching
    tasks = []
    for schema in schemas_to_run:
        theme, feature_type = schema.split('_', 1)
        
        # Smart Routing: Transit sources point statically to the generic national baseline
        if schema.startswith("transit_"):
            local_input_path = transit_baseline_dir / f"{schema}_baseline.parquet"
        else:
            local_input_path = input_dir / f"{schema}_{toi_name}.parquet"
        
        if not local_input_path.exists():
            logger.warning(f"Source file missing for {schema} at {local_input_path.as_posix()}. Skipping.")
            continue
        
        source_expr = f"read_parquet('{local_input_path.as_posix()}')"
        output_table_name = f"out_master_{schema}"
        output_parquet_path = step1_run_dir / f"{schema}_{toi_name}.parquet"
        
        args = (config, source_expr, output_table_name, output_parquet_path, theme, feature_type, toi_bbox, h3_resolutions, segmentize_step_m)
        tasks.append((_execute_and_export, args, schema))
        
    total_saved = execute_concurrent_batch(tasks, max_workers=min(len(schemas_to_run), 12))
    logger.info(f"Step 1 processing successfully concluded. Total geometries processed: \033[1;92m{total_saved}\033[0m.")

    # [GLOBAL-ARC-31] Centralized QGIS Orchestration
    init_kwargs = {
        "step4_dir": step1_run_dir,
        "toi_name": toi_name,
        "costing_models": [],
        "contours": [],
        "h3_resolution": 10,
        "sample_size": int(config["ui_qgis.sample_size"])
    }
    trigger_qgis_generation(config, "step1_qgis", init_kwargs, "generate_audit_workspaces", (step1_run_dir, "step_1"))