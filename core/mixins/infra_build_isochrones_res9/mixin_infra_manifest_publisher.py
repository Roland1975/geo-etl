# core/mixins/infra_build_isochrones_res9/mixin_infra_manifest_publisher.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.utils.execution.exec_gtfs_profiles import compute_gtfs_bundle_fingerprint, resolve_active_gtfs_profile
from core.utils.execution.exec_infra_locks import infra_swap_lock, resolve_infra_swap_lock_path
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class InfraManifestPublisherMixin:
    """[REG-VAL-11], [REG-VAL-12] & [GLOBAL-ARC-52] Atomic infra_v3 infra_manifest.json publisher and ASCII reporter."""

    @staticmethod
    def publish_infra_manifest_atomic(
        config: Dict[str, Any],
        graph_hash: str,
        toi_name: str,
        run_id: str,
    ) -> Path:
        manifest_path = Path(str(config["global.infra_manifest_path"]).strip().strip('"').strip("'"))
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tiles_hash = str(graph_hash).strip()
        active_profile = resolve_active_gtfs_profile(config)
        profile_id = str(active_profile["profile_id"])
        ref_date = str(active_profile["transit_reference_date"])
        ref_time = str(active_profile["transit_reference_time"])
        gtfs_bundle_hash, _ = compute_gtfs_bundle_fingerprint(config)
        osm_rel = str(config["global.osm_release"]).strip().strip('"').strip("'")
        gtfs_rel = str(config["global.gtfs_release"]).strip().strip('"').strip("'")
        gtfs_patched_base = Path(str(config["global.gtfs_patched_base_dir"]).strip().strip('"').strip("'"))
        transit_base = Path(str(config["global.transit_baseline_dir"]).strip().strip('"').strip("'"))
        tiles_base = Path(str(config["global.valhalla_tiles_base_dir"]).strip().strip('"').strip("'"))
        cache_base = Path(str(config["global.valhalla_cache_dir"]).strip().strip('"').strip("'"))

        lock_path = resolve_infra_swap_lock_path(config)
        with infra_swap_lock(lock_path, exclusive=True):
            legacy_fp: Optional[str] = None
            previous_revision_id: Optional[str] = None
            tois_set = {toi_name}
            if manifest_path.is_file():
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    prev_rev = existing.get("revision_id")
                    if isinstance(prev_rev, str) and prev_rev.strip():
                        previous_revision_id = prev_rev.strip()
                    same_tiles = existing.get("tiles_hash") == tiles_hash or existing.get("graph_hash") == tiles_hash
                    if same_tiles and isinstance(existing.get("legacy_fingerprint"), str) and existing["legacy_fingerprint"]:
                        legacy_fp = existing["legacy_fingerprint"]
                    if same_tiles and existing.get("active_gtfs_profile") == profile_id:
                        prev_tois = existing.get("isochrones_coverage_tois")
                        if isinstance(prev_tois, list):
                            for t in prev_tois:
                                if isinstance(t, str) and t.strip():
                                    tois_set.add(t.strip())

            now_utc = datetime.now(timezone.utc)
            revisions_dir = manifest_path.parent / "revisions"
            profiles_dir = manifest_path.parent / "profiles"
            revisions_dir.mkdir(parents=True, exist_ok=True)
            profiles_dir.mkdir(parents=True, exist_ok=True)
            base_rev = f"REV_{now_utc.strftime('%Y%m%dT%H%M%S')}_{profile_id}_{tiles_hash}"
            revision_id = base_rev
            rev_seq = 1
            while (revisions_dir / f"{revision_id}.json").exists():
                revision_id = f"{base_rev}_{rev_seq}"
                rev_seq += 1

            coverage_tois: List[str] = sorted(tois_set)
            doc: Dict[str, Any] = {
                "schema_version": "infra_v3",
                "revision_id": revision_id,
                "previous_revision_id": previous_revision_id,
                "active_gtfs_profile": profile_id,
                "gtfs_bundle_hash": gtfs_bundle_hash,
                "tiles_hash": tiles_hash,
                "graph_hash": tiles_hash,
                "osm_release": osm_rel,
                "gtfs_release": gtfs_rel,
                "transit_reference_date": ref_date,
                "transit_reference_time": ref_time,
                "producer_run_id": run_id,
                "updated_at_utc": now_utc.isoformat(),
                "isochrones_coverage_tois": coverage_tois,
                "active_artifacts": {
                    "gtfs_patched": (gtfs_patched_base / gtfs_bundle_hash).as_posix(),
                    "transit_baseline": (transit_base / gtfs_bundle_hash).as_posix(),
                    "valhalla_tiles": (tiles_base / tiles_hash).as_posix(),
                    "valhalla_tiles_active": (tiles_base / "active").as_posix(),
                    "valhalla_tiles_tar": (tiles_base / "active" / "valhalla_tiles.tar").as_posix(),
                    "valhalla_cache": (cache_base / tiles_hash).as_posix(),
                    "valhalla_profile_cache": (cache_base / tiles_hash / "profiles" / profile_id).as_posix(),
                },
            }
            if legacy_fp is not None:
                doc["legacy_fingerprint"] = legacy_fp

            payload = json.dumps(doc, indent=2, sort_keys=True) + "\n"
            targets = (
                revisions_dir / f"{revision_id}.json",
                profiles_dir / f"{profile_id}.json",
                manifest_path,
            )
            for target_p in targets:
                tmp_path = target_p.parent / f".{target_p.name}.tmp.{os.getpid()}"
                try:
                    tmp_path.write_text(payload, encoding="utf-8")
                    os.replace(tmp_path, target_p)
                except Exception as exc:
                    tmp_path.unlink(missing_ok=True)
                    logger.error(f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Failed publishing {target_p}: {exc}")
                    raise RuntimeError(
                        f"[GLOBAL-ARC-52] [GLOBAL-ARC-27] Failed publishing {target_p}: {exc}"
                    ) from exc
        return manifest_path

    @staticmethod
    def generate_infra_isochrones_report(out_dir: Path, summary: Dict[str, Any]) -> Path:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / "01_report_infra_build_isochrones_res9.txt"
        rows: List[Tuple[str, ...]] = [
            ("status", str(summary["status"])),
            ("toi", str(summary["toi"])),
            ("graph_hash", str(summary["graph_hash"])),
            ("isochrones_path", str(summary["output_path"])),
            ("transit_vs_pedestrian_ratio", str(summary["transit_vs_pedestrian_ratio"])),
            ("infra_manifest_path", str(summary["infra_manifest_path"])),
            ("pruned_cache", str(summary["pruned_cache"])),
        ]
        tbl = format_ascii_table(("Metric", "Value"), rows)
        report_path.write_text(
            f"=== INFRA STAGE 40: OFFLINE ISOCHRONES RES 9 & INFRA MANIFEST PUBLISH ===\n\n{tbl}\n",
            encoding="utf-8",
        )
        return report_path
