# tools/build_transit_baseline.py
# VERSION ID: 12

import logging
from pathlib import Path
import sys
from typing import Any, Dict, Optional

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import CONFIG
from tools.base_tool import BaseCLITool
from tools.mixins.build_transit_baseline import (
    GtfsExporterMixin,
    GtfsPrunerMixin,
    GtfsQueriesMixin,
)


class TransitBaselineTool(
    GtfsExporterMixin, GtfsQueriesMixin, GtfsPrunerMixin, BaseCLITool
):
    """[REG-GEN-DAT-01], [REG-GTFS-01] & [GLOBAL-ARC-31] OOP Multi-Operator GTFS Baseline Builder."""

    def execute(self, config_override: Optional[Dict[str, Any]] = None) -> None:
        active_cfg = config_override if config_override is not None else self.config
        self.build_baseline(active_cfg)


_unzip_and_set_permissions = TransitBaselineTool._unzip_and_set_permissions
_prune_and_patch_gtfs = TransitBaselineTool._prune_and_patch_gtfs
_extract_gtfs_parquets = TransitBaselineTool._extract_gtfs_parquets
build_baseline = TransitBaselineTool.build_baseline

__all__ = [
    "TransitBaselineTool",
    "_unzip_and_set_permissions",
    "_prune_and_patch_gtfs",
    "_extract_gtfs_parquets",
    "build_baseline",
]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    build_baseline(CONFIG)