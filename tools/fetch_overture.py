# tools/fetch_overture.py
# VERSION ID: 09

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


def fetch_overture(dataset_override: Optional[str] = None, fetch_all: bool = False) -> None:
    """
    [GLOBAL-ARC-12] Autonomously orchestrates the remote ingestion of Overture Maps Data.
    Decoupled from alias_05__ingest_overture_transit to improve resilience and allow multi-TOI pre-fetching.
    """
    config = load_config()

    alias_prefix = (
        "alias_05__ingest_overture_transit"
        if "alias_05__ingest_overture_transit.overture_release" in config
        else "alias_mapping"
    )

    try:
        dataset_name = (
            dataset_override
            if dataset_override
            else str(config[f"{alias_prefix}.overture_source_dataset"])
        )
        toi_key = f"global.toi_{dataset_name}"
        toi_bbox = config[toi_key]

        min_lon, min_lat, max_lon, max_lat = toi_bbox
        bbox_str = f"{min_lon},{min_lat},{max_lon},{max_lat}"

        release_version = str(config[f"{alias_prefix}.overture_release"])
        overture_base_dir = str(config["global.overture_base_dir"])
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Missing required configuration key for Overture Fetch: {e}")
        sys.exit(1)

    schemas_to_run = []
    if fetch_all:
        logger.info("📦 [DATA LAKE MODE] Forcing download of ALL 17 Overture schemas regardless of INI...")
        schemas_to_run = OVERTURE_SCHEMAS
    else:
        for s in OVERTURE_SCHEMAS:
            alias_key = f"{alias_prefix}.{s}"
            global_key = f"global.{s}"
            if alias_key in config:
                if bool(config[alias_key]):
                    schemas_to_run.append(s)
            elif global_key in config and bool(config[global_key]):
                schemas_to_run.append(s)

    if not schemas_to_run:
        logger.warning(f"No Overture schemas activated in {alias_prefix} or global configuration.")
        return

    out_dir = Path(overture_base_dir) / release_version / dataset_name
    out_dir.mkdir(parents=True, exist_ok=True)

    logger.info(
        f"🌍 Downloading Overture Maps data (Release: {release_version}) for Dataset: {dataset_name} ({bbox_str})"
    )

    for schema in schemas_to_run:
        if schema.startswith("transit_"):
            continue

        theme, feature_type = schema.split("_", 1)
        raw_file = out_dir / f"raw_{schema}_{dataset_name}.parquet"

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
    parser.add_argument("--dataset", type=str, help="Override dataset name (must be defined in INI as global.toi_X).")
    parser.add_argument("--all", action="store_true", help="Download ALL Overture schemas, ignoring INI configuration.")
    args = parser.parse_args()

    fetch_overture(args.dataset, args.all)