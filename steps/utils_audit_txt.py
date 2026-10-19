# steps/utils_audit_txt.py
# VERSION ID: 04

import re
import duckdb
import logging
import pandas as pd
from pathlib import Path
from typing import Dict, Any, List, Optional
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


def _build_fast_schema_summary_df(conn: duckdb.DuckDBPyConnection, str_path: str) -> pd.DataFrame:
    """
    [TOOL-AUDIT-00] Ultra-fast schema & null percentage extractor.
    Uses Parquet footer metadata on large files (>250k rows) to bypass full-table quantile scans.
    """
    res_cnt = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
    total_rows = int(res_cnt[0]) if res_cnt and res_cnt[0] is not None else 0

    if total_rows <= 250000:
        summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{str_path}');").df()
        columns_to_keep = ["column_name", "column_type", "null_percentage"]
        return summary_df[[c for c in columns_to_keep if c in summary_df.columns]]

    desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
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

    records = []
    for col_name, col_type, *_ in desc_rows:
        c_str = str(col_name)
        records.append({
            "column_name": c_str,
            "column_type": str(col_type),
            "null_percentage": null_map.get(c_str, 0.0)
        })
    return pd.DataFrame(records)


def generate_txt_audit_step(
    run_name: str,
    base_dir: Path,
    conn: duckdb.DuckDBPyConnection,
    parquet_files: List[Path],
    dag_id: str,
    config: Optional[Dict[str, Any]] = None
) -> Path:
    """
    [TOOL-AUDIT-00] Generates an ultra-light TXT representation of the Semantic Audit for a specific DAG stage.
    [REG-GEN-SRC-01] Includes explicit Upstream DAG & Fallback routing representation.
    [GLOBAL-ARC-25] Uses strict dictionary membership checks (Zero permissive .get()).
    Dynamically excludes GEOMETRY and BLOB columns to prevent terminal I/O saturation.
    """
    active_cfg = config
    if active_cfg is None:
        try:
            from config.settings import CONFIG
            active_cfg = CONFIG
        except Exception:
            active_cfg = None

    run_dir = base_dir / "data" / "runs" / run_name
    stage_dir = get_stage_run_dir(active_cfg, run_dir, dag_id)
    stage_dir.mkdir(parents=True, exist_ok=True)

    output_file = stage_dir / f"audit_{dag_id}.txt"

    if not parquet_files:
        logger.warning(f"No .parquet files found for stage {dag_id} TXT audit.")
        return output_file

    logger.info(f"📄 Starting Ultra-Light TXT Audit ({len(parquet_files)} files) for stage '{dag_id}'...")

    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL AUDIT REPORT ({dag_id}) ===\nRUN: {run_name}\nFILES: {len(parquet_files)}\n\n")

        if active_cfg is not None:
            depends_key = f"{dag_id}.depends_on"
            depends_on = active_cfg[depends_key] if depends_key in active_cfg else []
            if isinstance(depends_on, list) and depends_on:
                f.write("--- 🔗 UPSTREAM DAG ROUTING ---\n")
                for dep in depends_on:
                    load_key = f"{dag_id}.load_{dep}_current_run"
                    use_curr = bool(active_cfg[load_key]) if load_key in active_cfg else True
                    if use_curr:
                        dep_dir_name = get_stage_dir_name(active_cfg, dep)
                        f.write(f"   -> {dep}: CURRENT RUN (data/runs/{run_name}/{dep_dir_name})\n")
                    else:
                        local_fb_key = f"{dag_id}.fallback_{dep}_dir"
                        upstream_fb_key = f"{dep}.fallback_dir"
                        if local_fb_key in active_cfg:
                            fb_dir = str(active_cfg[local_fb_key])
                        elif upstream_fb_key in active_cfg:
                            fb_dir = str(active_cfg[upstream_fb_key])
                        else:
                            fb_dir = "UNKNOWN"
                        f.write(f"   -> {dep}: FALLBACK ({fb_dir})\n")
                f.write("\n")

        for filepath in parquet_files:
            try:
                relative_path_str = filepath.relative_to(base_dir).as_posix()
            except ValueError:
                relative_path_str = filepath.name

            f.write("=" * 100 + "\n" + f"📁 FILE: {relative_path_str}\n" + "=" * 100 + "\n\n")

            try:
                str_path = filepath.as_posix()
                f.write("--- 📊 SCHEMA & NULL STATS ---\n")
                summary_df = _build_fast_schema_summary_df(conn, str_path)
                f.write(summary_df.to_string(index=False) + "\n\n")

                desc_df = conn.sql(f"DESCRIBE SELECT * FROM read_parquet('{str_path}');").fetchall()
                safe_cols = [
                    f'"{r[0]}"'
                    for r in desc_df
                    if "GEOMETRY" not in str(r[1]).upper() and "BLOB" not in str(r[1]).upper()
                ]

                f.write("--- 🎲 DATA PREVIEW (2 Random Rows) ---\n")
                if safe_cols:
                    sample_df = conn.sql(
                        f"SELECT {', '.join(safe_cols)} FROM read_parquet('{str_path}') LIMIT 2;"
                    ).df()
                    sample_df = sample_df.dropna(axis=1, how="all")
                    for col in sample_df.columns:
                        sample_df[col] = sample_df[col].astype(str).str.slice(0, 40)
                    f.write(sample_df.to_string(index=False) + "\n\n\n")
                else:
                    f.write("Empty DataFrame\nColumns: []\nIndex: []\n\n\n")
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error reading file {filepath.name} for TXT Audit: {e}")
                raise e

    return output_file