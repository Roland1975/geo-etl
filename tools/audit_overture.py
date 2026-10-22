# tools/audit_overture.py
# VERSION ID: 02

import argparse
import logging
import sys
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import duckdb

sys.path.append(str(Path(__file__).parent.parent))
from config.settings import load_config
from core.engine import get_duckdb_connection
from steps.utils_audit_txt import (
    _build_fast_schema_rows,
    _build_vertical_samples_table,
    format_ascii_table,
)

logger = logging.getLogger(__name__)

__all__ = ["audit_dataset_dir", "audit_overture"]


def _resolve_target_datasets(release_dir: Path, dataset_override: Optional[str]) -> List[Path]:
    """
    [TOOL-DEVEX-03] & [GLOBAL-ARC-27] Resolves target dataset directories containing Parquet files.
    """
    if not release_dir.exists() or not release_dir.is_dir():
        msg = f"[GLOBAL-ARC-27] Overture release directory does not exist: {release_dir.as_posix()}"
        logger.error(msg)
        raise FileNotFoundError(msg)

    if dataset_override:
        ds_dir = release_dir / dataset_override
        if not ds_dir.exists() or not ds_dir.is_dir():
            msg = f"[GLOBAL-ARC-27] Target dataset directory does not exist: {ds_dir.as_posix()}"
            logger.error(msg)
            raise FileNotFoundError(msg)
        if not list(ds_dir.glob("*.parquet")):
            msg = f"[GLOBAL-ARC-27] No Parquet files found in dataset directory: {ds_dir.as_posix()}"
            logger.error(msg)
            raise FileNotFoundError(msg)
        return [ds_dir]

    dataset_dirs = [
        d for d in sorted(release_dir.iterdir())
        if d.is_dir() and list(d.glob("*.parquet"))
    ]
    if not dataset_dirs:
        msg = f"[GLOBAL-ARC-27] No dataset subdirectories with *.parquet files found in: {release_dir.as_posix()}"
        logger.error(msg)
        raise FileNotFoundError(msg)
    return dataset_dirs


def audit_dataset_dir(
    conn: duckdb.DuckDBPyConnection,
    dataset_dir: Path,
    release_version: str,
    samples_limit: int
) -> Tuple[Path, Path]:
    """
    [TOOL-AUDIT-00] & [TOOL-DEVEX-03] Streams dual-file pure-ASCII vertical schema and samples
    audit reports (audit_schema_overture_<dataset>.txt & audit_samples_overture_<dataset>.txt)
    directly to disk for all raw Overture Parquet files in a dataset directory.
    """
    dataset_name = dataset_dir.name
    parquet_files = sorted(dataset_dir.glob("*.parquet"))
    if not parquet_files:
        msg = f"[GLOBAL-ARC-27] No Parquet files to audit in {dataset_dir.as_posix()}"
        logger.error(msg)
        raise FileNotFoundError(msg)

    schema_file = dataset_dir / f"audit_schema_overture_{dataset_name}.txt"
    samples_file = dataset_dir / f"audit_samples_overture_{dataset_name}.txt"

    logger.info(
        f"🔍 Auditing Overture Data Lake dataset '{dataset_name}' "
        f"(Release: {release_version} | Files: {len(parquet_files)} | Samples: {samples_limit})..."
    )

    schema_header = (
        f"=== GEO ETL OVERTURE DATA LAKE SCHEMA AUDIT ({dataset_name}) ===\n"
        f"RELEASE: {release_version}\n"
        f"DATASET: {dataset_name}\n"
        f"FILES: {len(parquet_files)}\n\n"
    )
    samples_header = (
        f"=== GEO ETL OVERTURE DATA LAKE SAMPLES REPORT ({dataset_name}) ===\n"
        f"RELEASE: {release_version}\n"
        f"DATASET: {dataset_name}\n"
        f"FILES: {len(parquet_files)}\n\n"
    )

    with open(schema_file, "w", encoding="utf-8") as schema_f, open(samples_file, "w", encoding="utf-8") as samples_f:
        schema_f.write(schema_header)
        samples_f.write(samples_header)
        schema_f.flush()
        samples_f.flush()

        for filepath in parquet_files:
            banner = "=" * 100 + f"\nFILE: {filepath.as_posix()}\n" + "=" * 100
            try:
                str_path = filepath.as_posix()
                total_rows, schema_rows = _build_fast_schema_rows(conn, str_path)
                schema_table = format_ascii_table(("Column Name", "Column Type", "Null %"), schema_rows)
                schema_f.write(
                    f"\n{banner}\nTOTAL ROWS: {total_rows:,}\n\n--- SCHEMA & NULL STATS ---\n{schema_table}\n\n"
                )
                schema_f.flush()

                samples_table = _build_vertical_samples_table(conn, str_path, samples_limit=samples_limit)
                samples_f.write(
                    f"\n{banner}\n\n--- VERTICAL DATA PREVIEW (Up to {samples_limit} Records) ---\n{samples_table}\n\n"
                )
                samples_f.flush()
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error auditing Overture file {filepath.name}: {e}")
                raise e

    logger.info(f"   ✅ Generated: {schema_file.as_posix()} & {samples_file.as_posix()}")
    return schema_file, samples_file


def audit_overture(
    release_override: Optional[str] = None,
    dataset_override: Optional[str] = None,
    samples_override: Optional[int] = None,
    config_override: Optional[Dict[str, Any]] = None
) -> List[Tuple[Path, Path]]:
    """
    [TOOL-DEVEX-03], [TOOL-AUDIT-00] & [GLOBAL-ARC-25] Orchestrates schema and vertical sample
    auditing across raw Overture Maps Parquet files in <overture_base_dir>/<release>/<dataset>/.
    """
    config: Dict[str, Any] = config_override if config_override is not None else load_config()

    try:
        overture_base_dir = Path(str(config["global.overture_base_dir"]))
        release_version = (
            release_override.strip()
            if release_override and release_override.strip()
            else str(config["ingest_overture_transit.overture_release"])
        )
        samples_limit = (
            max(1, int(samples_override))
            if samples_override is not None
            else max(1, int(config["global.audit_samples_limit"]))
        )
    except KeyError as e:
        logger.error(f"[GLOBAL-ARC-25] Missing required configuration key for Overture Audit: {e}")
        raise e

    release_dir = overture_base_dir / release_version
    target_datasets = _resolve_target_datasets(release_dir, dataset_override)

    conn = get_duckdb_connection(config, context_id="audit_overture")
    generated: List[Tuple[Path, Path]] = []
    try:
        for ds_dir in target_datasets:
            generated.append(audit_dataset_dir(conn, ds_dir, release_version, samples_limit))
    finally:
        conn.close()

    return generated


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="\033[96m%(levelname)s:\033[0m %(message)s")
    parser = argparse.ArgumentParser(description="Audit Raw Overture Maps Data Lake Parquets.")
    parser.add_argument("--release", type=str, default=None, help="Override Overture release version (e.g., 2026-10-15.0).")
    parser.add_argument("--dataset", type=str, default=None, help="Target a specific dataset folder (e.g., uccle_churchill).")
    parser.add_argument("--samples", type=int, default=None, help="Override number of vertical sample records.")
    args = parser.parse_args()

    audit_overture(
        release_override=args.release,
        dataset_override=args.dataset,
        samples_override=args.samples
    )