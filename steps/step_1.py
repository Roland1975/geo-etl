# steps/step_1.py
# VERSION ID: 12
import logging
from pathlib import Path
from typing import Dict, Any

from core.logic_step_1 import Step1Processor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch
from core.utils_execution import generate_txt_audit_step
from steps.utils_audit import export_step_audit_yaml
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, theme: str, feature_type: str, toi_bbox: list, h3_resolutions: list, segmentize_step_m: float) -> int:
    logger.info(f"Executing H3 Indexing & Geometry processing for: {theme}_{feature_type}...")
    
    context_id = f"step1_{theme}_{feature_type}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step1Processor(conn, toi_bbox, h3_resolutions, segmentize_step_m)
    
    try:
        processor.process_feature(source_expression=source_expr, output_table_name=table_name, theme=theme, feature_type=feature_type)
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        count = res[0] if res else 0
        
        # [GLOBAL-ARC-25] Strict lookup
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            logger.info(f"Exporting {theme}_{feature_type} Master Table to Parquet...")
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
            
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
    # [GLOBAL-ARC-25] Strict Config Enforcement
    if not bool(config["step_1.enabled"]):
        return

    logger.info("Starting Step 1: Spatial Anchoring, H3 Polyfill & Master Table Generation.")

    try:
        toi_name = str(config["global.toi_name"])
        toi_bbox = config["global.toi"]
        
        # [GLOBAL-ARC-25] Cross-step parameters promoted to global
        h3_resolutions = config["global.h3_resolutions"]
        segmentize_step_m = float(config["global.segmentize_step_m"])
        
        # [REG-GEN-SRC-01] Encapsulated Data Routing Strategy
        use_current = bool(config["step_1.load_step_0_current_run"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in Step 1 initialization: {e}")
        raise

    if use_current:
        input_dir = run_dir / "step_0"
    else:
        try:
            input_dir = Path(str(config["step_1.in_fallback_dir"]))
            logger.info(f"   🔄 Fallback Routing Activated: Reading raw data from {input_dir}")
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed: 'step_1.in_fallback_dir' missing for offline routing.")
            raise

    schemas_to_run = [s for s in OVERTURE_SCHEMAS if (f"step_1.{s}" in config and bool(config[f"step_1.{s}"]))]
    
    step1_run_dir = run_dir / "step_1"
    step1_run_dir.mkdir(parents=True, exist_ok=True)

    tasks = []
    for schema in schemas_to_run:
        theme, feature_type = schema.split('_', 1)
        local_input_path = input_dir / f"{schema}_{toi_name}.parquet"
        
        if not local_input_path.exists():
            fallback_input_path = input_dir / f"raw_{schema}_{toi_name}.parquet"
            if fallback_input_path.exists():
                local_input_path = fallback_input_path
            else:
                logger.warning(f"Source file not found: {local_input_path.name}. Skipping {schema}.")
                continue
        
        source_expr = f"read_parquet('{local_input_path.as_posix()}')"
        output_table_name = f"out_master_{schema}"
        output_parquet_path = step1_run_dir / f"{schema}_{toi_name}.parquet"
        
        args = (config, source_expr, output_table_name, output_parquet_path, theme, feature_type, toi_bbox, h3_resolutions, segmentize_step_m)
        tasks.append((_execute_and_export, args, schema))
        
    try:
        max_workers = int(config["global.max_threads"])
    except KeyError:
        max_workers = 12
        
    total_saved = execute_concurrent_batch(tasks, max_workers=min(len(schemas_to_run), max_workers))
    logger.info(f"Step 1 processing successfully concluded. Total geometries processed: \033[1;92m{total_saved}\033[0m.")

    exported_files = list(step1_run_dir.glob("*.parquet"))
    if exported_files:
        conn_audit = get_duckdb_connection(config, context_id="audit_step_1")
        try:
            audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id="1")
            logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
        finally:
            conn_audit.close()
            
        yaml_path = export_step_audit_yaml(config, run_dir, "1", exported_files)
        logger.info(f"✅ Continuous YAML Audit successfully generated at: {yaml_path.as_posix()}")