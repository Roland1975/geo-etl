# VERSION ID: ST028
import sys
import subprocess
import logging
import duckdb
from pathlib import Path
from typing import Dict, Any

from config.settings import OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def run_step_0(config: Dict[str, Any], run_dir: Path) -> None:
    if not bool(config["step_0.enabled"]):
        logger.info("Step 0 (Download) is explicitly disabled. Skipping.")
        return

    logger.info("Starting Step 0: Overture Maps Raw Network Download.")

    toi_name = str(config["global.toi_name"])
    toi = config["global.toi"]
    if not toi or not isinstance(toi, list) or len(toi) != 4:
        logger.error("[GLOBAL-ARC-25] Invalid or missing 'global.toi' bounding box in config.")
        sys.exit(1)
        
    min_lon, min_lat, max_lon, max_lat = toi
    bbox_str = f"{min_lon},{min_lat},{max_lon},{max_lat}"
    
    out_dir = run_dir / "step_0"
    out_dir.mkdir(parents=True, exist_ok=True)
    
    schemas_to_run = [s for s in OVERTURE_SCHEMAS if bool(config[f"step_0.{s}"])]
    
    if not schemas_to_run:
        logger.warning("Step 0 is enabled but no schemas are activated in settings.ini.")
        return

    for schema in schemas_to_run:
        theme, overture_type = schema.split('_', 1)
        
        out_file = out_dir / f"{schema}_{toi_name}.parquet"
        logger.info(f"Downloading Overture '{schema}' for BBOX: {bbox_str}")
        
        cmd = [
            "overturemaps", "download",
            "--bbox", bbox_str,
            "--type", overture_type,
            "-f", "geoparquet",
            "-o", str(out_file)
        ]
        
        try:
            subprocess.run(cmd, check=True)
            try:
                res = duckdb.query(f"SELECT COUNT(*) FROM read_parquet('{out_file.as_posix()}')").fetchone()
                count = res[0] if res else 0
                logger.info(f"Successfully downloaded {schema} -> {count} entries extracted.")
            except Exception:
                logger.info(f"Successfully downloaded {schema} to {out_file.name}")
                
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to download {schema}: {str(e)}")
            raise e