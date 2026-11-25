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
    GtfsCatalogMixin,
    GtfsExporterMixin,
    GtfsPrunerMixin,
    GtfsQueriesMixin,
    InfraLifecycleMixin,
)

logger = logging.getLogger(__name__)


class TransitBaselineTool(
    InfraLifecycleMixin,
    GtfsCatalogMixin,
    GtfsExporterMixin,
    GtfsQueriesMixin,
    GtfsPrunerMixin,
    BaseCLITool,
):
    """[REG-GEN-DAT-01], [REG-GTFS-01], [REG-VAL-06], [REG-VAL-11], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] GTFS Baseline Builder & Infra Lifecycle CLI."""

    def execute(
        self,
        config_override: Optional[Dict[str, Any]] = None,
        check_valhalla: bool = False,
        check_prereqs_only: bool = False,
        prune_cache: bool = False,
        prune_all: bool = False,
        infra_status: bool = False,
        infra_check: bool = False,
        infra_promote: Optional[str] = None,
        infra_rollback: Optional[str] = None,
    ) -> None:
        active_cfg = config_override if config_override is not None else self.config
        if infra_promote is not None:
            res = self.promote_infra_profile(active_cfg, infra_promote)
            logger.info(
                f"[REG-VAL-11] [GLOBAL-ARC-52] Infra promoted: profile={res['profile_id']} "
                f"rev={res['revision_id']} docker_recreated={res['docker_recreated']}"
            )
        elif infra_rollback is not None:
            res = self.rollback_infra_revision(active_cfg, revision_id=(infra_rollback or None))
            logger.info(
                f"[REG-VAL-11] [GLOBAL-ARC-52] Infra rolled back to {res['rolled_back_to_revision']} "
                f"(new_rev={res['revision_id']}, docker_recreated={res['docker_recreated']})"
            )
        elif infra_status:
            self.render_infra_status(active_cfg)
        elif infra_check:
            self.run_infra_check(active_cfg)
        elif prune_cache:
            res = prune_valhalla_cache(active_cfg, prune_all=prune_all)
            logger.info(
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
    parser = argparse.ArgumentParser(description="Build GTFS transit baseline, check/promote/rollback Infra, or prune cache.")
    parser.add_argument("--check-valhalla", action="store_true", help="Verify OSM/GTFS prerequisites and live Valhalla multimodal probes.")
    parser.add_argument("--check-prereqs", action="store_true", help="Verify OSM PBF and GTFS folder prerequisites only.")
    parser.add_argument("--prune-valhalla-cache", action="store_true", help="Remove obsolete fingerprinted Valhalla Parquet cache directories.")
    parser.add_argument("--prune-all", action="store_true", help="Remove all Valhalla Parquet cache directories including the active fingerprint.")
    parser.add_argument("--infra-status", action="store_true", help="Display infra_v3 manifest, symlink, revisions, Parquet volumes and Valhalla health.")
    parser.add_argument("--infra-check", action="store_true", help="Fail-Fast verification of infra_v3 manifests, active symlink and live Valhalla probes.")
    parser.add_argument("--infra-promote", type=str, default=None, help="Promote a compiled infra_v3 profile_id or REV_* revision atomically.")
    parser.add_argument("--infra-rollback", nargs="?", const="", default=None, help="Rollback active INFRA pointer to previous_revision_id or explicit REV_*.")
    cli_args = parser.parse_args()
    TransitBaselineTool(config=CONFIG).execute(
        check_valhalla=bool(cli_args.check_valhalla),
        check_prereqs_only=bool(cli_args.check_prereqs),
        prune_cache=bool(cli_args.prune_valhalla_cache),
        prune_all=bool(cli_args.prune_all),
        infra_status=bool(cli_args.infra_status),
        infra_check=bool(cli_args.infra_check),
        infra_promote=cli_args.infra_promote,
        infra_rollback=cli_args.infra_rollback,
    )
