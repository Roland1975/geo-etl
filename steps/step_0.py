# steps/step_0.py
# VERSION ID: 16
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

def run_step_0(config: Dict[str, Any], run_dir: Path) -> None:
    """
    [GLOBAL-ARC-12] Pure Semantic Mapping Engine for Step 0.
    Subprocess extraction is decoupled. Exclusively reads from securely versioned directories.
    """
    if not bool(config["alias_mapping.enabled"]):
        logger.info("Step 0 (Semantic Mapping) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 0: Semantic Mapping Engine (Data-Driven).")
    
    try:
        toi_name = str(config["global.toi_name"])
        release_version = str(config["alias_mapping.overture_release"])
        overture_base = str(config["global.overture_base_dir"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Missing required key in Step 0 initialization: {e}")
        raise
        
    out_dir = run_dir / "step_0"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    # [REG-GEN-SRC-01] Targeting deterministic baseline repositories
    base_dir = run_dir.parents[2]
    overture_in_dir = base_dir / overture_base / release_version / toi_name
    transit_baseline_dir = base_dir / str(config["global.transit_baseline_dir"])
    
    schemas_to_run = []
    for s in OVERTURE_SCHEMAS:
        key = f"alias_mapping.{s}"
        if key in config and bool(config[key]):
            schemas_to_run.append(s)
    
    if not schemas_to_run:
        logger.warning("No schemas activated in settings.ini.")
        return

    conn = get_duckdb_connection(config, context_id="step0_mapping")
    processor = Step0Processor(conn)
    
    ssot_data = ParquetContractValidator._load_yaml()
    try:
        contracts_list = ssot_data["contracts"]
    except KeyError:
        contracts_list = []
        
    exported_files = []

    try:
        for schema in schemas_to_run:
            theme, feature_type = schema.split('_', 1)
            out_file = out_dir / f"{schema}_{toi_name}.parquet"
            
            contract = next((c for c in contracts_list if c.get("step", "").startswith("Step 0") and c.get("theme") == theme and c.get("type") == feature_type), None)
            if not contract:
                raise ValueError(f"[GLOBAL-ARC-30] Missing SSOT contract for Step 0 {schema}.")
            
            if schema.startswith("transit_"):
                raw_file = transit_baseline_dir / f"{schema}_baseline.parquet"
                if not raw_file.exists():
                    logger.warning(f"Transit baseline not found at {raw_file}. Skipping.")
                    continue
                logger.info(f"   -> Mapping Local Baseline: '{schema}' via SSOT Contract...")
            else:
                raw_file = overture_in_dir / f"raw_{schema}_{toi_name}.parquet"
                if not raw_file.exists():
                    logger.warning(f"Raw Overture file not found at {raw_file}. Ensure you ran 'make fetch-overture' first. Skipping.")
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
        
    trigger_continuous_audits(config, run_dir, "0", exported_files)