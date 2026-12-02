# tools/discover_sources.py

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

sys.path.append(str(Path(__file__).resolve().parent.parent))
from core.utils.utils_stats import format_ascii_table
from tools.base_tool import BaseCLITool
from tools.mixins.discover_sources import (
    DropDiffManifestMixin,
    GtfsDiscoveryMixin,
    OsmGeofabrikDiscoveryMixin,
)

logger = logging.getLogger(__name__)


class DiscoverSourcesTool(
    DropDiffManifestMixin,
    OsmGeofabrikDiscoveryMixin,
    GtfsDiscoveryMixin,
    BaseCLITool,
):
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] Upstream GTFS & OSM Geofabrik discovery, drop diff & atomic manifest CLI."""

    def discover_sources(
        self,
        toi_override: Optional[str] = None,
        ref_drop: Optional[str] = None,
        target_drop: Optional[str] = None,
        overture_release: str = "latest",
        offline: bool = False,
        http_get: Optional[Any] = None,
        http_head: Optional[Any] = None,
    ) -> Dict[str, Any]:
        catalog = self.load_sources_catalog(self.config, root_dir=self.root_dir)
        toi_slug, target_bbox, active_countries = self.resolve_target_bbox_and_countries(
            self.config, toi_slug=toi_override,
        )
        drops_raw = str(self.config["global.infra_raw_drops_dir"]).strip().strip('"').strip("'")
        drops_dir = Path(drops_raw) if Path(drops_raw).is_absolute() else (self.root_dir / drops_raw)
        ref_drop_id = (
            ref_drop.strip()
            if (ref_drop is not None and ref_drop.strip())
            else str(self.config["global.active_infra_drop"]).strip().strip('"').strip("'")
        )
        now_utc = datetime.now(timezone.utc)
        target_drop_id = (
            target_drop.strip()
            if (target_drop is not None and target_drop.strip())
            else now_utc.strftime("%Y-%m-%d")
        )
        ref_drop_dir = drops_dir / ref_drop_id
        target_drop_dir = drops_dir / target_drop_id

        local_inv = self.scan_reference_drop_inventory(ref_drop_dir, compute_md5=False)
        raw_osm, osm_excluded = self.discover_osm_geofabrik_sources(
            catalog, target_bbox, offline=offline, http_get=http_get, http_head=http_head,
        )
        raw_gtfs = self.discover_gtfs_sources(
            catalog, active_countries, offline=offline, http_get=http_get, http_head=http_head,
        )
        osm_diff, osm_missing = self.compute_source_diff_status(raw_osm, local_inv["osm"], kind="osm", offline=offline)
        gtfs_diff, gtfs_missing = self.compute_source_diff_status(raw_gtfs, local_inv["gtfs"], kind="gtfs", offline=offline)
        all_sources = [*osm_diff, *gtfs_diff]
        all_missing = [*osm_missing, *gtfs_missing]

        summary: Dict[str, Any] = {
            "osm_total": len(osm_diff),
            "gtfs_total": len(gtfs_diff),
            "unchanged": sum(1 for r in all_sources if r["diff_status"] == "UNCHANGED"),
            "update_available": sum(1 for r in all_sources if r["diff_status"] == "UPDATE_AVAILABLE"),
            "new": sum(1 for r in all_sources if r["diff_status"] == "NEW"),
            "missing_in_catalog": len(all_missing),
            "unreachable_source": sum(1 for r in all_sources if r["diff_status"] == "UNREACHABLE_SOURCE"),
            "offline_skipped": sum(1 for r in all_sources if r["diff_status"] == "OFFLINE_SKIPPED"),
            "overture_verdict": "OFFLINE_SKIPPED" if offline else "PENDING_SUBLOT_2",
        }
        payload: Dict[str, Any] = {
            "schema_version": "sources_discovery_v1",
            "generated_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mode": "offline" if offline else "online",
            "toi_slug": toi_slug,
            "active_countries": active_countries,
            "target_bbox": target_bbox,
            "reference_drop_id": ref_drop_id,
            "target_drop_id": target_drop_id,
            "catalog_path": str(self.config["global.sources_catalog_yaml"]).strip().strip('"').strip("'"),
            "summary": summary,
            "osm_sources": osm_diff,
            "osm_excluded_out_of_bbox": osm_excluded,
            "gtfs_sources": gtfs_diff,
            "missing_in_catalog_local_files": all_missing,
            "overture_preflight": {
                "target_release": overture_release,
                "verdict": summary["overture_verdict"],
                "note": "Remote Overture STAC/Arrow pre-flight check is scheduled in Sub-lot 2.",
            },
        }
        manifest_path = self.write_discovery_manifest_atomic(target_drop_dir, payload)
        checklist_path = self.render_discovery_checklist_md(target_drop_dir, payload)
        payload["manifest_path"] = manifest_path.as_posix()
        payload["checklist_path"] = checklist_path.as_posix()
        logger.info(
            f"[TOOL-DEVEX-10] Sources discovery completed ({payload['mode']}): "
            f"osm={summary['osm_total']} gtfs={summary['gtfs_total']} manifest={manifest_path.as_posix()}"
        )
        return payload

    def execute(
        self,
        discover: bool = False,
        toi: Optional[str] = None,
        drop: Optional[str] = None,
        target_drop: Optional[str] = None,
        overture_release: str = "latest",
        offline: bool = False,
    ) -> int:
        if not discover:
            raise ValueError("[TOOL-DEVEX-10] [GLOBAL-ARC-32] The --discover flag is required.")
        res = self.discover_sources(
            toi_override=toi,
            ref_drop=drop,
            target_drop=target_drop,
            overture_release=overture_release,
            offline=offline,
        )
        rows: List[Tuple[str, ...]] = []
        for kind, items in (("OSM", res["osm_sources"]), ("GTFS", res["gtfs_sources"])):
            for it in items:
                sz = f"{it['remote_size_bytes'] / (1024 * 1024):.1f} MB" if it["remote_size_bytes"] is not None else "-"
                rows.append((kind, str(it["source_key"]), str(it["country_iso2"]), str(it["diff_status"]), sz, str(it["target_rel_path"])))
        print(format_ascii_table(("Kind", "Source Key", "Country", "Diff Status", "Size", "Target Path"), rows))
        print(f"Manifest : {res['manifest_path']}")
        print(f"Checklist: {res['checklist_path']}")
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="GEO-ETL Upstream Sources Discovery & Drop Diff CLI")
    parser.add_argument("--discover", action="store_true", help="Discover upstream GTFS and OSM Geofabrik sources")
    parser.add_argument("--toi", type=str, default=None, help="Target TOI slug (default: benelux_fr_de)")
    parser.add_argument("--drop", type=str, default=None, help="Reference drop identifier YYYY-MM-DD (default: active_infra_drop)")
    parser.add_argument("--target-drop", type=str, default=None, help="Target drop identifier YYYY-MM-DD (default: today UTC)")
    parser.add_argument("--overture-release", type=str, default="latest", help="Target Overture release tag (default: latest)")
    parser.add_argument("--offline", action="store_true", help="Offline mode (0 HTTP calls, local inventory + catalog check only)")
    args = parser.parse_args(argv)
    return DiscoverSourcesTool().execute(
        discover=bool(args.discover),
        toi=args.toi,
        drop=args.drop,
        target_drop=args.target_drop,
        overture_release=str(args.overture_release),
        offline=bool(args.offline),
    )


if __name__ == "__main__":
    sys.exit(main())
