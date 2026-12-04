# core/mixins/overture_validate_contracts/mixin_overture_contract_probe.py

import hashlib
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.udfs.udfs_spatial import register_core_spatial_udfs
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)

_ACCEPTED_BRONZE_CODECS = ("SNAPPY", "NONE", "ZSTD")
_NAMES_COMMON_RE = re.compile(r"element_at\(\s*names\.common\s*,\s*'[a-z]+'\s*\)\[1\]")


class OvertureContractProbeMixin:
    """[REG-DL-03], [GLOBAL-ARC-10], [GLOBAL-ARC-31] & [TOOL-AUDIT-00] O(1) physical, BBOX and SQL dry-probe mixin."""

    @staticmethod
    def inspect_parquet_physical_o1(parquet_path: Path) -> Dict[str, Any]:
        """[REG-DL-03] O(1) Parquet physical/metadata audit accepting SNAPPY, NONE (0-row) and ZSTD codecs."""
        if not parquet_path.is_file():
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Missing Parquet artifact: {parquet_path}")
            raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-27] Missing Parquet artifact: {parquet_path}")
        size_bytes = int(parquet_path.stat().st_size)
        if size_bytes <= 0:
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Empty (0-byte) Parquet artifact: {parquet_path}")
            raise ValueError(f"[REG-DL-03] [GLOBAL-ARC-27] Empty (0-byte) Parquet artifact: {parquet_path}")
        try:
            meta = pq.read_metadata(parquet_path)
            schema = pq.read_schema(parquet_path)
        except (OSError, ValueError, pa.ArrowException) as exc:
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Corrupted Parquet artifact {parquet_path}: {exc}")
            raise ValueError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Corrupted Parquet artifact {parquet_path}: {exc}"
            ) from exc

        num_row_groups = int(meta.num_row_groups)
        num_columns = int(meta.num_columns)
        if num_row_groups == 0 or num_columns == 0:
            codec = "NONE"
        else:
            raw_codec = str(meta.row_group(0).column(0).compression).upper()
            codec = "NONE" if raw_codec == "UNCOMPRESSED" else raw_codec
        if codec not in _ACCEPTED_BRONZE_CODECS:
            logger.error(
                f"[REG-DL-03] [GLOBAL-ARC-27] Unsupported Bronze Parquet codec '{codec}' in {parquet_path}"
            )
            raise ValueError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Unsupported Bronze Parquet codec '{codec}' in {parquet_path}"
            )

        schema_fields = [[field.name, str(field.type), bool(field.nullable)] for field in schema]
        schema_hash = hashlib.sha256(
            json.dumps(schema_fields, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return {
            "rows": int(meta.num_rows),
            "row_groups": num_row_groups,
            "num_columns": num_columns,
            "size_bytes": size_bytes,
            "codec": codec,
            "schema_hash": schema_hash,
            "column_names": [field.name for field in schema],
        }

    @staticmethod
    def probe_parquet_bbox(
        conn: duckdb.DuckDBPyConnection,
        parquet_path: Path,
        expected_bbox: List[float],
        tolerance_deg: float,
        column_names: List[str],
    ) -> Tuple[Optional[List[float]], str, str]:
        """[REG-DL-03] [GLOBAL-ARC-10] Probes actual BBOX via bbox struct (fast path) or geometry ST_* fallback."""
        raw_str = parquet_path.as_posix().replace("'", "''")
        row: Optional[Tuple[Any, ...]] = None
        if "bbox" in column_names:
            try:
                row = conn.execute(
                    f"SELECT MIN(bbox.xmin), MIN(bbox.ymin), MAX(bbox.xmax), MAX(bbox.ymax) "
                    f"FROM read_parquet('{raw_str}')"
                ).fetchone()
            except duckdb.BinderException:
                row = None
        if row is None and "geometry" in column_names:
            try:
                row = conn.execute(
                    f"SELECT MIN(ST_XMin(geometry)), MIN(ST_YMin(geometry)), "
                    f"MAX(ST_XMax(geometry)), MAX(ST_YMax(geometry)) "
                    f"FROM read_parquet('{raw_str}')"
                ).fetchone()
            except duckdb.Error:
                row = None
        if row is None or any(v is None for v in row):
            return None, "INFO", "Actual BBOX unavailable (empty or null coordinates)"

        act_bbox = [float(row[0]), float(row[1]), float(row[2]), float(row[3])]
        exp_xmin, exp_ymin, exp_xmax, exp_ymax = [float(v) for v in expected_bbox]
        tol = float(tolerance_deg)
        if (
            act_bbox[2] < exp_xmin - tol
            or act_bbox[0] > exp_xmax + tol
            or act_bbox[3] < exp_ymin - tol
            or act_bbox[1] > exp_ymax + tol
        ):
            return (
                act_bbox,
                "BREAKING",
                f"Disjoint BBOX actual={act_bbox} vs expected={expected_bbox} (tol={tol})",
            )
        if (
            act_bbox[0] > exp_xmin + tol
            or act_bbox[1] > exp_ymin + tol
            or act_bbox[2] < exp_xmax - tol
            or act_bbox[3] < exp_ymax - tol
        ):
            return (
                act_bbox,
                "WARN",
                f"BBOX under-coverage actual={act_bbox} vs expected={expected_bbox} (tol={tol})",
            )
        return act_bbox, "OK", "BBOX within expected bounds"

    @staticmethod
    def dry_probe_contract_expressions(
        conn: duckdb.DuckDBPyConnection,
        parquet_path: Path,
        contract: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """[REG-DL-03] Strict LIMIT 0 SQL dry-probe of every Stage 00 semantic_mapping expression."""
        register_core_spatial_udfs(conn)
        raw_str = parquet_path.as_posix().replace("'", "''")
        findings: List[Dict[str, Any]] = []
        sem_map = contract["semantic_mapping"] if "semantic_mapping" in contract else {}
        for section in ("root", "misc"):
            entries = sem_map[section] if section in sem_map else {}
            for col_name, spec in entries.items():
                expr = str(spec["path"]) if isinstance(spec, dict) else str(spec)
                try:
                    conn.execute(f"SELECT {expr} FROM read_parquet('{raw_str}') LIMIT 0")
                except duckdb.BinderException as exc:
                    if _NAMES_COMMON_RE.search(expr):
                        fallback_expr = _NAMES_COMMON_RE.sub("NULL::VARCHAR", expr)
                        try:
                            conn.execute(f"SELECT {fallback_expr} FROM read_parquet('{raw_str}') LIMIT 0")
                            findings.append(
                                {
                                    "severity": "WARN",
                                    "section": section,
                                    "column": col_name,
                                    "detail": "names.common absent; fallback to names.primary valid",
                                }
                            )
                        except duckdb.Error as fb_exc:
                            findings.append(
                                {
                                    "severity": "BREAKING",
                                    "section": section,
                                    "column": col_name,
                                    "detail": f"BinderException and fallback failed: {fb_exc}",
                                }
                            )
                    else:
                        findings.append(
                            {
                                "severity": "BREAKING",
                                "section": section,
                                "column": col_name,
                                "detail": f"BinderException: {exc}",
                            }
                        )
                except duckdb.Error as exc:
                    findings.append(
                        {
                            "severity": "BREAKING",
                            "section": section,
                            "column": col_name,
                            "detail": f"DuckDB error: {exc}",
                        }
                    )
        return findings

    @staticmethod
    def persist_validation_manifest_and_report(
        out_dir: Optional[Path],
        target_dir: Path,
        validation_update: Dict[str, Any],
        summary_rows: List[Tuple[str, ...]],
        schema_rows: List[Tuple[str, ...]],
        finding_rows: List[Tuple[str, ...]],
        export_ascii_reports: bool,
    ) -> Tuple[Path, Optional[Path]]:
        """[REG-DL-03] [TOOL-AUDIT-00] Non-destructive atomic dataset_manifest.json merge and ASCII report writer."""
        target_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = target_dir / "dataset_manifest.json"
        merged: Dict[str, Any] = {}
        if manifest_path.is_file():
            try:
                loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    merged.update(loaded)
            except (OSError, ValueError) as exc:
                logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {manifest_path}: {exc}")
                raise RuntimeError(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {manifest_path}: {exc}"
                ) from exc
        merged["schema_version"] = "overture_v1"
        merged.update(validation_update)

        tmp_path = target_dir / f".dataset_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(
                json.dumps(merged, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp_path, manifest_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}"
            ) from exc

        report_path: Optional[Path] = None
        if export_ascii_reports and out_dir is not None:
            reports_dir = out_dir / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            report_path = reports_dir / "01_report_overture_validate_contracts.txt"
            sections = [
                "OVERTURE STAGE 10 — STRICT CONTRACT VALIDATION REPORT\n"
                + format_ascii_table(("Metric", "Value"), summary_rows),
                format_ascii_table(
                    ("Schema", "Role", "Status", "Rows", "Codec", "BBOX_Status", "Schema_Hash_12"),
                    schema_rows,
                ),
            ]
            if finding_rows:
                sections.append(
                    format_ascii_table(
                        ("Severity", "Schema", "Target", "Detail"),
                        finding_rows,
                    )
                )
            report_path.write_text("\n".join(sections), encoding="utf-8")
        return manifest_path, report_path
