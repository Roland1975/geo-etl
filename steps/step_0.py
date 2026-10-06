# steps/step_0.py
# VERSION ID: 13
import sys
import subprocess
import logging
import duckdb
import shutil
from pathlib import Path
from typing import Dict, Any

from config.settings import OVERTURE_SCHEMAS
from core.logic_step_0 import Step0Processor
from core.engine import get_duckdb_connection
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import generate_txt_audit_step
from steps.utils_audit import export_step_audit_yaml

logger = logging.getLogger(__name__)

def _download_overture(config: Dict[str, Any], raw_dir: Path, out_dir: Path, toi_name: str, bbox_str: str, run_name: str, run_dir: Path) -> None:
    logger.info("Downloading and Mapping Raw Data (Overture Cloud & Local Baselines)...")
    
    try:
        release_version = str(config["step_0.overture_release"])
    except KeyError:
        release_version = ""
        
    transit_baseline_dir = Path(str(config["global.transit_baseline_dir"]))
        
    schemas_to_run = [s for s in OVERTURE_SCHEMAS if bool(config[f"step_0.{s}"])]
    
    if not schemas_to_run:
        logger.warning("No schemas activated in settings.ini.")
        return

    conn = get_duckdb_connection(config, context_id="step0_mapping")
    processor = Step0Processor(conn)
    
    ssot_data = ParquetContractValidator._load_yaml()
    contracts_list = ssot_data.get("contracts", [])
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
                raw_file = raw_dir / f"raw_{schema}_{toi_name}.parquet"
                log_msg = f"   -> Downloading Cloud Data '{schema}' for BBOX: {bbox_str}"
                if release_version: log_msg += f" (Pinned: {release_version})"
                logger.info(log_msg)
                
                cmd = ["overturemaps", "download", "--bbox", bbox_str, "--type", feature_type, "-f", "geoparquet", "-o", str(raw_file)]
                if release_version: cmd.extend(["--release", release_version])
                
                try:
                    subprocess.run(cmd, check=True)
                    if not raw_file.exists():
                        logger.warning(f"No data found for {schema} remotely. Skipping.")
                        continue
                except subprocess.CalledProcessError as e:
                    logger.error(f"Failed to download {schema} via Overture Maps CLI: {str(e)}")
                    raise e
            
            count = processor.process_raw_download(raw_file, out_file, contract)
            expected_schema = {col["name"]: col["type"] for col in contract["columns"]}
            ParquetContractValidator.validate_file(conn, out_file, expected_schema, require_misc=True, rule_tag="[GLOBAL-ARC-36]")
            
            logger.info(f"      Successfully mapped {schema} -> \033[1;92m{count}\033[0m entries extracted.")
            exported_files.append(out_file)
                
        if exported_files:
            audit_path = generate_txt_audit_step(run_name, Path("."), conn, exported_files, step_id="0")
            logger.info(f"✅ Continuous TXT Audit successfully generated at: {audit_path.as_posix()}")
            
    finally:
        conn.close()
        
    # Exécuté hors de la connexion DuckDB principale de l'étape pour garantir la sécurité
    if exported_files:
        yaml_path = export_step_audit_yaml(config, run_dir, "0", exported_files)
        logger.info(f"✅ Continuous YAML Audit successfully generated at: {yaml_path.as_posix()}")

def run_step_0(config: Dict[str, Any], run_dir: Path) -> None:
    if not bool(config["step_0.enabled"]):
        logger.info("Step 0 (Download Overture) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 0: Raw Network Extraction & Semantic Mapping (Overture Maps).")

    toi_name = str(config["global.toi_name"])
    toi = config["global.toi"]
    if not toi or not isinstance(toi, list) or len(toi) != 4:
        logger.error("[GLOBAL-ARC-25] Invalid or missing 'global.toi' bounding box in config.")
        sys.exit(1)
        
    min_lon, min_lat, max_lon, max_lat = toi
    bbox_str = f"{min_lon},{min_lat},{max_lon},{max_lat}"
    
    out_dir = run_dir / "step_0"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    raw_dir = run_dir / "temp_raw_step_0"
    raw_dir.mkdir(parents=True, exist_ok=True)
    
    run_name = run_dir.name

    try:
        _download_overture(config, raw_dir, out_dir, toi_name, bbox_str, run_name, run_dir)
    finally:
        if raw_dir.exists():
            shutil.rmtree(raw_dir, ignore_errors=True)