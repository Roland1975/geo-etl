# tools/fetch_overture.py
# VERSION ID: 04

import argparse
import sys
import subprocess
import logging
from pathlib import Path
from typing import Optional

# Enforce local package resolution to utilize the existing configuration engine
sys.path.append(str(Path(__file__).parent.parent))
from config.settings import load_config, OVERTURE_SCHEMAS

logger = logging.getLogger(__name__)

def fetch_overture(toi_override: Optional[str] = None) -> None:
    """
    [GLOBAL-ARC-12] Autonomously orchestrates the remote ingestion of Overture Maps Data.
    Decoupled from alias_mapping to improve resilience and allow multi-TOI pre-fetching.
    """
    config = load_config()
    
    try:
        # 1. Resolve TOI (Apply CLI override if provided)
        active_toi = toi_override if toi_override else str(config["global.active_toi"])
        toi_key = f"global.toi_{active_toi}"
        toi_bbox = config[toi_key]
        
        min_lon, min_lat, max_lon, max_lat = toi_bbox
        bbox_str = f"{min_lon},{min_lat},{max_lon},{max_lat}"
        
        # 2. Resolve Release Definition & Base Directory [GLOBAL-CFG-1]
        # Bascule sur l'alias_mapping au lieu de step_0
        release_version = str(config["alias_mapping.overture_release"])
        overture_base_dir = str(config["global.overture_base_dir"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Missing required configuration key for Overture Fetch: {e}")
        sys.exit(1)
        
    schemas_to_run = []
    for s in OVERTURE_SCHEMAS:
        # Scanne les thématiques actives dans alias_mapping
        key = f"alias_mapping.{s}"
        if key in config and bool(config[key]):
            schemas_to_run.append(s)
            
    if not schemas_to_run:
        logger.warning("No Overture schemas activated in alias_mapping configuration.")
        return
        
    # 3. Setup Immutable Directories (Enforces Versioning & TOI segregation)
    out_dir = Path(overture_base_dir) / release_version / active_toi
    out_dir.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"🌍 Downloading Overture Maps data (Release: {release_version}) for TOI: {active_toi} ({bbox_str})")
    
    # 4. Fetch Strategy
    for schema in schemas_to_run:
        if schema.startswith("transit_"):
            continue
            
        theme, feature_type = schema.split('_', 1)
        raw_file = out_dir / f"raw_{schema}_{active_toi}.parquet"
        
        logger.info(f"   -> Fetching '{schema}' into {raw_file}...")
        cmd = [
            "overturemaps", "download", 
            "--bbox", bbox_str, 
            "--type", feature_type, 
            "-f", "geoparquet", 
            "-o", str(raw_file),
            "--release", release_version
        ]
        
        try:
            subprocess.run(cmd, check=True)
        except subprocess.CalledProcessError as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to download {schema} via Overture Maps CLI: {e}")
            sys.exit(1)
            
    logger.info("✅ Overture fetch complete.")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='\033[96m%(levelname)s:\033[0m %(message)s')
    parser = argparse.ArgumentParser(description="Fetch Overture Maps Data.")
    parser.add_argument("--toi", type=str, help="Override active TOI name (must be defined in INI).")
    args = parser.parse_args()
    fetch_overture(args.toi)