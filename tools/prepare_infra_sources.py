# tools/prepare_infra_sources.py

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.engine import get_duckdb_connection
from core.logic_infra_audit_drop import InfraAuditDropProcessor
from core.utils.config.infra_prepared_resolver import load_infra_prepared_manifest
from tools.base_tool import BaseCLITool
from tools.mixins.prepare_infra_sources import (
    InfraConfigSyncMixin,
    InfraSourcesCalendarMixin,
    InfraSourcesGtfsMixin,
    InfraSourcesOsmMixin,
    InfraSourcesStatusMixin,
)

logger = logging.getLogger(__name__)


class PrepareInfraSourcesTool(
    InfraConfigSyncMixin,
    InfraSourcesStatusMixin,
    InfraSourcesCalendarMixin,
    InfraSourcesGtfsMixin,
    InfraSourcesOsmMixin,
    BaseCLITool,
):
    """[GLOBAL-ARC-32] [REG-GEN-DAT-01] [TOOL-DEVEX-03] Monthly raw->infra prepared sources compiler & status CLI."""

    def prepare_sources(self, drop_id: Optional[str] = None, force: bool = False, sync_configs: bool = True) -> Dict[str, Any]:
        drops_dir = Path(str(self.config["global.infra_raw_drops_dir"]).strip().strip('"').strip("'"))
        resolved_drop = self.resolve_latest_raw_drop_id(drops_dir, drop_override=drop_id, rule_tag="[GLOBAL-ARC-32]")
        base_dir = Path(str(self.config["global.infra_prepared_dir"]).strip().strip('"').strip("'"))
        bbox = [float(x) for x in self.config["global.overture_datalake_bbox"]]
        drop_dir = drops_dir / resolved_drop
        out_dir = base_dir / resolved_drop

        validated = self.validate_drop_naming(drop_dir)
        prev_manifest = load_infra_prepared_manifest(self.config, drop_override=resolved_drop)
        osm_res = self.compile_infra_osm_pbf(
            self.config, validated["osm"], out_dir, bbox, prev_manifest=prev_manifest, force=force,
        )
        gtfs_res = self.normalize_infra_gtfs(
            self.config, validated["gtfs"], out_dir, drop_date=resolved_drop, prev_manifest=prev_manifest, force=force,
        )
        cal_res = self.elect_common_reference_date(out_dir / "gtfs_normalized", self.config, drop_date=resolved_drop)

        excluded_sources = list(osm_res["excluded_osm"]) + list(gtfs_res["excluded_gtfs"])
        payload: Dict[str, Any] = {
            "schema_version": "infra_prepared_v1",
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
        if sync_configs:
            payload["synced_configs"] = self.sync_infra_configs_from_manifest(
                self.root_dir, self.config, payload, allow_missing_config_tree=True,
            )
        else:
            payload["synced_configs"] = {"status": "skipped_disabled", "files": []}
        manifest_path = self.write_infra_prepared_manifest_and_symlink(out_dir, base_dir, payload)
        logger.info(
            f"[GLOBAL-ARC-32] Infra prepared sources '{resolved_drop}' ready: "
            f"date={cal_res['elected_reference_date']} slots={cal_res['elected_slots']} manifest={manifest_path.as_posix()}"
        )
        return payload

    def status_sources(self, drop_id: Optional[str] = None) -> str:
        return self.render_infra_prepared_status(self.config, drop_override=drop_id)

    def audit_sources(self, drop_id: Optional[str] = None, profile_id: Optional[str] = None) -> Dict[str, Any]:
        drops_dir = Path(str(self.config["global.infra_raw_drops_dir"]).strip().strip('"').strip("'"))
        resolved_drop = self.resolve_latest_raw_drop_id(drops_dir, drop_override=drop_id, rule_tag="[GLOBAL-ARC-32]")
        cli_cfg: Dict[str, Any] = dict(self.config)
        cli_cfg["engine.mode"] = "memory"
        with get_duckdb_connection(cli_cfg, context_id="infra_audit_drop_cli") as conn:
            return InfraAuditDropProcessor(conn, config=cli_cfg).run_audit_drop(
                drop_override=resolved_drop,
                profile_override=profile_id,
            )

    def execute(
        self,
        build: bool = False,
        status: bool = False,
        audit: bool = False,
        drop: Optional[str] = None,
        profile: Optional[str] = None,
        force: bool = False,
        sync_configs: bool = True,
    ) -> int:
        if not build and not status and not audit:
            raise ValueError("[GLOBAL-ARC-32] [TOOL-DEVEX-03] Either --build, --status or --audit is required.")
        if audit:
            res = self.audit_sources(drop_id=drop, profile_id=profile)
            print(res["report_text"])
            if res["fail_count"] > 0 and bool(self.config["infra_audit_drop.fail_on_audit_error"]):
                return 1
        effective_drop: Optional[str] = drop
        if build:
            prep_res = self.prepare_sources(drop_id=drop, force=force, sync_configs=sync_configs)
            effective_drop = str(prep_res["drop_id"])
        if status or build:
            print(self.status_sources(drop_id=effective_drop))
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="GEO-ETL Monthly Infra Prepared Sources Compiler & Status CLI")
    parser.add_argument("--build", action="store_true", help="Compile raw drop into data/infra/prepared/")
    parser.add_argument("--status", action="store_true", help="Display compiled infra prepared sources status")
    parser.add_argument("--audit", action="store_true", help="Run read-only pre-flight audit of raw monthly drop")
    parser.add_argument(
        "--drop",
        type=str,
        default=None,
        help="Drop identifier (YYYY-MM-DD, default: latest raw drop for --build/--audit, active prepared for --status)",
    )
    parser.add_argument("--profile", type=str, default=None, help="Optional GTFS profile_id filter for --audit")
    parser.add_argument("--force", action="store_true", help="Force rebuild ignoring SHA256 idempotence cache")
    parser.add_argument("--no-sync-configs", action="store_true", help="Skip atomic synchronization of the 4 INFRA config files")
    args = parser.parse_args(argv)
    return PrepareInfraSourcesTool().execute(
        build=bool(args.build),
        status=bool(args.status),
        audit=bool(args.audit),
        drop=args.drop,
        profile=args.profile,
        force=bool(args.force),
        sync_configs=not bool(args.no_sync_configs),
    )


if __name__ == "__main__":
    sys.exit(main())
