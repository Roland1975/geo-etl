# core/audit/utils_audit_txt.py
# VERSION ID: 01

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_audit_formatting import (
    _build_fast_schema_rows,
    _build_vertical_samples_table,
    _flatten_value,
    _hydrate_sparse_struct_arrays,
    _parse_struct_fields,
    get_top_level_struct_keys,
)
from core.utils.utils_execution import get_stage_dir_name, get_stage_run_dir
from core.utils.utils_stats import format_ascii_table

logger = logging.getLogger(__name__)

__all__ = [
    "format_ascii_table",
    "_parse_struct_fields",
    "get_top_level_struct_keys",
    "_build_fast_schema_rows",
    "_flatten_value",
    "_hydrate_sparse_struct_arrays",
    "_build_vertical_samples_table",
    "generate_txt_audit_step",
]


def _format_routing_block(active_cfg: Optional[Dict[str, Any]], run_name: str, dag_id: str) -> str:
    if active_cfg is None or f"{dag_id}.depends_on" not in active_cfg or not active_cfg[f"{dag_id}.depends_on"]:
        return ""
    lines = ["--- UPSTREAM DAG ROUTING ---"]
    for dep in active_cfg[f"{dag_id}.depends_on"]:
        load_k = f"{dag_id}.load_{dep}_current_run"
        if bool(active_cfg[load_k]) if load_k in active_cfg else True:
            lines.append(f"   -> {dep}: CURRENT RUN (data/runs/{run_name}/{get_stage_dir_name(active_cfg, dep)})")
        else:
            l_fb, u_fb = f"{dag_id}.fallback_{dep}_dir", f"{dep}.fallback_dir"
            fb = str(active_cfg[l_fb]) if l_fb in active_cfg else (str(active_cfg[u_fb]) if u_fb in active_cfg else "UNKNOWN")
            lines.append(f"   -> {dep}: FALLBACK ({fb})")
    return "\n".join(lines) + "\n\n"


def generate_txt_audit_step(
    run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection,
    parquet_files: List[Path], dag_id: str, config: Optional[Dict[str, Any]] = None
) -> Path:
    """[TOOL-AUDIT-00] Streams audit_schema_<dag_id>.txt and audit_samples_<dag_id>.txt directly to disk."""
    from config.settings import CONFIG
    active_cfg = config if config is not None else CONFIG
    samples_limit = max(1, int(active_cfg["global.audit_samples_limit"]))
    stage_dir = get_stage_run_dir(active_cfg, base_dir / "data" / "runs" / run_name, dag_id)
    stage_dir.mkdir(parents=True, exist_ok=True)
    schema_file, samples_file = stage_dir / f"audit_schema_{dag_id}.txt", stage_dir / f"audit_samples_{dag_id}.txt"
    if not parquet_files:
        return schema_file
    routing_block = _format_routing_block(active_cfg, run_name, dag_id)
    schema_header = (
        f"=== GEO ETL AUDIT REPORT ({dag_id}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n{routing_block}".rstrip()
        + "\n\n"
    )
    samples_header = f"=== GEO ETL SAMPLES REPORT ({dag_id}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n"

    with open(schema_file, "w", encoding="utf-8") as schema_f, open(samples_file, "w", encoding="utf-8") as samples_f:
        schema_f.write(schema_header)
        samples_f.write(samples_header)
        schema_f.flush()
        samples_f.flush()

        for filepath in parquet_files:
            rel_str = filepath.relative_to(base_dir).as_posix() if filepath.is_relative_to(base_dir) else filepath.name
            banner = "=" * 100 + f"\nFILE: {rel_str}\n" + "=" * 100
            try:
                str_path = filepath.as_posix()
                total_rows, schema_rows = _build_fast_schema_rows(conn, str_path)
                schema_f.write(
                    f"\n{banner}\nTOTAL ROWS: {total_rows:,}\n\n--- SCHEMA & NULL STATS ---\n"
                    f"{format_ascii_table(('Column Name', 'Column Type', 'Null %'), schema_rows)}\n\n"
                )
                schema_f.flush()

                samples_f.write(
                    f"\n{banner}\n\n--- VERTICAL DATA PREVIEW (Up to {samples_limit} Records) ---\n"
                    f"{_build_vertical_samples_table(conn, str_path, samples_limit=samples_limit)}\n\n"
                )
                samples_f.flush()
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error reading file {filepath.name} for TXT Audit: {e}")
                raise e

    return schema_file