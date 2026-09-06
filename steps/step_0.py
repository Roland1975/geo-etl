# steps/step_0.py
import os
import sys
import subprocess
import logging
import duckdb
from typing import Dict, Any

logger = logging.getLogger(__name__)

def run_step_0(config: Dict[str, Any], run_dir: str) -> None:
    """
    [GLOBAL-DOC-1] 1. Executes the Overture Maps download logic.
    [GLOBAL-DOC-1] 2. Applies spatial filtering via Bounding Box.
    [GLOBAL-DOC-1] 3. Saves results in the current run's step_0 folder.
    """
    if not config.get("step_0.enabled", False):
        logger.info("Step 0 (Download) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 0: Overture Maps Raw Network Download.")

    # [GLOBAL-DEF-TOI] Dynamic Bounding Box & Name (using dot notation)
    toi_name = config.get("global.toi_name", "unknown")
    toi = config.get("global.toi")
    if not toi or len(toi) != 4:
        logger.error("Invalid or missing 'global.toi' bounding box in config.")
        sys.exit(1)
        
    min_lon, min_lat, max_lon, max_lat = toi
    bbox_str = f"{min_lon},{min_lat},{max_lon},{max_lat}"
    
    # [REG-DL-02] Target directory is now inside the current run folder
    out_dir = os.path.join(run_dir, "step_0")
    os.makedirs(out_dir, exist_ok=True)
    
    # Map theme to Overture type
    theme_mapping = {
        "buildings": "building",
        "transportation": "segment",
        "places": "place"
    }
    
    # [REG-DL-01] Execution of overturemaps CLI per activated theme (using dot notation)
    for theme, overture_type in theme_mapping.items():
        if config.get(f"step_0.{theme}", False):
            out_file = os.path.join(out_dir, f"{theme}_{toi_name}.parquet")
            
            logger.info(f"Downloading Overture '{theme}' for BBOX: {bbox_str}")
            
            cmd = [
                "overturemaps", "download",
                "--bbox", bbox_str,
                "--type", overture_type,
                "-f", "geoparquet",
                "-o", out_file
            ]
            
            try:
                subprocess.run(cmd, check=True)
                
                # Count extracted rows natively using DuckDB on the Parquet file
                try:
                    count = duckdb.query(f"SELECT COUNT(*) FROM read_parquet('{out_file}')").fetchone()[0]
                    logger.info(f"Successfully downloaded {theme} -> {count} entries extracted.")
                except Exception:
                    logger.info(f"Successfully downloaded {theme} to {out_file}")
                    
            except subprocess.CalledProcessError as e:
                logger.error(f"Failed to download {theme}: {str(e)}")
                raise e