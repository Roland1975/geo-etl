# steps/step_2.py
# VERSION ID: 03
import logging
from pathlib import Path
from typing import Dict, Any, List

from core.logic_step_2 import Step2Processor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch, trigger_qgis_generation
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, theme: str, feature_type: str, cat_filter: List[str], conf: float, bldg_min_area: float, dedup_res: int) -> int:
    logger.info(f"Applying semantic and spatial filters for: {theme}_{feature_type}...")
    
    context_id = f"step2_{theme}_{feature_type}"
    conn = get_duckdb_connection(config, context_id=context_id)
    
    processor = Step2Processor(conn)
    
    try:
        processor.process_feature(
            source_expression=source_expr, 
            output_table_name=table_name, 
            theme=theme, 
            feature_type=feature_type, 
            categories_filter=cat_filter, 
            confidence_threshold=conf,
            building_min_area_m2=bldg_min_area,
            dedup_h3_resolution=dedup_res
        )
        
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        logger.info(f"Exporting filtered {theme}_{feature_type} Master Table to Parquet...")
        conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET)")
        
        # [GLOBAL-ARC-36] Zero Trust Pre-Export Validation (SSOT Shield)
        h3_resolutions = config["step_1.h3_resolutions"]
        contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=True)
        ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=True, rule_tag="[REG-H3-SCH-01]")
        logger.info(f"   [✔] Data Contract [REG-H3-SCH-01] validated successfully.")
        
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

    logger.info("🧠 Starting Step 2: Spatial & Semantic Processing.")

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

    bldg_min_area = float(config["step_2.building_min_area_m2"])
    dedup_res = int(config["step_2.dedup_h3_resolution"])

    # [GLOBAL-ARC-31] Centralized task dispatching
    tasks = []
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
        
        args = (config, source_expr, output_table_name, output_parquet_path, theme, feature_type, cat_filter, confidence, bldg_min_area, dedup_res)
        tasks.append((_execute_and_export, args, schema))
        
    total_saved = execute_concurrent_batch(tasks, max_workers=min(len(schemas_to_run), 12))
    logger.info(f"Step 2 processing successfully concluded. Grand total saved: \033[1;92m{total_saved}\033[0m entries.")

    # [GLOBAL-ARC-31] Centralized QGIS Orchestration
    init_kwargs = {
        "step4_dir": step2_run_dir,
        "toi_name": toi_name,
        "costing_models": [],
        "contours": [],
        "h3_resolution": 10,
        "sample_size": int(config["ui_qgis.sample_size"])
    }
    trigger_qgis_generation(config, "step2_qgis", init_kwargs, "generate_audit_workspaces", (step2_run_dir, "step_2"))