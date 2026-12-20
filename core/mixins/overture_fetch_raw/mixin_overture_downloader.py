# core/mixins/overture_fetch_raw/mixin_overture_downloader.py

import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
from typing import Any, Dict, List, Mapping, Optional, Tuple
import pyarrow.parquet as pq

from config.settings import OVERTURE_SCHEMAS
from core.utils.stats.stats_ascii_formatter import format_ascii_table

logger = logging.getLogger(__name__)

_ACCEPTED_BRONZE_CODECS = ("SNAPPY", "NONE", "ZSTD")


class OvertureDownloaderMixin:
    """[REG-DL-03], [GLOBAL-ARC-31] & [TOOL-AUDIT-00] Staging download, Parquet inspection, manifest and ASCII report mixin."""

    @staticmethod
    def select_overture_schemas(config: Mapping[str, Any], lean_mode: bool) -> List[str]:
        """Selects Overture Bronze schemas (15 non-transit in Data Lake mode, or active Stage 00 subset in lean mode)."""
        non_transit = [s for s in OVERTURE_SCHEMAS if not s.startswith("transit_")]
        if not lean_mode:
            return non_transit
        selected: List[str] = []
        for schema in non_transit:
            global_key = f"global.{schema}"
            if global_key in config and bool(config[global_key]):
                selected.append(schema)
        return selected

    @staticmethod
    def inspect_parquet_artifact(parquet_path: Path) -> Dict[str, Any]:
        """[REG-DL-03] O(1) Parquet metadata/schema validation accepting native Overture SNAPPY and empty NONE codecs."""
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
        except Exception as exc:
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

        digest = hashlib.sha256()
        with parquet_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1048576), b""):
                digest.update(chunk)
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
            "sha256": digest.hexdigest(),
            "schema_hash": schema_hash,
        }

    @staticmethod
    def download_schema_to_staging(
        schema: str,
        bbox_str: str,
        release_version: str,
        dataset_name: str,
        staging_dir: Path,
        connect_timeout_sec: int,
        request_timeout_sec: int,
        use_stac: bool,
    ) -> Path:
        """[REG-DL-03] Downloads a single Overture schema GeoParquet into an isolated staging directory."""
        _, feature_type = schema.split("_", 1)
        staging_dir.mkdir(parents=True, exist_ok=True)
        staged_file = staging_dir / f"raw_{schema}_{dataset_name}.parquet"
        cmd = [
            "overturemaps",
            "download",
            "--bbox",
            bbox_str,
            "--type",
            feature_type,
            "-f",
            "geoparquet",
            "-o",
            str(staged_file),
            "--release",
            release_version,
            "--stac" if use_stac else "--no-stac",
            "--connect_timeout",
            str(int(connect_timeout_sec)),
            "--request_timeout",
            str(int(request_timeout_sec)),
        ]
        try:
            subprocess.run(cmd, check=True)
        except (subprocess.CalledProcessError, OSError) as exc:
            logger.error(
                f"[REG-DL-03] [GLOBAL-ARC-27] Failed downloading '{schema}' "
                f"(release={release_version}, dataset={dataset_name}): {exc}"
            )
            raise RuntimeError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Failed downloading '{schema}' "
                f"(release={release_version}, dataset={dataset_name}): {exc}"
            ) from exc
        return staged_file

    @staticmethod
    def write_dataset_manifest_and_report(
        out_dir: Optional[Path],
        target_dir: Path,
        manifest_payload: Dict[str, Any],
        export_ascii_reports: bool,
    ) -> Tuple[Path, Optional[Path]]:
        """[REG-DL-03] [TOOL-AUDIT-00] Atomically persists dataset_manifest.json, root release_manifest.json and optional ASCII stage report."""
        for trace_key in ("build_id", "git_commit"):
            trace_val = (
                str(manifest_payload[trace_key]).strip()
                if trace_key in manifest_payload and manifest_payload[trace_key] is not None
                else ""
            )
            if not trace_val or trace_val.lower() == "unknown":
                logger.error(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability field '{trace_key}'='{trace_val}' in manifest_payload."
                )
                raise ValueError(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Invalid traceability field '{trace_key}'='{trace_val}' in manifest_payload."
                )
        target_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = target_dir / "dataset_manifest.json"
        tmp_path = target_dir / f".dataset_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_path.write_text(
                json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp_path, manifest_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {manifest_path}: {exc}"
            ) from exc

        release_manifest_path = target_dir.parent / "release_manifest.json"
        existing_datasets: Dict[str, Any] = {}
        if release_manifest_path.is_file():
            try:
                existing_doc = json.loads(release_manifest_path.read_text(encoding="utf-8"))
                if not isinstance(existing_doc, dict):
                    raise ValueError("[REG-DL-03] [GLOBAL-ARC-27] release_manifest.json root must be a JSON object")
            except (OSError, ValueError) as exc:
                logger.error(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {release_manifest_path}: {exc}"
                )
                raise RuntimeError(
                    f"[REG-DL-03] [GLOBAL-ARC-27] Failed reading {release_manifest_path}: {exc}"
                ) from exc
            if "datasets" in existing_doc and isinstance(existing_doc["datasets"], dict):
                existing_datasets = dict(existing_doc["datasets"])

        files_map = manifest_payload["files"]
        total_rows = sum(int(info["rows"]) for info in files_map.values())
        build_id_val = str(manifest_payload["build_id"]).strip()
        git_commit_val = str(manifest_payload["git_commit"]).strip()
        lot_id_val = str(manifest_payload["lot_id"]).strip() if "lot_id" in manifest_payload and manifest_payload["lot_id"] is not None else ""
        batch_id_val = str(manifest_payload["batch_id"]).strip() if "batch_id" in manifest_payload and manifest_payload["batch_id"] is not None else ""
        existing_datasets[str(manifest_payload["dataset"])] = {
            "schema_version": str(manifest_payload["schema_version"]),
            "dataset_manifest": manifest_path.as_posix(),
            "schemas_count": len(manifest_payload["schemas_present"]),
            "total_rows": total_rows,
            "producer_run_id": str(manifest_payload["producer_run_id"]),
            "updated_at_utc": str(manifest_payload["updated_at_utc"]),
            "build_id": build_id_val,
            "git_commit": git_commit_val,
            "lot_id": lot_id_val,
            "batch_id": batch_id_val,
        }
        release_payload: Dict[str, Any] = {
            "schema_version": str(manifest_payload["schema_version"]),
            "release": str(manifest_payload["release"]),
            "build_id": build_id_val,
            "git_commit": git_commit_val,
            "lot_id": lot_id_val,
            "batch_id": batch_id_val,
            "updated_at_utc": str(manifest_payload["updated_at_utc"]),
            "producer_action": "fetch_raw",
            "producer_run_id": str(manifest_payload["producer_run_id"]),
            "datasets": existing_datasets,
        }
        tmp_rel_path = target_dir.parent / f".release_manifest.json.tmp.{os.getpid()}"
        try:
            tmp_rel_path.write_text(
                json.dumps(release_payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp_rel_path, release_manifest_path)
        except Exception as exc:
            tmp_rel_path.unlink(missing_ok=True)
            logger.error(f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {release_manifest_path}: {exc}")
            raise RuntimeError(
                f"[REG-DL-03] [GLOBAL-ARC-27] Failed writing {release_manifest_path}: {exc}"
            ) from exc

        report_path: Optional[Path] = None
        if export_ascii_reports and out_dir is not None:
            reports_dir = out_dir / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            report_path = reports_dir / "01_report_overture_fetch_raw.txt"
            summary_rows: List[Tuple[str, ...]] = [
                ("release", str(manifest_payload["release"])),
                ("dataset", str(manifest_payload["dataset"])),
                ("bbox", str(manifest_payload["bbox"])),
                ("lean_mode", str(manifest_payload["lean_mode"])),
                ("producer_run_id", str(manifest_payload["producer_run_id"])),
                ("schemas_present", str(len(manifest_payload["schemas_present"]))),
                ("target_dir", target_dir.as_posix()),
            ]
            detail_rows: List[Tuple[str, ...]] = [
                (
                    schema_name,
                    str(info["action"]),
                    str(info["rows"]),
                    str(info["size_bytes"]),
                    str(info["codec"]),
                    str(info["sha256"])[:12],
                )
                for schema_name, info in sorted(files_map.items())
            ]
            body = (
                "OVERTURE STAGE 00 — ATOMIC RAW FETCH REPORT\n"
                + format_ascii_table(("Metric", "Value"), summary_rows)
                + "\n"
                + format_ascii_table(
                    ("Schema", "Action", "Rows", "Size_Bytes", "Codec", "SHA256_12"),
                    detail_rows,
                )
            )
            report_path.write_text(body, encoding="utf-8")
        return manifest_path, report_path
