# tools/build_datalake.py

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.config.datalake_manifest_resolver import load_datalake_manifest
from tools.base_tool import BaseCLITool
from tools.mixins.build_datalake import (
    DatalakeCalendarMixin,
    DatalakeGtfsMixin,
    DatalakeOsmMixin,
    DatalakeStatusMixin,
)

logger = logging.getLogger(__name__)


class BuildDatalakeTool(
    DatalakeStatusMixin,
    DatalakeCalendarMixin,
    DatalakeGtfsMixin,
    DatalakeOsmMixin,
    BaseCLITool,
):
    """[GLOBAL-ARC-32] [REG-GEN-DAT-01] [TOOL-DEVEX-03] Monthly Bronze->Silver Data Lake compiler & status CLI."""

    def build_datalake(self, drop_id: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
        resolved_drop = (
            drop_id.strip()
            if (drop_id is not None and drop_id.strip())
            else str(self.config["global.active_datalake_drop"]).strip().strip('"').strip("'")
        )
        drops_dir = Path(str(self.config["global.datalake_drops_dir"]).strip().strip('"').strip("'"))
        base_dir = Path(str(self.config["global.datalake_base_dir"]).strip().strip('"').strip("'"))
        bbox = [float(x) for x in self.config["global.overture_datalake_bbox"]]
        drop_dir = drops_dir / resolved_drop
        out_dir = base_dir / resolved_drop

        validated = self.validate_drop_naming(drop_dir)
        prev_manifest = load_datalake_manifest(self.config, drop_override=resolved_drop)
        osm_res = self.compile_datalake_osm_pbf(
            self.config, validated["osm"], out_dir, bbox, prev_manifest=prev_manifest, force=force,
        )
        gtfs_res = self.normalize_datalake_gtfs(
            self.config, validated["gtfs"], out_dir, drop_date=resolved_drop, prev_manifest=prev_manifest, force=force,
        )
        cal_res = self.elect_common_reference_date(out_dir / "gtfs_normalized", self.config, drop_date=resolved_drop)

        excluded_sources = list(osm_res["excluded_osm"]) + list(gtfs_res["excluded_gtfs"])
        payload: Dict[str, Any] = {
            "schema_version": "datalake_v1",
            "drop_id": resolved_drop,
            "compiled_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "bbox": bbox,
            "elected_reference_date": cal_res["elected_reference_date"],
            "elected_slots": cal_res["elected_slots"],
            "candidate_dates": cal_res["candidate_dates"],
            "excluded_sources": excluded_sources,
            "pbf_inputs_sha256": osm_res["pbf_inputs_sha256"],
            "pbf_output_sha256": osm_res["pbf_output_sha256"],
            "gtfs_inputs_sha256": gtfs_res["gtfs_inputs_sha256"],
            "normalized_gtfs_sources": gtfs_res["normalized_gtfs_sources"],
            "stats": {
                "osm_status": osm_res["status"],
                "gtfs_status": gtfs_res["status"],
                "pbf_size_bytes": int(osm_res["pbf_size_bytes"]),
                "osm_included_count": len(osm_res["pbf_inputs_sha256"]),
                "gtfs_normalized_count": len(gtfs_res["normalized_gtfs_sources"]),
                "excluded_count": len(excluded_sources),
                "source_p90": cal_res["source_p90"],
                "alpha": cal_res["alpha"],
            },
        }
        manifest_path = self.write_datalake_manifest_and_symlink(out_dir, base_dir, payload)
        logger.info(
            f"[GLOBAL-ARC-32] Silver Data Lake '{resolved_drop}' ready: "
            f"date={cal_res['elected_reference_date']} slots={cal_res['elected_slots']} manifest={manifest_path.as_posix()}"
        )
        return payload

    def status_datalake(self, drop_id: Optional[str] = None) -> str:
        return self.render_datalake_status(self.config, drop_override=drop_id)

    def execute(
        self,
        build: bool = False,
        status: bool = False,
        drop: Optional[str] = None,
        force: bool = False,
    ) -> int:
        if not build and not status:
            raise ValueError("[GLOBAL-ARC-32] [TOOL-DEVEX-03] Either --build or --status is required.")
        if build:
            self.build_datalake(drop_id=drop, force=force)
        if status or build:
            print(self.status_datalake(drop_id=drop))
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="GEO-ETL Monthly Silver Data Lake Compiler & Status CLI")
    parser.add_argument("--build", action="store_true", help="Compile Bronze drop into Silver Data Lake")
    parser.add_argument("--status", action="store_true", help="Display compiled Silver Data Lake status")
    parser.add_argument("--drop", type=str, default=None, help="Drop identifier (YYYY-MM-DD, default active_datalake_drop)")
    parser.add_argument("--force", action="store_true", help="Force rebuild ignoring SHA256 idempotence cache")
    args = parser.parse_args(argv)
    return BuildDatalakeTool().execute(
        build=bool(args.build),
        status=bool(args.status),
        drop=args.drop,
        force=bool(args.force),
    )


if __name__ == "__main__":
    sys.exit(main())
