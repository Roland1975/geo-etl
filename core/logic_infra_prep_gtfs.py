# core/logic_infra_prep_gtfs.py

import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.infra_prep_gtfs import InfraPrepGtfsAuditMixin
from core.utils.config.datalake_manifest_resolver import load_datalake_manifest, resolve_active_datalake_dir
from core.utils.config.ssot_footprint_resolver import resolve_osm_bundle_pbfs
from core.utils.utils_execution import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile
from tools.build_transit_baseline import TransitBaselineTool

logger = logging.getLogger(__name__)


class InfraPrepGtfsProcessor(InfraPrepGtfsAuditMixin, BaseProcessor):
    """[REG-GEN-DAT-01], [REG-GTFS-01] & [GLOBAL-ARC-52] Isolated read-only GTFS extraction, spatial pruning & calendar patching."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def process_prep_gtfs(self, run_dir: Path, out_dir: Path) -> Dict[str, Any]:
        _, _, pbf_paths = resolve_osm_bundle_pbfs(self.config)
        missing_pbfs = [p.as_posix() for p in pbf_paths if not p.is_file()]
        gtfs_root_dir: Optional[Path] = (
            Path(str(self.config["global.gtfs_root_dir"]).strip().strip('"').strip("'"))
            if "global.gtfs_root_dir" in self.config
            else None
        )
        dl_dir = resolve_active_datalake_dir(self.config)
        has_silver_gtfs = (
            load_datalake_manifest(self.config) is not None
            and dl_dir is not None
            and (dl_dir / "gtfs_normalized").is_dir()
        )
        has_legacy_gtfs = gtfs_root_dir is not None and gtfs_root_dir.is_dir()
        gtfs_source_str = (
            (dl_dir / "gtfs_normalized").as_posix()
            if has_silver_gtfs and dl_dir is not None
            else (gtfs_root_dir.as_posix() if gtfs_root_dir is not None else str(self.config["global.datalake_base_dir"]))
        )
        if missing_pbfs or (not has_legacy_gtfs and not has_silver_gtfs):
            logger.error(
                f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Missing read-only Bronze/Silver prerequisite: "
                f"missing_pbfs={missing_pbfs}, gtfs_source={gtfs_source_str} (silver={has_silver_gtfs}, legacy={has_legacy_gtfs})"
            )
            raise FileNotFoundError(
                f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Missing read-only Bronze/Silver prerequisite: "
                f"missing_pbfs={missing_pbfs}, gtfs_source={gtfs_source_str}"
            )

        active_profile = resolve_active_gtfs_profile(self.config)
        profile_id = str(active_profile["profile_id"])
        ref_date = str(active_profile["transit_reference_date"])
        st_win = str(active_profile["stop_times_window"])
        resolved_ops = TransitBaselineTool.resolve_all_operator_sources(self.config, active_profile, conn=self.conn)
        fp_ops = [
            {
                "operator_name": o["operator_name"],
                "resolved_release_tag": o["resolved_release_tag"],
                "feed_sha256": o["feed_sha256"],
                "prune_polygon_scope": o["prune_polygon_scope"],
                "used_fallback": bool(o["used_fallback"]),
            }
            for o in resolved_ops
        ]
        gtfs_bundle_hash, _ = compute_gtfs_bundle_fingerprint(self.config, operators_resolved=fp_ops)
        patched_root = Path(str(self.config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'"))
        patched_dir = patched_root / gtfs_bundle_hash
        manifest_path = patched_dir / "gtfs_patched_manifest.json"
        force_repatch = bool(self.config["infra_prep_gtfs.force_repatch"])

        operators = [o["operator_name"] for o in resolved_ops]
        all_ops_present = all((patched_dir / o["folder_name"]).is_dir() for o in resolved_ops)

        if not force_repatch and manifest_path.is_file() and all_ops_present:
            logger.info(
                f"[REG-GEN-DAT-01] Skipping GTFS patching (idempotent cache hit: {patched_dir.as_posix()})."
            )
            status = "skipped_idempotent"
        else:
            patched_root.mkdir(parents=True, exist_ok=True)
            temp_root = Path(str(self.config["engine.temp_dir"]).strip().strip('"').strip("'"))
            stage_dir = temp_root / f"gtfs_patched_stage_{os.getpid()}"
            shutil.rmtree(stage_dir, ignore_errors=True)
            try:
                for op in resolved_ops:
                    op_parent = Path(str(op["source_path"])).parent
                    TransitBaselineTool._unzip_and_set_permissions(
                        op_parent, {op["operator_name"]: op["folder_name"]}, target_dir=stage_dir
                    )
                    op_dir = stage_dir / op["folder_name"]
                    trips_cnt = TransitBaselineTool._prune_and_patch_gtfs(
                        op_dir, self.conn, ref_date, self.config,
                        prune_wkt=str(op["prune_wkt"]), stop_times_window=st_win,
                    )
                    if trips_cnt <= 0:
                        raise RuntimeError(
                            f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Zero valid trips after pruning for operator '{op['operator_name']}'"
                        )
                if patched_dir.exists():
                    shutil.rmtree(patched_dir)
                shutil.move(stage_dir.as_posix(), patched_dir.as_posix())
                self.write_gtfs_patched_manifest_atomic(
                    patched_dir=patched_dir,
                    gtfs_bundle_hash=gtfs_bundle_hash,
                    profile_id=profile_id,
                    ref_date=ref_date,
                    stop_times_window=st_win,
                    source_dir=gtfs_source_str,
                    operators=operators,
                    operators_resolved=fp_ops,
                    producer_run_id=run_dir.name,
                )
            except Exception as exc:
                logger.error(f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] GTFS patching failed: {exc}")
                raise RuntimeError(f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] GTFS patching failed: {exc}") from exc
            finally:
                if stage_dir.exists():
                    shutil.rmtree(stage_dir, ignore_errors=True)
            status = "rebuilt"

        summary: Dict[str, Any] = {
            "status": status,
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "profile_id": profile_id,
            "transit_reference_date": ref_date,
            "stop_times_window": st_win,
            "source_dir": gtfs_source_str,
            "patched_dir": patched_dir.as_posix(),
            "operators": operators,
            "operators_resolved": fp_ops,
            "manifest_path": manifest_path.as_posix(),
        }
        if bool(self.config["infra_prep_gtfs.export_ascii_reports"]):
            self.generate_infra_prep_gtfs_report(out_dir, summary)
        return summary
