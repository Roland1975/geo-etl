# tools/mixins/build_transit_baseline/mixin_gtfs_pruner.py

from pathlib import Path
from typing import Any, Dict, Optional
import duckdb

from core.mixins.infra_prep_gtfs.mixin_infra_prep_gtfs_audit import InfraPrepGtfsAuditMixin


class GtfsPrunerMixin:
    """[REG-GEN-DAT-01] Compatibility facade delegating GTFS extraction and pruning to InfraPrepGtfsAuditMixin."""

    @staticmethod
    def _unzip_and_set_permissions(
        base_dir: Path,
        folders: Dict[str, str],
        target_dir: Optional[Path] = None,
    ) -> Path:
        return InfraPrepGtfsAuditMixin._unzip_and_set_permissions(base_dir, folders, target_dir=target_dir)

    @staticmethod
    def _prune_and_patch_gtfs(
        op_dir: Path,
        conn: duckdb.DuckDBPyConnection,
        ref_date_str: str,
        config: Dict[str, Any],
        out_dir: Optional[Path] = None,
        prune_wkt: Optional[str] = None,
        stop_times_window: Optional[str] = None,
    ) -> int:
        return InfraPrepGtfsAuditMixin._prune_and_patch_gtfs(
            op_dir,
            conn,
            ref_date_str,
            config,
            out_dir=out_dir,
            prune_wkt=prune_wkt,
            stop_times_window=stop_times_window,
        )
