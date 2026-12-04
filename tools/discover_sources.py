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
    DropDiffManifestMixin, GtfsDiscoveryMixin, OsmGeofabrikDiscoveryMixin,
    OverturePreflightSchemaMixin, SourcesFetchMixin,
)

logger = logging.getLogger(__name__)


class DiscoverSourcesTool(
    SourcesFetchMixin, OverturePreflightSchemaMixin, DropDiffManifestMixin,
    OsmGeofabrikDiscoveryMixin, GtfsDiscoveryMixin, BaseCLITool,
):
    """[TOOL-DEVEX-10] [GLOBAL-ARC-32] [REG-DL-03] Upstream GTFS, OSM Geofabrik, Overture pre-flight & atomic fetch CLI."""

    def discover_sources(
        self, toi_override: Optional[str] = None, ref_drop: Optional[str] = None, target_drop: Optional[str] = None,
        overture_release: str = "latest", overture_dataset: str = "brussels", overture_baseline: str = "active",
        offline: bool = False, skip_overture: bool = False, http_get: Optional[Any] = None, http_head: Optional[Any] = None,
        stac_releases_fn: Optional[Any] = None, stac_files_fn: Optional[Any] = None, remote_schema_fn: Optional[Any] = None,
    ) -> Dict[str, Any]:
        catalog = self.load_sources_catalog(self.config, root_dir=self.root_dir)
        toi_slug, target_bbox, active_countries = self.resolve_target_bbox_and_countries(self.config, toi_slug=toi_override)
        drops_raw = str(self.config["global.infra_raw_drops_dir"]).strip().strip('"').strip("'")
        drops_dir = Path(drops_raw) if Path(drops_raw).is_absolute() else (self.root_dir / drops_raw)
        self.assert_drops_dir_writable(drops_dir)
        ref_drop_id = ref_drop.strip() if (ref_drop is not None and ref_drop.strip()) else str(self.config["global.active_infra_drop"]).strip().strip('"').strip("'")
        now_utc = datetime.now(timezone.utc)
        target_drop_id = target_drop.strip() if (target_drop is not None and target_drop.strip()) else now_utc.strftime("%Y-%m-%d")
        ref_drop_dir, target_drop_dir = drops_dir / ref_drop_id, drops_dir / target_drop_id

        local_inv = self.scan_reference_drop_inventory(ref_drop_dir, compute_md5=False)
        raw_osm, osm_excluded = self.discover_osm_geofabrik_sources(
            catalog, target_bbox, offline=offline, http_get=http_get, http_head=http_head, active_countries=active_countries,
        )
        raw_gtfs = self.discover_gtfs_sources(
            catalog, active_countries, offline=offline, http_get=http_get, http_head=http_head,
        )
        osm_diff, osm_missing = self.compute_source_diff_status(raw_osm, local_inv["osm"], kind="osm", offline=offline)
        gtfs_diff, gtfs_missing = self.compute_source_diff_status(raw_gtfs, local_inv["gtfs"], kind="gtfs", offline=offline)
        all_sources, all_missing = [*osm_diff, *gtfs_diff], [*osm_missing, *gtfs_missing]

        if not offline and not skip_overture:
            ov_out = target_drop_dir / "overture" / "overture_preflight_schema_report.json"
            ov_rep = self.run_overture_preflight_schema_check(
                self.config, catalog, release_spec=overture_release, dataset=overture_dataset,
                baseline=overture_baseline, output_report_path=ov_out,
                stac_releases_fn=stac_releases_fn, stac_files_fn=stac_files_fn, remote_schema_fn=remote_schema_fn,
            )
            ov_block: Dict[str, Any] = {
                "baseline_release": ov_rep["baseline_release"], "target_release": ov_rep["target_release"],
                "dataset": ov_rep["dataset"], "verdict": ov_rep["verdict"],
                "report_rel_path": "overture/overture_preflight_schema_report.json",
                "critical_breaking_count": ov_rep["critical_breaking_count"], "warn_count": ov_rep["warn_count"],
                "note": f"Remote STAC+Arrow pre-flight completed ({ov_rep['verdict']}).",
            }
        else:
            ov_v = "OFFLINE_SKIPPED" if offline else "SKIPPED"
            ov_block = {
                "baseline_release": None, "target_release": overture_release, "dataset": overture_dataset,
                "verdict": ov_v, "report_rel_path": None, "critical_breaking_count": 0, "warn_count": 0,
                "note": "Overture pre-flight skipped (offline mode)." if offline else "Overture pre-flight skipped by caller.",
            }

        summary: Dict[str, Any] = {
            "osm_total": len(osm_diff), "gtfs_total": len(gtfs_diff),
            "unchanged": sum(1 for r in all_sources if r["diff_status"] == "UNCHANGED"),
            "update_available": sum(1 for r in all_sources if r["diff_status"] == "UPDATE_AVAILABLE"),
            "new": sum(1 for r in all_sources if r["diff_status"] == "NEW"),
            "missing_in_catalog": len(all_missing),
            "unreachable_source": sum(1 for r in all_sources if r["diff_status"] == "UNREACHABLE_SOURCE"),
            "offline_skipped": sum(1 for r in all_sources if r["diff_status"] == "OFFLINE_SKIPPED"),
            "overture_verdict": ov_block["verdict"],
        }
        payload: Dict[str, Any] = {
            "schema_version": "sources_discovery_v1", "generated_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mode": "offline" if offline else "online", "toi_slug": toi_slug, "active_countries": active_countries,
            "target_bbox": target_bbox, "reference_drop_id": ref_drop_id, "target_drop_id": target_drop_id,
            "catalog_path": str(self.config["global.sources_catalog_yaml"]).strip().strip('"').strip("'"),
            "summary": summary, "osm_sources": osm_diff, "osm_excluded_out_of_bbox": osm_excluded,
            "gtfs_sources": gtfs_diff, "missing_in_catalog_local_files": all_missing, "overture_preflight": ov_block,
        }
        manifest_path = self.write_discovery_manifest_atomic(target_drop_dir, payload)
        checklist_path = self.render_discovery_checklist_md(target_drop_dir, payload)
        payload["manifest_path"], payload["checklist_path"] = manifest_path.as_posix(), checklist_path.as_posix()
        logger.info(f"[TOOL-DEVEX-10] Sources discovery completed ({payload['mode']}): osm={summary['osm_total']} gtfs={summary['gtfs_total']} ov={ov_block['verdict']}")
        return payload

    def execute(
        self, discover: bool = False, fetch: bool = False, overture_schema_check: bool = False,
        toi: Optional[str] = None, drop: Optional[str] = None, target_drop: Optional[str] = None,
        overture_release: str = "latest", release: str = "latest", dataset: str = "brussels",
        baseline: str = "active", report_out: Optional[str] = None, offline: bool = False,
        only: Optional[str] = None, keys: Optional[str] = None, force: bool = False, dry_run: bool = False,
    ) -> int:
        if overture_schema_check:
            catalog = self.load_sources_catalog(self.config, root_dir=self.root_dir)
            out_p = Path(report_out) if (report_out is not None and report_out.strip()) else None
            ov = self.run_overture_preflight_schema_check(
                self.config, catalog, release_spec=release, dataset=dataset, baseline=baseline, output_report_path=out_p,
            )
            ov_rows: List[Tuple[str, ...]] = [
                (
                    str(s["schema_key"]), str(s["role"]), str(s["tile_count"]), str(s["status"]),
                    str(len(s["added_columns"])), str(len(s["removed_columns"])), str(len(s["type_changed_columns"])),
                    str(s["remote_schema_hash"])[:12] if s["remote_schema_hash"] else "-",
                )
                for s in ov["schemas"]
            ]
            print(format_ascii_table(("Schema", "Role", "Tiles", "Status", "Added", "Removed", "TypeChg", "Hash_12"), ov_rows))
            print(f"Release  : {ov['target_release']} (baseline={ov['baseline_release']}, dataset={ov['dataset']})")
            print(f"Verdict  : {ov['verdict']} (breaking={ov['critical_breaking_count']}, warn={ov['warn_count']}, exit={ov['exit_code']})")
            if "report_path" in ov:
                print(f"Report   : {ov['report_path']}")
            return int(ov["exit_code"])
        if fetch:
            eff_drop = target_drop if (target_drop is not None and target_drop.strip()) else drop
            fres = self.fetch_sources_from_manifest(
                self.config, self.root_dir, target_drop=eff_drop, only=only, keys=keys, force=force, dry_run=dry_run,
            )
            f_rows: List[Tuple[str, ...]] = [
                (
                    str(r["kind"]).upper(), str(r["source_key"]), str(r["origin_diff_status"]), str(r["diff_status"]),
                    str(r["action"]), f"{r['size_bytes'] / (1024 * 1024):.1f} MB" if int(r["size_bytes"]) > 0 else "-",
                    str(r["target_rel_path"]),
                )
                for r in fres["results"]
            ]
            print(f"\n=== SOURCES FETCH ({fres['target_drop_id']}, dry_run={fres['dry_run']}) ===")
            print(format_ascii_table(("Kind", "Source Key", "Origin", "Status", "Action", "Size", "Target Path"), f_rows) if f_rows else "(none)")
            print(f"\nManifest : {fres['manifest_path']}\nChecklist: {fres['checklist_path']}\nChecksums: {fres['checksums_md5_path'] or '-'}")
            return 0
        if not discover:
            raise ValueError("[TOOL-DEVEX-10] [GLOBAL-ARC-32] One of --discover, --fetch, or --overture-schema-check is required.")
        res = self.discover_sources(
            toi_override=toi, ref_drop=drop, target_drop=target_drop,
            overture_release=overture_release, overture_dataset=dataset, overture_baseline=baseline, offline=offline,
        )
        for title, items in (("OSM PBF", res["osm_sources"]), ("GTFS", res["gtfs_sources"])):
            print(f"\n=== {title} ({len(items)}) ===")
            if not items:
                print("(none)")
                continue
            rows: List[Tuple[str, ...]] = [
                (
                    str(it["source_key"]), str(it["country_iso2"]), str(it["diff_status"]),
                    f"{it['remote_size_bytes'] / (1024 * 1024):.1f} MB" if it["remote_size_bytes"] is not None else "-",
                    str(it["target_rel_path"]), str(it["upstream_url"] or "-"),
                )
                for it in items
            ]
            print(format_ascii_table(("Source Key", "Country", "Diff Status", "Size", "Target Path", "Upstream URL"), rows))
        print(f"\nManifest : {res['manifest_path']}\nChecklist: {res['checklist_path']}")
        return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="GEO-ETL Upstream Sources Discovery, Atomic Fetch & Overture Pre-Flight CLI")
    parser.add_argument("--discover", action="store_true", help="Discover upstream GTFS, OSM Geofabrik & Overture sources")
    parser.add_argument("--fetch", action="store_true", help="Atomically fetch OSM & GTFS sources from discovery_manifest.json")
    parser.add_argument("--overture-schema-check", action="store_true", help="Run remote Overture STAC + O(1) Arrow schema pre-flight")
    parser.add_argument("--toi", type=str, default=None, help="Target TOI slug (default: benelux_fr_de)")
    parser.add_argument("--drop", type=str, default=None, help="Reference drop YYYY-MM-DD (or target drop fallback for --fetch)")
    parser.add_argument("--target-drop", type=str, default=None, help="Target drop YYYY-MM-DD (default: today UTC or latest drop for --fetch)")
    parser.add_argument("--overture-release", type=str, default="latest", help="Target Overture release tag for --discover (default: latest)")
    parser.add_argument("--release", type=str, default="latest", help="Target Overture release tag for --overture-schema-check (default: latest)")
    parser.add_argument("--dataset", type=str, default="brussels", help="Reference Overture dataset for BBOX and baseline diff (default: brussels)")
    parser.add_argument("--baseline", type=str, default="active", help="Baseline Overture release or 'active' (default: active)")
    parser.add_argument("--report-out", type=str, default=None, help="Optional JSON output path for --overture-schema-check")
    parser.add_argument("--offline", action="store_true", help="Offline mode (0 HTTP/S3 calls, local inventory + catalog check only)")
    parser.add_argument("--only", type=str, default=None, help="Filter --fetch by kind: 'osm' or 'gtfs'")
    parser.add_argument("--keys", type=str, default=None, help="Comma-separated source_key filter for --fetch")
    parser.add_argument("--force", action="store_true", help="Force re-fetch even if ALREADY_FETCHED")
    parser.add_argument("--dry-run", action="store_true", help="Preview --fetch actions without writing files or making HTTP downloads")
    args = parser.parse_args(argv)
    return DiscoverSourcesTool().execute(
        discover=bool(args.discover), fetch=bool(args.fetch), overture_schema_check=bool(args.overture_schema_check),
        toi=args.toi, drop=args.drop, target_drop=args.target_drop, overture_release=str(args.overture_release),
        release=str(args.release), dataset=str(args.dataset), baseline=str(args.baseline),
        report_out=args.report_out, offline=bool(args.offline),
        only=args.only, keys=args.keys, force=bool(args.force), dry_run=bool(args.dry_run),
    )


if __name__ == "__main__":
    sys.exit(main())
