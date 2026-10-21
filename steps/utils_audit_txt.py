# steps/utils_audit_txt.py
# VERSION ID: 10

import re
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import duckdb

from core.utils_stats import format_ascii_table
from steps.utils_execution import get_stage_dir_name, get_stage_run_dir

logger = logging.getLogger(__name__)


def get_top_level_struct_keys(struct_str: str) -> List[str]:
    match = re.match(r"^STRUCT\((.*)\)$", struct_str, flags=re.DOTALL)
    if not match:
        return []
    keys: List[str] = []
    current_segment: List[str] = []
    depth = 0
    for char in match.group(1):
        if char in ("(", "{", "["):
            depth += 1
        elif char in (")", "}", "]"):
            depth -= 1
        if char == "," and depth == 0:
            seg = "".join(current_segment).strip()
            k_match = re.match(r'^"?([a-zA-Z0-9_]+)"?\s+', seg) if seg else None
            if k_match:
                keys.append(k_match.group(1))
            current_segment = []
        else:
            current_segment.append(char)
    seg = "".join(current_segment).strip()
    k_match = re.match(r'^"?([a-zA-Z0-9_]+)"?\s+', seg) if seg else None
    if k_match:
        keys.append(k_match.group(1))
    return keys


def _build_fast_schema_rows(conn: duckdb.DuckDBPyConnection, str_path: str) -> Tuple[int, List[Tuple[str, ...]]]:
    """
    [TOOL-AUDIT-00] Zero-Pandas schema & null percentage extractor.
    Uses Parquet footer metadata on large files (>250k rows) to bypass full-table scans.
    """
    res_cnt = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
    total_rows = int(res_cnt[0]) if res_cnt and res_cnt[0] is not None else 0
    desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()

    if total_rows == 0:
        return 0, [(str(r[0]), str(r[1]), "0.00%") for r in desc_rows]

    if total_rows <= 250000:
        sum_rows = conn.execute(
            f"SELECT column_name, column_type, null_percentage FROM (SUMMARIZE SELECT * FROM read_parquet('{str_path}'))"
        ).fetchall()
        return total_rows, [(str(r[0]), str(r[1]), f"{float(r[2] or 0.0):.2f}%") for r in sum_rows]

    meta_rows = conn.execute(f"""
        SELECT
            split_part(path_in_schema, '.', 1) AS root_col,
            SUM(COALESCE(stats_null_count, 0)) AS null_cnt,
            SUM(COALESCE(num_values, 0)) AS val_cnt
        FROM parquet_metadata('{str_path}')
        GROUP BY root_col
    """).fetchall()
    null_map = {
        str(r[0]): (round((float(r[1]) * 100.0) / float(r[2]), 2) if r[2] and float(r[2]) > 0 else 0.0)
        for r in meta_rows
    }
    return total_rows, [(str(r[0]), str(r[1]), f"{null_map.get(str(r[0]), 0.0):.2f}%") for r in desc_rows]

def _flatten_value(prefix: str, val: Any, col_type: str = "") -> Dict[str, str]:
    """[TOOL-AUDIT-00] Recursively flattens STRUCT, STRUCT[], MAP, and scalar arrays into vertical rows."""
    if val is None:
        return {prefix: "<NULL>"}
    is_map = col_type.upper().startswith("MAP")
    if isinstance(val, dict):
        if is_map and set(val.keys()) == {"key", "value"} and isinstance(val.get("key"), list):
            val = dict(zip(val["key"], val["value"]))
        if not val:
            return {prefix: "{}"}
        keys = sorted(val.keys(), key=str) if is_map else list(val.keys())
        return {k: v for sub_k in keys for k, v in _flatten_value(f"{prefix}.{sub_k}", val[sub_k]).items()}
    if isinstance(val, (list, tuple)):
        if not val:
            return {prefix: "[]"}
        if any(isinstance(item, dict) for item in val if item is not None):
            out = {k: v for idx, item in enumerate(val[:5]) for k, v in _flatten_value(f"{prefix}[{idx}]", item).items()}
            if len(val) > 5:
                out[f"{prefix}[...]"] = f"+{len(val) - 5} more items"
            return out
        head = ", ".join(str(x) for x in val[:3])
        return {prefix: f"[{head}]" if len(val) <= 3 else f"[{head}, ...] ({len(val)} items)"}
    return {prefix: str(val)}
def _build_vertical_samples_table(
    conn: duckdb.DuckDBPyConnection,
    str_path: str,
    samples_limit: int = 2
) -> str:
    desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
    if not desc_rows:
        return format_ascii_table(("Field Path", "Record #1"), [])

    proj_exprs = [
        f"'<geom>' AS \"{r[0]}\"" if ("GEOMETRY" in str(r[1]).upper() or "BLOB" in str(r[1]).upper()) else f'"{r[0]}"'
        for r in desc_rows
    ]
    sample_records = conn.execute(
        f"SELECT {', '.join(proj_exprs)} FROM read_parquet('{str_path}') "
        f"USING SAMPLE reservoir({int(samples_limit)} ROWS) REPEATABLE (42)"
    ).fetchall()
    if not sample_records:
        return format_ascii_table(("Field Path", "Record #1"), [("<EMPTY_TABLE>", "-")])

    num_cols = max(1, len(sample_records))
    headers = ("Field Path", *[f"Record #{i}" for i in range(1, num_cols + 1)])
    rows_out: List[Tuple[str, ...]] = []

    for col_idx, (col_name, col_type, *_) in enumerate(desc_rows):
        c_name, c_type = str(col_name), str(col_type)
        flat_records = [_flatten_value(c_name, rec[col_idx], c_type) for rec in sample_records]
        ordered_keys: List[str] = []
        for flat_i in flat_records:
            for k in flat_i.keys():
                if k not in ordered_keys:
                    ordered_keys.append(k)
        for k in ordered_keys:
            rows_out.append((k, *[flat_i.get(k, "-") for flat_i in flat_records]))

    return format_ascii_table(headers, rows_out)


def _format_routing_block(active_cfg: Optional[Dict[str, Any]], run_name: str, dag_id: str) -> str:
    if active_cfg is None:
        return ""
    depends_key = f"{dag_id}.depends_on"
    depends_on = active_cfg[depends_key] if depends_key in active_cfg else []
    if not isinstance(depends_on, list) or not depends_on:
        return ""
    lines = ["--- UPSTREAM DAG ROUTING ---"]
    for dep in depends_on:
        load_key = f"{dag_id}.load_{dep}_current_run"
        use_curr = bool(active_cfg[load_key]) if load_key in active_cfg else True
        if use_curr:
            dep_dir_name = get_stage_dir_name(active_cfg, dep)
            lines.append(f"   -> {dep}: CURRENT RUN (data/runs/{run_name}/{dep_dir_name})")
        else:
            local_fb_key, upstream_fb_key = f"{dag_id}.fallback_{dep}_dir", f"{dep}.fallback_dir"
            fb_dir = (
                str(active_cfg[local_fb_key]) if local_fb_key in active_cfg
                else (str(active_cfg[upstream_fb_key]) if upstream_fb_key in active_cfg else "UNKNOWN")
            )
            lines.append(f"   -> {dep}: FALLBACK ({fb_dir})")
    return "\n".join(lines) + "\n\n"


def generate_txt_audit_step(
    run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection,
    parquet_files: List[Path], dag_id: str, config: Optional[Dict[str, Any]] = None
) -> Path:
    """[TOOL-AUDIT-00] Generates audit_schema_<dag_id>.txt and audit_samples_<dag_id>.txt."""
    active_cfg = config
    if active_cfg is None:
        from config.settings import CONFIG
        active_cfg = CONFIG
    samples_limit = max(1, int(active_cfg["global.audit_samples_limit"]))
    stage_dir = get_stage_run_dir(active_cfg, base_dir / "data" / "runs" / run_name, dag_id)
    stage_dir.mkdir(parents=True, exist_ok=True)
    schema_file, samples_file = stage_dir / f"audit_schema_{dag_id}.txt", stage_dir / f"audit_samples_{dag_id}.txt"
    if not parquet_files:
        logger.warning(f"No .parquet files found for stage {dag_id} TXT audit.")
        return schema_file

    logger.info(f"Starting Ultra-Light TXT Audit ({len(parquet_files)} files) for stage '{dag_id}'...")
    routing_block = _format_routing_block(active_cfg, run_name, dag_id)
    schema_lines = [f"=== GEO ETL AUDIT REPORT ({dag_id}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n{routing_block}".rstrip() + "\n"]
    samples_lines = [f"=== GEO ETL SAMPLES REPORT ({dag_id}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n"]

    for filepath in parquet_files:
        rel_str = filepath.relative_to(base_dir).as_posix() if filepath.is_relative_to(base_dir) else filepath.name
        banner = "=" * 100 + f"\nFILE: {rel_str}\n" + "=" * 100
        try:
            str_path = filepath.as_posix()
            total_rows, schema_rows = _build_fast_schema_rows(conn, str_path)
            schema_table = format_ascii_table(("Column Name", "Column Type", "Null %"), schema_rows)
            schema_lines.append(f"\n{banner}\nTOTAL ROWS: {total_rows:,}\n\n--- SCHEMA & NULL STATS ---\n{schema_table}\n")
            samples_table = _build_vertical_samples_table(conn, str_path, samples_limit=samples_limit)
            samples_lines.append(f"\n{banner}\n\n--- VERTICAL DATA PREVIEW (Up to {samples_limit} Records) ---\n{samples_table}\n")
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Error reading file {filepath.name} for TXT Audit: {e}")
            raise e

    schema_file.write_text("\n".join(schema_lines), encoding="utf-8")
    samples_file.write_text("\n".join(samples_lines), encoding="utf-8")
    return schema_file