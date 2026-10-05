# steps/step_3.py
# VERSION ID: 07
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_step_3 import Step3Processor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import generate_txt_audit_step
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def run_step_3(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-H3-SCH-02] Spatial Feature Store Generation (Node Schema).
    Pivots the architecture to a spatial primary key (h3_index) via vector arrays.
    """
    if "step_3.enabled" in config and not bool(config["step_3.enabled"]):
        logger.info("Step 3 is disabled. Skipping.")
        return

    logger.info("🧩 Starting Step 3: Spatial Feature Store (Node Schema)")
    
    # Restauration du mécanisme de Fallback via Safe Lookup
    input_dir_str = config["step_3.input_dir"] if "step_3.input_dir" in config else ""
    input_dir = Path(input_dir_str) if input_dir_str else (run_dir / "step_2")
    
    if input_dir_str:
        logger.info(f"   🔄 Fallback Routing Activated: Reading from {input_dir}")
        
    out_dir = run_dir / "step_3"
    out_dir.mkdir(parents=True, exist_ok=True)
    toi_name = str(config["global.toi_name"]) if "global.toi_name" in config else "default"
    
    context_id = "step3_feature_store"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step3Processor(conn)

    try:
        target_resolutions = config["step_3.target_resolutions"] if "step_3.target_resolutions" in config else []
        if not isinstance(target_resolutions, list) or not target_resolutions:
            raise ValueError("[GLOBAL-ARC-25] step_3.target_resolutions must be a non-empty list.")
        
        # Identify valid parquet files from Step 2
        source_tables = []
        for schema in OVERTURE_SCHEMAS:
            is_active = bool(config[f"step_3.{schema}"]) if f"step_3.{schema}" in config else False
                
            if not is_active:
                continue
                
            input_files = list(input_dir.glob(f"{schema}_*.parquet"))
            if not input_files:
                continue
                
            in_path = input_files[0].as_posix()
            view_name = f"view_{schema}"
            conn.execute(f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{in_path}')")
            source_tables.append(view_name)
        
        logger.info(f"   -> Processing {len(source_tables)} active schemas into Unified Spatial Node Schema across {len(target_resolutions)} resolutions...")
        
        for res in target_resolutions:
            out_table = f"out_feature_store_res{res}"
            out_file = out_dir / f"feature_store_res{res}_{toi_name}.parquet"
            
            logger.info(f"      -> Building Node Schema for Resolution {res}...")
            processor.process_feature_store(
                source_tables=source_tables,
                output_table_name=out_table,
                resolution=int(res)
            )
            
            export_pq = bool(config["global.export_parquet"]) if "global.export_parquet" in config else True
            if export_pq:
                conn.execute(f"COPY {out_table} TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
                logger.info(f"         [✔] Exported Spatial Feature Store: {out_file.name}")
                
                # [GLOBAL-ARC-27] Enforce Data Contract via Fail-Fast
                contract = ParquetContractValidator.get_node_schema_contract()
                ParquetContractValidator.validate_file(conn, out_file, contract, require_misc=False, rule_tag="[REG-H3-SCH-02]")
                logger.info("         [✔] Data Contract [REG-H3-SCH-02] validated successfully.")

        # [TOOL-AUDIT-00] Continuous Audit generation for Step 3
        exported_files = list(out_dir.glob("*.parquet"))
        if exported_files:
            conn_audit = get_duckdb_connection(config, context_id="audit_step_3")
            try:
                audit_path = generate_txt_audit_step(run_dir.name, Path("."), conn_audit, exported_files, step_id="3")
                logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
            finally:
                conn_audit.close()

    except Exception as e:
        logger.error(f"Failed during Step 3 execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Step 3 Spatial Feature Store successfully completed.")