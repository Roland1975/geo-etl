# core/mixins/infra_prep_gtfs/mixin_infra_prep_gtfs_audit.py

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)


class InfraPrepGtfsAuditMixin:
    """[REG-GEN-DAT-01], [GLOBAL-ARC-31] & [GLOBAL-ARC-52] Atomic manifest writer and ASCII reporter for infra_prep_gtfs."""

    @staticmethod
    def write_gtfs_patched_manifest_atomic(
        patched_dir: Path,
        gtfs_bundle_hash: str,
        profile_id: str,
        ref_date: str,
        stop_times_window: str,
        source_dir: str,
        operators: List[str],
        operators_resolved: List[Dict[str, Any]],
        producer_run_id: str,
    ) -> Path:
        manifest_path = patched_dir / "gtfs_patched_manifest.json"
        doc: Dict[str, Any] = {
            "schema_version": "infra_v3",
            "gtfs_bundle_hash": gtfs_bundle_hash,
            "profile_id": profile_id,
            "transit_reference_date": ref_date,
            "stop_times_window": stop_times_window,
            "producer_run_id": producer_run_id,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_dir": source_dir,
            "operators": sorted(operators),
            "operators_resolved": operators_resolved,
        }
        tmp_path = patched_dir / f".gtfs_patched_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_path, manifest_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-GEN-DAT-01] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}"
            ) from exc
        return manifest_path

    @staticmethod
    def generate_infra_prep_gtfs_report(out_dir: Path, summary: Dict[str, Any]) -> Path:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        report_path = reports_dir / "01_report_infra_prep_gtfs.txt"
        ops_res = list(summary["operators_resolved"])
        fb_cnt = sum(1 for o in ops_res if bool(o["used_fallback"]))
        rows: List[Tuple[str, ...]] = [
            ("status", str(summary["status"])),
            ("gtfs_bundle_hash", str(summary["gtfs_bundle_hash"])),
            ("profile_id", str(summary["profile_id"])),
            ("transit_reference_date", str(summary["transit_reference_date"])),
            ("stop_times_window", str(summary["stop_times_window"])),
            ("source_dir", str(summary["source_dir"])),
            ("patched_dir", str(summary["patched_dir"])),
            ("operators", ", ".join(summary["operators"])),
            ("fallbacks_used", str(fb_cnt)),
            ("manifest_path", str(summary["manifest_path"])),
        ]
        tbl = format_ascii_table(("Metric", "Value"), rows)
        report_path.write_text(
            f"=== INFRA STAGE 00: GTFS PRUNING & CALENDAR PATCHING ===\n\n{tbl}\n",
            encoding="utf-8",
        )
        return report_path
