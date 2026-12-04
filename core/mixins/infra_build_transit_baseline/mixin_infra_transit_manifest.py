# core/mixins/infra_build_transit_baseline/mixin_infra_transit_manifest.py

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class InfraTransitManifestMixin:
    """[REG-GTFS-01], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] SHA-256 helper, atomic manifest writer and ASCII reporter."""

    @staticmethod
    def _sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def write_transit_baseline_manifest_atomic(
        baseline_dir: Path,
        gtfs_bundle_hash: str,
        profile_id: str,
        ref_date: str,
        ref_time: str,
        operators_resolved: List[Dict[str, Any]],
        producer_run_id: str,
        files_meta: Dict[str, Dict[str, Any]],
    ) -> Path:
        manifest_path = baseline_dir / "transit_baseline_manifest.json"
        doc: Dict[str, Any] = {
            "schema_version": "infra_v3",
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "profile_id": profile_id,
            "transit_reference_date": ref_date,
            "transit_reference_time": ref_time,
            "operators_resolved": operators_resolved,
            "producer_run_id": producer_run_id,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "files": files_meta,
        }
        tmp_path = baseline_dir / f".transit_baseline_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, manifest_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-GTFS-01] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-GTFS-01] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}"
            ) from exc
        return manifest_path

    @staticmethod
    def generate_infra_transit_baseline_report(out_dir: Path, summary: Dict[str, Any]) -> Path:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / "01_report_infra_build_transit_baseline.txt"
        ops_res = list(summary["operators_resolved"])
        fb_cnt = sum(1 for o in ops_res if bool(o["used_fallback"]))
        rows: List[Tuple[str, ...]] = [
            ("status", str(summary["status"])),
            ("gtfs_bundle_hash", str(summary["gtfs_bundle_hash"])),
            ("profile_id", str(summary["profile_id"])),
            ("baseline_dir", str(summary["baseline_dir"])),
            ("stop_parquet", str(summary["stop_parquet"])),
            ("stop_rows", f"{int(summary['stop_rows']):,}"),
            ("route_parquet", str(summary["route_parquet"])),
            ("route_rows", f"{int(summary['route_rows']):,}"),
            ("fallbacks_used", str(fb_cnt)),
            ("manifest_path", str(summary["manifest_path"])),
        ]
        tbl = format_ascii_table(("Metric", "Value"), rows)
        report_path.write_text(
            f"=== INFRA STAGE 10: GTFS TRANSIT BASELINE COMPILATION ===\n\n{tbl}\n",
            encoding="utf-8",
        )
        return report_path
