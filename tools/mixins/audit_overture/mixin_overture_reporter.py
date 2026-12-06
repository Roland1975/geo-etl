# tools/mixins/audit_overture/mixin_overture_reporter.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from config.settings import load_config
from core.audit.utils_audit_txt import (
    _build_fast_schema_rows,
    _build_vertical_samples_table,
    format_ascii_table,
)
from core.engine import get_duckdb_connection
from core.utils.utils_execution import resolve_active_overture_release

logger = logging.getLogger(__name__)


class OvertureReporterMixin:
    """[TOOL-AUDIT-00] & [TOOL-DEVEX-03] Streams dual-file pure-ASCII vertical schema and samples audit reports."""

    @staticmethod
    def audit_dataset_dir(
        conn: duckdb.DuckDBPyConnection,
        dataset_dir: Path,
        release_version: str,
        samples_limit: int,
        max_summarize_rows: Optional[int] = None,
        max_struct_items: Optional[int] = None,
    ) -> Tuple[Path, Path]:
        if int(samples_limit) < 1:
            raise ValueError(
                f"[TOOL-DEVEX-03] [TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_samples_limit must be >= 1, got {samples_limit}."
            )
        if max_summarize_rows is not None and int(max_summarize_rows) < 0:
            raise ValueError(
                f"[TOOL-DEVEX-03] [TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_fast_summarize_max_rows must be >= 0, got {max_summarize_rows}."
            )
        if max_struct_items is not None and int(max_struct_items) < 1:
            raise ValueError(
                f"[TOOL-DEVEX-03] [TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_struct_array_max_items must be >= 1, got {max_struct_items}."
            )
        dataset_name = dataset_dir.name
        parquet_files = sorted(dataset_dir.glob("*.parquet"))
        if not parquet_files:
            logger.error(f"[GLOBAL-ARC-27] No Parquet files to audit in {dataset_dir.as_posix()}")
            raise FileNotFoundError(
                f"[GLOBAL-ARC-27] No Parquet files to audit in {dataset_dir.as_posix()}"
            )

        schema_file = dataset_dir / f"audit_schema_overture_{dataset_name}.txt"
        samples_file = dataset_dir / f"audit_samples_overture_{dataset_name}.txt"
        logger.info(f"🔍 Auditing Overture Data Lake dataset '{dataset_name}' (Release: {release_version} | Files: {len(parquet_files)})...")

        schema_header = f"=== GEO ETL OVERTURE DATA LAKE SCHEMA AUDIT ({dataset_name}) ===\nRELEASE: {release_version}\nDATASET: {dataset_name}\nFILES: {len(parquet_files)}\n\n"
        samples_header = f"=== GEO ETL OVERTURE DATA LAKE SAMPLES REPORT ({dataset_name}) ===\nRELEASE: {release_version}\nDATASET: {dataset_name}\nFILES: {len(parquet_files)}\n\n"

        with open(schema_file, "w", encoding="utf-8") as schema_f, open(samples_file, "w", encoding="utf-8") as samples_f:
            schema_f.write(schema_header)
            samples_f.write(samples_header)
            schema_f.flush()
            samples_f.flush()

            for filepath in parquet_files:
                banner = "=" * 100 + f"\nFILE: {filepath.as_posix()}\n" + "=" * 100
                try:
                    str_path = filepath.as_posix()
                    sum_kwargs = (
                        {"max_summarize_rows": max_summarize_rows}
                        if max_summarize_rows is not None
                        else {}
                    )
                    total_rows, schema_rows = _build_fast_schema_rows(conn, str_path, **sum_kwargs)
                    schema_table = format_ascii_table(("Column Name", "Column Type", "Null %"), schema_rows)
                    schema_f.write(f"\n{banner}\nTOTAL ROWS: {total_rows:,}\n\n--- SCHEMA & NULL STATS ---\n{schema_table}\n\n")
                    schema_f.flush()

                    smp_kwargs: Dict[str, Any] = {"samples_limit": samples_limit}
                    if max_struct_items is not None:
                        smp_kwargs["max_struct_items"] = max_struct_items
                    samples_table = _build_vertical_samples_table(conn, str_path, **smp_kwargs)
                    samples_f.write(f"\n{banner}\n\n--- VERTICAL DATA PREVIEW (Up to {samples_limit} Records) ---\n{samples_table}\n\n")
                    samples_f.flush()
                except Exception as e:
                    logger.error(f"[GLOBAL-ARC-27] Error auditing Overture file {filepath.name}: {e}")
                    raise RuntimeError(
                        f"[GLOBAL-ARC-27] Error auditing Overture file {filepath.name}: {e}"
                    ) from e

        logger.info(f"   ✅ Generated: {schema_file.as_posix()} & {samples_file.as_posix()}")
        return schema_file, samples_file

    @classmethod
    def run_audit_overture(
        cls: Any,
        release_override: Optional[str] = None,
        dataset_override: Optional[str] = None,
        samples_override: Optional[int] = None,
        config_override: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[Path, Path]]:
        config: Dict[str, Any] = config_override if config_override is not None else load_config()
        try:
            overture_base_dir = Path(str(config["global.overture_base_dir"]))
            rel_k = "global.overture_release" if "global.overture_release" in config else "ingest_overture_transit.overture_release"
            release_version = (
                release_override.strip() if release_override and release_override.strip()
                else str(config[rel_k]).strip()
            )
            if release_version.lower() == "active":
                release_version = resolve_active_overture_release(config)
            if samples_override is not None:
                if int(samples_override) <= 0:
                    raise ValueError(
                        f"[TOOL-DEVEX-03] [GLOBAL-ARC-27] --samples must be >= 1, got {samples_override}."
                    )
                samples_limit = int(samples_override)
            else:
                samples_limit = int(config["global.audit_samples_limit"])
                if samples_limit < 1:
                    raise ValueError(
                        f"[TOOL-DEVEX-03] [TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_samples_limit must be >= 1, got {samples_limit}."
                    )
            max_sum_rows = int(config["global.audit_fast_summarize_max_rows"])
            max_struct_items = int(config["global.audit_struct_array_max_items"])
            if max_sum_rows < 0:
                raise ValueError(
                    f"[TOOL-DEVEX-03] [TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_fast_summarize_max_rows must be >= 0, got {max_sum_rows}."
                )
            if max_struct_items < 1:
                raise ValueError(
                    f"[TOOL-DEVEX-03] [TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_struct_array_max_items must be >= 1, got {max_struct_items}."
                )
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing required configuration key for Overture Audit: {e}")
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing required configuration key for Overture Audit: {e}"
            ) from e
        target_datasets = cls._resolve_target_datasets(overture_base_dir / release_version, dataset_override)
        conn = get_duckdb_connection(config, context_id="audit_overture")
        try:
            return [
                cls.audit_dataset_dir(
                    conn,
                    ds_dir,
                    release_version,
                    samples_limit,
                    max_summarize_rows=max_sum_rows,
                    max_struct_items=max_struct_items,
                )
                for ds_dir in target_datasets
            ]
        finally:
            conn.close()