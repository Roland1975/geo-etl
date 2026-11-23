# tools/build_transit_baseline.py

import argparse
import logging
from pathlib import Path
import sys
from typing import Any, Dict, Optional

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import CONFIG
from core.utils.utils_execution import prune_valhalla_cache
from tools.base_tool import BaseCLITool
from tools.mixins.build_transit_baseline import (
    GtfsExporterMixin,
    GtfsPrunerMixin,
    GtfsQueriesMixin,
)


class TransitBaselineTool(
    GtfsExporterMixin, GtfsQueriesMixin, GtfsPrunerMixin, BaseCLITool
):
    """[REG-GEN-DAT-01], [REG-GTFS-01], [REG-VAL-06] & [GLOBAL-ARC-31] OOP Multi-Operator GTFS Baseline Builder & Valhalla Multimodal Guard."""

    def execute(
        self,
        config_override: Optional[Dict[str, Any]] = None,
        check_valhalla: bool = False,
        check_prereqs_only: bool = False,
        prune_cache: bool = False,
        prune_all: bool = False,
    ) -> None:
        active_cfg = config_override if config_override is not None else self.config
        if prune_cache:
            res = prune_valhalla_cache(active_cfg, prune_all=prune_all)
            logging.getLogger(__name__).info(
                f"[REG-VAL-11] Pruned Valhalla cache (active={res['active_fingerprint']}): "
                f"kept={res['kept']} removed={res['removed']} freed_mb={res['freed_mb']}"
            )
        elif check_valhalla or check_prereqs_only:
            self.check_valhalla_multimodal_health(active_cfg, check_http=not check_prereqs_only)
        else:
            self.build_baseline(active_cfg)


_unzip_and_set_permissions = TransitBaselineTool._unzip_and_set_permissions
_prune_and_patch_gtfs = TransitBaselineTool._prune_and_patch_gtfs
_extract_gtfs_parquets = TransitBaselineTool._extract_gtfs_parquets
build_baseline = TransitBaselineTool.build_baseline
check_valhalla_multimodal_health = TransitBaselineTool.check_valhalla_multimodal_health
load_gtfs_sources_cfg = TransitBaselineTool.load_gtfs_sources_cfg
load_gtfs_route_types_cfg = TransitBaselineTool.load_gtfs_route_types_cfg

__all__ = [
    "TransitBaselineTool",
    "_unzip_and_set_permissions",
    "_prune_and_patch_gtfs",
    "_extract_gtfs_parquets",
    "build_baseline",
    "check_valhalla_multimodal_health",
    "load_gtfs_sources_cfg",
    "load_gtfs_route_types_cfg",
    "prune_valhalla_cache",
]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Build GTFS transit baseline, check Valhalla health, or prune Valhalla cache.")
    parser.add_argument("--check-valhalla", action="store_true", help="Verify OSM/GTFS prerequisites and live Valhalla multimodal probes.")
    parser.add_argument("--check-prereqs", action="store_true", help="Verify OSM PBF and GTFS folder prerequisites only.")
    parser.add_argument("--prune-valhalla-cache", action="store_true", help="Remove obsolete fingerprinted Valhalla Parquet cache directories.")
    parser.add_argument("--prune-all", action="store_true", help="Remove all Valhalla Parquet cache directories including the active fingerprint.")
    cli_args = parser.parse_args()
    TransitBaselineTool(config=CONFIG).execute(
        check_valhalla=bool(cli_args.check_valhalla),
        check_prereqs_only=bool(cli_args.check_prereqs),
        prune_cache=bool(cli_args.prune_valhalla_cache),
        prune_all=bool(cli_args.prune_all),
    )