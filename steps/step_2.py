# steps/step_2.py
# VERSION ID: 09
import logging
from pathlib import Path
from typing import Dict, Any

from core.logic_step_2 import Step2Processor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import execute_concurrent_batch
from core.utils_execution import generate_txt_audit_step
from steps.utils_audit import export_step_audit_yaml
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def _execute_and_export(config: Dict[str, Any], source_expr: str, table_name: str, out_parquet: Path, theme: str, feature_type: str, cat_filter: list, conf: float, bldg_min_area: float, dedup_res: int) -> int:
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
        
        # [GLOBAL-ARC-25] Strict lookup
        export_pq = bool(config["global.export_parquet"])
        if export_pq:
            logger.info(f"Exporting filtered {theme}_{feature_type} Master Table to Parquet...")
            conn.execute(f"COPY {table_name} TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
            
            # [GLOBAL-ARC-25] Cross-step parameters promoted to global
            h3_resolutions = config["global.h3_resolutions"]
            contract = ParquetContractValidator.get_master_schema_contract(h3_resolutions, include_siblings=True)
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=True, rule_tag="[REG-H3-SCH-01]")
        
        logger.info(f"Successfully filtered {theme}_{feature_type} -> \033[1;92m{count}\033[0m valid entries kept.")
    except Exception as e:
        logger.error(f"Critical execution error in Step 2 Thread for '{theme}_{feature_type}': {e}")
        raise e
    finally:
        conn.close()
    return int(count)

def run_step_2(config: Dict[str, Any], run_dir: Path) -> None:
    # [GLOBAL-ARC-25] Strict Config Enforcement
    if not bool(config["step_2.enabled"]):
        return

    logger.info("🧠 Starting Step 2: Spatial & Semantic Processing.")

    try:
        toi_name = str(config["global.toi_name"])
        bldg_min_area = float(config["step_2.building_min_area_m2"])
        dedup_res = int(config["step_2.dedup_h3_resolution"])
        
        # [REG-GEN-SRC-01] Encapsulated Data Routing Strategy
        use_current = bool(config["step_2.load_step_1_current_run"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in Step 2 initialization: {e}")
        raise

    if use_current:
        input_dir = run_dir / "step_1"
    else:
        try:
            input_dir = Path(str(config["step_2.in_fallback_dir"]))
            logger.info(f"   🔄 Fallback Routing Activated: Reading baseline network from {input_dir}")
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Strict lookup failed: 'step_2.in_fallback_dir' missing.")
            raise

    schemas_to_run = [s for s in OVERTURE_SCHEMAS if (f"step_2.{s}" in config and bool(config[f"step_2.{s}"]))]

    step2_run_dir = run_dir / "step_2"
    step2_run_dir.mkdir(parents=True, exist_ok=True)

    tasks = []
    for schema in schemas_to_run:
        theme, feature_type = schema.split('_', 1)
        local_input_path = input_dir / f"{schema}_{toi_name}.parquet"
        
        if not local_input_path.exists():
            logger.warning(f"Source file not found: {local_input_path.name}. Skipping {schema}.")
            continue
            
        try:
            cat_filter = config[f"step_2.{schema}_categories"]
            if not isinstance(cat_filter, list):
                raise TypeError(f"step_2.{schema}_categories must be a list.")
            confidence = float(config["step_2.confidence"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required semantic configuration for active schema {schema}: {e}")
            raise
        
        source_expr = f"read_parquet('{local_input_path.as_posix()}')"
        output_table_name = f"out_filtered_{schema}"
        output_parquet_path = step2_run_dir / f"{schema}_{toi_name}.parquet"
        
        args = (config, source_expr, output_table_name, output_parquet_path, theme, feature_type, cat_filter, confidence, bldg_min_area, dedup_res)
        tasks.append((_execute_and_export, args, schema))
        
    try:
        max_workers = int(config["global.max_threads"])
    except KeyError:
        max_workers = 12
        
    total_saved = execute_concurrent_batch(tasks, max_workers=min(len(schemas_to_run), max_workers))
    logger.info(f"Step 2 processing successfully concluded. Grand total saved: \033[1;92m{total_saved}\033[0m entries.")

    exported_files = list(step2_run_dir.glob("*.parquet"))
    if exported_files:
        conn_audit = get_duckdb_connection(config, context_id="audit_step_2")
        try:
            audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id="2")
            logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
        finally:
            conn_audit.close()
            
        yaml_path = export_step_audit_yaml(config, run_dir, "2", exported_files)
        logger.info(f"✅ Continuous YAML Audit successfully generated at: {yaml_path.as_posix()}")