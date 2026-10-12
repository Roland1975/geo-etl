# executors/exec_20_build_feature_store.py
# VERSION ID: 03
import logging
from pathlib import Path
from typing import Dict, Any

from core.engine import get_duckdb_connection
from core.logic_20_build_feature_store import FeatureStoreProcessor
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [DAG-ARCHITECTURE] Spatial Feature Store Generation (Node Schema).
    Agnostic execution: fully driven by its dynamically assigned 'alias_name'.
    Iterates dynamically over upstream dependencies resolved via inputs_dict.
    Pivots the architecture to a spatial primary key (h3_index) via vector arrays.
    """
    logger.info(f"Starting Executor: Spatial Feature Store (Node Schema) under alias '{alias_name}'.")
    
    try:
        toi_name = str(config["global.toi_name"])
        target_resolutions = config[f"{alias_name}.target_resolutions"]
        if not isinstance(target_resolutions, list) or not target_resolutions:
            raise ValueError(f"[GLOBAL-ARC-25] {alias_name}.target_resolutions must be a non-empty list.")
            
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Strict lookup failed in executor initialization: {e}")
        raise
        
    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)
    
    context_id = f"exec_fs_{alias_name}"
    conn = get_duckdb_connection(config, context_id=context_id)
    processor = FeatureStoreProcessor(conn)

    try:
        # Identify valid parquet files from upstream DAG dependencies
        source_tables = []
        for schema in OVERTURE_SCHEMAS:
            schema_key = f"{alias_name}.{schema}"
            is_active = bool(config[schema_key]) if schema_key in config else False
                
            if not is_active:
                continue
            
            # Scan upstream dependencies for matching schema outputs
            input_files = []
            for dep_dir in inputs_dict.values():
                candidates = list(dep_dir.glob(f"{schema}_*.parquet"))
                if candidates:
                    input_files.extend(candidates)
                    break # Stop at the first upstream dependency that provides this schema
                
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
            
            # [GLOBAL-ARC-25] Strict Config Enforcement
            export_pq = bool(config["global.export_parquet"])
            if export_pq:
                conn.execute(f"COPY {out_table} TO '{out_file.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD')")
                logger.info(f"         [✔] Exported Spatial Feature Store: {out_file.name}")
                
                # [GLOBAL-ARC-27] Enforce Data Contract via Fail-Fast
                contract = ParquetContractValidator.get_node_schema_contract()
                ParquetContractValidator.validate_file(conn, out_file, contract, require_misc=False, rule_tag="[REG-H3-SCH-02]")
                logger.info("         [✔] Data Contract [REG-H3-SCH-02] validated successfully.")

        exported_files = list(out_dir.glob("*.parquet"))
        trigger_continuous_audits(config, run_dir, alias_name, exported_files)

    except Exception as e:
        logger.error(f"Failed during Spatial Feature Store execution: {str(e)}")
        raise e
    finally:
        conn.close()

    logger.info("Spatial Feature Store successfully completed.")