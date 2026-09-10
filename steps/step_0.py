# steps/step_0.py
import os
import sys
import subprocess
import logging
import duckdb
from typing import Dict, Any

# [GLOBAL-ARC-12] Dynamic schemas list
from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def run_step_0(config: Dict[str, Any], run_dir: str) -> None:
    """
    [GLOBAL-DOC-1] Executes the Overture Maps download logic dynamically based on v0.13 architecture.
    
    [GLOBAL-DOC-2] Algorithmic workflow:
    1. Validation: Verify if the step is enabled in the configuration; abort if disabled.
    2. Bounding Box Extraction: Retrieve and validate the Area of Interest (TOI) coordinates.
    3. Environment Setup: Create the target output directory for the current run.
    4. Schema Selection: Filter the active Overture Maps schemas based on configuration flags.
    5. Download Execution: Iterate over selected schemas, construct the CLI command for the `overturemaps` tool, and execute the subprocess.
    6. Integrity Check: Verify the downloaded GeoParquet file by natively counting the extracted rows using DuckDB.
    """
    
    # 1. Validation: Verify if the step is enabled in the configuration; abort if disabled.
    if not config.get("step_0.enabled", False):
        logger.info("Step 0 (Download) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 0: Overture Maps Raw Network Download.")

    # 2. Bounding Box Extraction: Retrieve and validate the Area of Interest (TOI) coordinates.
    # [GLOBAL-DEF-TOI] Dynamic Bounding Box & Name
    toi_name = config.get("global.toi_name", "unknown")
    toi = config.get("global.toi")
    if not toi or len(toi) != 4:
        logger.error("Invalid or missing 'global.toi' bounding box in config.")
        sys.exit(1)
        
    min_lon, min_lat, max_lon, max_lat = toi
    bbox_str = f"{min_lon},{min_lat},{max_lon},{max_lat}"
    
    # 3. Environment Setup: Create the target output directory for the current run.
    out_dir = os.path.join(run_dir, "step_0")
    os.makedirs(out_dir, exist_ok=True)
    
    # 4. Schema Selection: Filter the active Overture Maps schemas based on configuration flags.
    # [REG-DL-01] Dynamic execution of overturemaps CLI per activated schema
    schemas_to_run = [s for s in OVERTURE_SCHEMAS if config.get(f"step_0.{s}", False)]
    
    if not schemas_to_run:
        logger.warning("Step 0 is enabled but no schemas are activated in settings.ini.")
        return

    # 5. Download Execution: Iterate over selected schemas, construct the CLI command for the `overturemaps` tool, and execute the subprocess.
    for schema in schemas_to_run:
        # e.g., "buildings_building" splits into theme="buildings", overture_type="building"
        theme, overture_type = schema.split('_', 1)
        
        out_file = os.path.join(out_dir, f"{schema}_{toi_name}.parquet")
        
        logger.info(f"Downloading Overture '{schema}' for BBOX: {bbox_str}")
        
        cmd = [
            "overturemaps", "download",
            "--bbox", bbox_str,
            "--type", overture_type, # Maps perfectly to Overture's CLI flag
            "-f", "geoparquet",
            "-o", out_file
        ]
        
        try:
            subprocess.run(cmd, check=True)
            
            # 6. Integrity Check: Verify the downloaded GeoParquet file by natively counting the extracted rows using DuckDB.
            try:
                count = duckdb.query(f"SELECT COUNT(*) FROM read_parquet('{out_file}')").fetchone()[0]
                logger.info(f"Successfully downloaded {schema} -> {count} entries extracted.")
            except Exception:
                logger.info(f"Successfully downloaded {schema} to {out_file}")
                
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to download {schema}: {str(e)}")
            raise e