# core/logic_infra_prep_gtfs.py

import logging
import os
from pathlib import Path
import shutil
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.infra_prep_gtfs import InfraPrepGtfsAuditMixin
from tools.build_transit_baseline import TransitBaselineTool

logger = logging.getLogger(__name__)


class InfraPrepGtfsProcessor(InfraPrepGtfsAuditMixin, BaseProcessor):
    """[REG-GEN-DAT-01], [REG-GTFS-01] & [GLOBAL-ARC-52] Isolated read-only GTFS extraction, spatial pruning & calendar patching."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def process_prep_gtfs(self, run_dir: Path, out_dir: Path) -> Dict[str, Any]:
        osm_pbf_path = Path(str(self.config["global.valhalla_osm_pbf_path"]).strip().strip('"').strip("'"))
        raw_gtfs_dir = Path(str(self.config["global.gtfs_base_dir"]).strip().strip('"').strip("'"))
        if not osm_pbf_path.is_file() or not raw_gtfs_dir.is_dir():
            logger.error(
                f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Missing read-only Bronze prerequisite: "
                f"pbf={osm_pbf_path} (exists={osm_pbf_path.is_file()}), gtfs={raw_gtfs_dir} (exists={raw_gtfs_dir.is_dir()})"
            )
            raise FileNotFoundError(
                f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Missing read-only Bronze prerequisite: "
                f"pbf={osm_pbf_path}, gtfs={raw_gtfs_dir}"
            )

        gtfs_rel = str(self.config["global.gtfs_release"]).strip().strip('"').strip("'")
        ref_date = str(self.config["global.transit_reference_date"]).strip().strip('"').strip("'")
        patched_root = Path(str(self.config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'"))
        patched_dir = patched_root / f"{gtfs_rel}_{ref_date}"
        manifest_path = patched_dir / "gtfs_patched_manifest.json"
        force_repatch = bool(self.config["infra_prep_gtfs.force_repatch"])

        sources = [r for r in TransitBaselineTool.load_gtfs_sources_cfg(self.config) if r["enabled"] == "true"]
        folders = {r["operator_name"]: r["folder_name"] for r in sources}
        operators = sorted(folders.keys())
        all_ops_present = all((patched_dir / fn).is_dir() for fn in folders.values())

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
                TransitBaselineTool._unzip_and_set_permissions(raw_gtfs_dir, folders, target_dir=stage_dir)
                for folder_name in folders.values():
                    op_dir = stage_dir / folder_name
                    if op_dir.is_dir():
                        TransitBaselineTool._prune_and_patch_gtfs(op_dir, self.conn, ref_date, self.config)
                if patched_dir.exists():
                    shutil.rmtree(patched_dir)
                shutil.move(stage_dir.as_posix(), patched_dir.as_posix())
                self.write_gtfs_patched_manifest_atomic(
                    patched_dir=patched_dir,
                    gtfs_release=gtfs_rel,
                    ref_date=ref_date,
                    source_dir=raw_gtfs_dir.as_posix(),
                    operators=operators,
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
            "gtfs_release": gtfs_rel,
            "transit_reference_date": ref_date,
            "source_dir": raw_gtfs_dir.as_posix(),
            "patched_dir": patched_dir.as_posix(),
            "operators": operators,
            "manifest_path": manifest_path.as_posix(),
        }
        if bool(self.config["infra_prep_gtfs.export_ascii_reports"]):
            self.generate_infra_prep_gtfs_report(out_dir, summary)
        return summary
