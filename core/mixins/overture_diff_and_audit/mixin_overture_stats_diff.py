# core/mixins/overture_diff_and_audit/mixin_overture_stats_diff.py

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)

_SEMANTIC_NULL_ATTRS: Dict[str, Tuple[str, ...]] = {
    "addresses_address": ("street", "postcode", "number"),
    "places_place": ("names.primary", "taxonomy.primary", "basic_category"),
    "buildings_building": ("subtype", "class", "height", "num_floors"),
    "transportation_segment": ("class", "subclass", "names.primary"),
    "base_land_use": ("subtype", "class"),
    "base_water": ("subtype", "class"),
    "divisions_division": ("subtype", "country", "region", "parent_division_id"),
    "divisions_division_area": ("subtype", "country", "region", "division_id"),
}
_TOP10_DIST_COLS: Tuple[str, ...] = ("country", "subtype", "class", "basic_category")


class OvertureStatsDiffMixin:
    """[REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-31] & [TOOL-AUDIT-00] Volume, BBOX, semantic stats diff and report persistence mixin."""

    @staticmethod
    def compute_volume_and_bbox_diff(
        conn: duckdb.DuckDBPyConnection,
        baseline_path: Optional[Path],
        candidate_path: Optional[Path],
    ) -> Dict[str, Any]:
        """[REG-DL-03] [GLOBAL-ARC-10] Computes O(1) row/size deltas and actual BBOX shrinkage between baseline and candidate."""
        stats: Dict[str, Dict[str, Any]] = {}
        for side, path in (("baseline", baseline_path), ("candidate", candidate_path)):
            exists = path is not None and path.is_file()
            rows_cnt = 0
            size_bytes = 0
            bbox_vals: Optional[List[float]] = None
            if exists and path is not None:
                size_bytes = int(path.stat().st_size)
                try:
                    meta = pq.read_metadata(path)
                    rows_cnt = int(meta.num_rows)
                    col_names = list(pq.read_schema(path).names)
                except (OSError, ValueError, pa.ArrowException):
                    rows_cnt = 0
                    col_names = []
                if rows_cnt > 0:
                    raw_str = path.as_posix().replace("'", "''")
                    row: Optional[Tuple[Any, ...]] = None
                    if "bbox" in col_names:
                        try:
                            row = conn.execute(
                                f"SELECT MIN(bbox.xmin), MIN(bbox.ymin), MAX(bbox.xmax), MAX(bbox.ymax) "
                                f"FROM read_parquet('{raw_str}')"
                            ).fetchone()
                        except duckdb.BinderException:
                            row = None
                    if row is None and "geometry" in col_names:
                        try:
                            row = conn.execute(
                                f"SELECT MIN(ST_XMin(geometry)), MIN(ST_YMin(geometry)), "
                                f"MAX(ST_XMax(geometry)), MAX(ST_YMax(geometry)) "
                                f"FROM read_parquet('{raw_str}')"
                            ).fetchone()
                        except duckdb.Error:
                            row = None
                    if row is not None and all(v is not None for v in row):
                        bbox_vals = [float(row[0]), float(row[1]), float(row[2]), float(row[3])]
            stats[side] = {"exists": exists, "rows": rows_cnt, "size_bytes": size_bytes, "bbox": bbox_vals}

        base_rows = int(stats["baseline"]["rows"])
        cand_rows = int(stats["candidate"]["rows"])
        delta_rows = cand_rows - base_rows
        delta_rows_pct: Optional[float] = (
            round(((cand_rows - base_rows) / float(base_rows)) * 100.0, 4)
            if stats["baseline"]["exists"] and base_rows > 0
            else None
        )
        base_bbox = stats["baseline"]["bbox"]
        cand_bbox = stats["candidate"]["bbox"]
        bbox_shrink_deg = 0.0
        if base_bbox is not None and cand_bbox is not None:
            bbox_shrink_deg = round(
                max(
                    cand_bbox[0] - base_bbox[0],
                    cand_bbox[1] - base_bbox[1],
                    base_bbox[2] - cand_bbox[2],
                    base_bbox[3] - cand_bbox[3],
                    0.0,
                ),
                6,
            )
        return {
            "baseline_rows": base_rows,
            "candidate_rows": cand_rows,
            "delta_rows": delta_rows,
            "delta_rows_pct": delta_rows_pct,
            "baseline_size_bytes": int(stats["baseline"]["size_bytes"]),
            "candidate_size_bytes": int(stats["candidate"]["size_bytes"]),
            "size_bytes_delta": int(stats["candidate"]["size_bytes"]) - int(stats["baseline"]["size_bytes"]),
            "baseline_bbox": base_bbox,
            "candidate_bbox": cand_bbox,
            "bbox_shrink_deg": bbox_shrink_deg,
        }

    @staticmethod
    def probe_semantic_stats_single(
        conn: duckdb.DuckDBPyConnection,
        parquet_path: Path,
        schema_key: str,
        flattened_cols: Dict[str, str],
        total_rows: int,
    ) -> Dict[str, Any]:
        """[REG-DL-03] Computes single-pass DuckDB null rates and Top-10 modality distributions for active schemas."""
        if total_rows <= 0 or schema_key not in _SEMANTIC_NULL_ATTRS:
            return {"null_rates": {}, "top_distributions": {}}
        raw_str = parquet_path.as_posix().replace("'", "''")
        present_attrs = [a for a in _SEMANTIC_NULL_ATTRS[schema_key] if a in flattened_cols]
        null_rates: Dict[str, float] = {}
        if present_attrs:
            select_exprs = [
                f"AVG(CASE WHEN {'.'.join(chr(34) + p + chr(34) for p in attr.split('.'))} IS NULL THEN 100.0 ELSE 0.0 END)"
                for attr in present_attrs
            ]
            row = conn.execute(f"SELECT {', '.join(select_exprs)} FROM read_parquet('{raw_str}')").fetchone()
            if row is not None:
                for idx, attr in enumerate(present_attrs):
                    null_rates[attr] = round(float(row[idx]), 4) if row[idx] is not None else 0.0

        top_distributions: Dict[str, List[Dict[str, Any]]] = {}
        for col in _TOP10_DIST_COLS:
            if col not in flattened_cols:
                continue
            rows_top = conn.execute(
                f'SELECT CAST("{col}" AS VARCHAR) AS v, COUNT(*) AS c '
                f"FROM read_parquet('{raw_str}') WHERE \"{col}\" IS NOT NULL "
                f"GROUP BY 1 ORDER BY c DESC, v ASC LIMIT 10"
            ).fetchall()
            top_distributions[col] = [
                {
                    "value": str(r[0]),
                    "count": int(r[1]),
                    "share_pct": round((int(r[1]) / float(total_rows)) * 100.0, 4),
                }
                for r in rows_top
            ]
        return {"null_rates": null_rates, "top_distributions": top_distributions}

    @staticmethod
    def compare_semantic_stats(
        baseline_stats: Optional[Dict[str, Any]],
        candidate_stats: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """[REG-DL-03] Computes null-rate deltas (pp) and disappeared major baseline modalities (> 5.0% share)."""
        if not baseline_stats or not candidate_stats:
            return {"null_rate_deltas": {}, "disappeared_major_modalities": []}
        base_nulls = baseline_stats["null_rates"] if "null_rates" in baseline_stats else {}
        cand_nulls = candidate_stats["null_rates"] if "null_rates" in candidate_stats else {}
        null_rate_deltas = {
            k: round(float(cand_nulls[k]) - float(base_nulls[k]), 4)
            for k in sorted(base_nulls.keys() & cand_nulls.keys())
        }
        base_top = baseline_stats["top_distributions"] if "top_distributions" in baseline_stats else {}
        cand_top = candidate_stats["top_distributions"] if "top_distributions" in candidate_stats else {}
        disappeared: List[Dict[str, Any]] = []
        for col in sorted(base_top.keys() & cand_top.keys()):
            cand_vals = {str(item["value"]) for item in cand_top[col]}
            for item in base_top[col]:
                share = float(item["share_pct"])
                if share > 5.0 and str(item["value"]) not in cand_vals:
                    disappeared.append(
                        {"column": col, "value": str(item["value"]), "baseline_share_pct": share}
                    )
        return {
            "null_rate_deltas": null_rate_deltas,
            "disappeared_major_modalities": disappeared,
        }

    @staticmethod
    def persist_diff_artifacts_and_report(
        out_dir: Optional[Path],
        target_dir: Path,
        diff_report: Dict[str, Any],
        manifest_update: Dict[str, Any],
        export_ascii_reports: bool,
    ) -> Tuple[Path, Path, Optional[Path]]:
        """[REG-DL-03] [TOOL-AUDIT-00] Atomically writes overture_diff_report.json, merges dataset_manifest.json and exports ASCII report."""
        target_dir.mkdir(parents=True, exist_ok=True)
        diff_report_path = target_dir / "overture_diff_report.json"
        tmp_diff = target_dir / f".overture_diff_report.json.tmp.{os.getpid()}"
        try:
            tmp_diff.write_text(json.dumps(diff_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_diff, diff_report_path)
        except Exception as exc:
            tmp_diff.unlink(missing_ok=True)
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {diff_report_path}: {exc}")
            raise RuntimeError(f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {diff_report_path}: {exc}") from exc

        manifest_path = target_dir / "dataset_manifest.json"
        merged: Dict[str, Any] = {}
        if manifest_path.is_file():
            try:
                loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    merged.update(loaded)
            except (OSError, ValueError) as exc:
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {manifest_path}: {exc}")
                raise RuntimeError(f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {manifest_path}: {exc}") from exc
        merged["schema_version"] = "overture_v1"
        merged.update(manifest_update)
        tmp_man = target_dir / f".dataset_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_man.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp_man, manifest_path)
        except Exception as exc:
            tmp_man.unlink(missing_ok=True)
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}")
            raise RuntimeError(f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}") from exc

        report_path: Optional[Path] = None
        if export_ascii_reports and out_dir is not None:
            reports_dir = out_dir / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            report_path = reports_dir / "01_report_overture_diff_and_audit.txt"
            summary_rows: List[Tuple[str, ...]] = [
                ("candidate_release", str(diff_report["candidate_release"])),
                ("candidate_dataset", str(diff_report["candidate_dataset"])),
                ("diff_mode", str(diff_report["diff_mode"])),
                ("baseline_release", str(diff_report["baseline_release"] or "NONE (BOOTSTRAP)")),
                ("diff_severity", str(diff_report["diff_severity"])),
                ("promotion_eligible", str(diff_report["promotion_eligible"])),
                ("force_warn_allowed", str(diff_report["force_warn_allowed"])),
                ("diff_audited_at_utc", str(diff_report["diff_audited_at_utc"])),
            ]
            schema_rows: List[Tuple[str, ...]] = []
            for sk, sd in diff_report["schemas"].items():
                dpct = f"{sd['delta_rows_pct']:+.2f}%" if sd["delta_rows_pct"] is not None else "N/A"
                chg = f"+{len(sd['added_columns'])}/-{len(sd['removed_columns'])}/~{len(sd['type_changed_columns'])}"
                schema_rows.append(
                    (sk, str(sd["tier"]), str(sd["severity"]), str(sd["baseline_rows"]), str(sd["candidate_rows"]), dpct, chg)
                )
            sections = [
                "OVERTURE STAGE 20 — DIFF & SEVERITY AUDIT REPORT\n"
                + format_ascii_table(("Metric", "Value"), summary_rows),
                format_ascii_table(
                    ("Schema", "Tier", "Severity", "Base_Rows", "Cand_Rows", "Delta_Pct", "Schema_Changes"),
                    schema_rows,
                ),
            ]
            finding_rows: List[Tuple[str, ...]] = [
                (str(f["severity"]), str(f["schema"]), str(f["category"]), str(f["detail"]))
                for f in diff_report["findings"]
            ]
            if finding_rows:
                sections.append(
                    format_ascii_table(("Severity", "Schema", "Category", "Detail"), finding_rows)
                )
            report_path.write_text("\n".join(sections), encoding="utf-8")
        return diff_report_path, manifest_path, report_path
