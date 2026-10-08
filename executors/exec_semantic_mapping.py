# executors/exec_semantic_mapping.py
# VERSION ID: 01
import logging
import duckdb
from pathlib import Path
from typing import Dict, Any

from config.settings import OVERTURE_SCHEMAS
from core.logic_step_0 import Step0Processor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)

def run(config: Dict[str, Any], run_dir: Path, alias_name: str, inputs_dict: Dict[str, Path]) -> None:
    """
    [GLOBAL-ARC-12] Pure Semantic Mapping Engine.
    [DAG-ARCHITECTURE] Agnostic execution: fully driven by its dynamically assigned 'alias_name'.
    Extracts specified operational keys to native columns and neatly packs the rest into a strict STRUCT.
    """
    logger.info(f"Starting Executor: Semantic Mapping (Data-Driven) under alias '{alias_name}'.")
    
    try:
        toi_name = str(config["global.toi_name"])
        release_version = str(config[f"{alias_name}.overture_release"])
        overture_base = str(config["global.overture_base_dir"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Missing required key in executor initialization: {e}")
        raise
        
    out_dir = run_dir / alias_name
    out_dir.mkdir(parents=True, exist_ok=True)
    
    # Reads from global base, no upstream DAG dependencies required
    base_dir = run_dir.parents[2]
    overture_in_dir = base_dir / overture_base / release_version / toi_name
    transit_baseline_dir = base_dir / str(config["global.transit_baseline_dir"])
    
    schemas_to_run = []
    for s in OVERTURE_SCHEMAS:
        key = f"{alias_name}.{s}"
        if key in config and bool(config[key]):
            schemas_to_run.append(s)
    
    if not schemas_to_run:
        logger.warning(f"No schemas activated for alias '{alias_name}' in configuration.")
        return

    conn = get_duckdb_connection(config, context_id=f"exec_mapping_{alias_name}")
    processor = Step0Processor(conn)
    
    ssot_data = ParquetContractValidator._load_yaml()
    contracts_list = ssot_data.get("contracts", [])
        
    exported_files = []

    try:
        for schema in schemas_to_run:
            theme, feature_type = schema.split('_', 1)
            out_file = out_dir / f"{schema}_{toi_name}.parquet"
            
            # [DAG-ARCHITECTURE] Agnostic SSOT matching
            contract = next((c for c in contracts_list if 
                             (c.get("executor", c.get("step", "")).startswith("exec_semantic_mapping") or 
                              c.get("executor", c.get("step", "")).startswith("Step 0")) 
                             and c.get("theme") == theme and c.get("type") == feature_type), None)
            
            if not contract:
                raise ValueError(f"[GLOBAL-ARC-30] Missing SSOT contract for '{schema}' mapped to 'exec_semantic_mapping'.")
            
            if schema.startswith("transit_"):
                raw_file = transit_baseline_dir / f"{schema}_baseline.parquet"
                if not raw_file.exists():
                    logger.warning(f"Transit baseline not found at {raw_file}. Skipping.")
                    continue
                logger.info(f"   -> Mapping Local Baseline: '{schema}' via SSOT Contract...")
            else:
                raw_file = overture_in_dir / f"raw_{schema}_{toi_name}.parquet"
                if not raw_file.exists():
                    logger.warning(f"Raw Overture file not found at {raw_file}. Skipping.")
                    continue
                logger.info(f"   -> Mapping Overture Raw Data: '{schema}' via SSOT Contract...")
            
            count = processor.process_raw_download(raw_file, out_file, contract)
            
            expected_schema = {}
            for col in contract.get("columns", []):
                if "name" in col and "type" in col:
                    expected_schema[col["name"]] = col["type"]
                    
            ParquetContractValidator.validate_file(conn, out_file, expected_schema, require_misc=True, rule_tag="[GLOBAL-ARC-36]")
            
            logger.info(f"      Successfully mapped {schema} -> \033[1;92m{count}\033[0m entries extracted.")
            exported_files.append(out_file)
                
    finally:
        conn.close()
        
    # L'identifiant de l'alias est utilisé dynamiquement comme step_id pour l'audit continu
    trigger_continuous_audits(config, run_dir, alias_name, exported_files)