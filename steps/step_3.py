# steps/step_3.py
# VERSION ID: 10
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_step_3 import Step3Processor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import (
    resolve_step_input_dir,
    trigger_continuous_audits
)
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def run_step_3(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [REG-H3-SCH-02] Spatial Feature Store Generation (Node Schema).
    Pivots the architecture to a spatial primary key (h3_index) via vector arrays.
    """
    # [GLOBAL-ARC-25] Strict Config Enforcement
    if not bool(config["alias_feature_store.enabled"]):
        logger.info("Step 3 is disabled. Skipping.")
        return

    logger.info("🧩 Starting Step 3: Spatial Feature Store (Node Schema)")
    
    try:
        toi_name = str(config["global.toi_name"])
        target_resolutions = config["alias_feature_store.target_resolutions"]
        if not isinstance(target_resolutions, list) or not target_resolutions:
            raise ValueError("[GLOBAL-ARC-25] step_3.target_resolutions must be a non-empty list.")
            
        # [REG-GEN-SRC-01] Encapsulated Data Routing Strategy via Centralized Utility
        input_dir = resolve_step_input_dir(config, run_dir, current_step_id=3, dependency_step_id=2)
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in Step 3 initialization: {e}")
        raise
        
    out_dir = run_dir / "step_3"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    context_id = "step3_feature_store"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = Step3Processor(conn)

    try:
        # Identify valid parquet files from Step 2
        source_tables = []
        for schema in OVERTURE_SCHEMAS:
            schema_key = f"alias_feature_store.{schema}"
            is_active = bool(config[schema_key]) if schema_key in config else False
                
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
            
            # [GLOBAL-ARC-25] Strict lookup
            export_pq = bool(config["global.export_parquet"])
            if export_pq:
                conn.execute(f"COPY {out_table} TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
                logger.info(f"         [✔] Exported Spatial Feature Store: {out_file.name}")
                
                # [GLOBAL-ARC-27] Enforce Data Contract via Fail-Fast
                contract = ParquetContractValidator.get_node_schema_contract()
                ParquetContractValidator.validate_file(conn, out_file, contract, require_misc=False, rule_tag="[REG-H3-SCH-02]")
                logger.info("         [✔] Data Contract [REG-H3-SCH-02] validated successfully.")

        # [TOOL-AUDIT-00] Continuous Audit generation for Step 3
        exported_files = list(out_dir.glob("*.parquet"))
        trigger_continuous_audits(config, run_dir, "3", exported_files)

    except Exception as e:
        logger.error(f"Failed during Step 3 execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Step 3 Spatial Feature Store successfully completed.")