# core/audit/utils_audit_txt.py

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
from core.utils.utils_dag_routing import get_dag_run_dir, infer_run_dag, resolve_run_dir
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


def _format_routing_block(
    active_cfg: Optional[Dict[str, Any]], run_name: str, dag_id: str
) -> str:
    dep_key = f"{dag_id}.depends_on"
    if active_cfg is None or dep_key not in active_cfg or not active_cfg[dep_key]:
        return ""
    run_dag = infer_run_dag(active_cfg, run_name) if "dags.registry" in active_cfg else None
    run_rel = f"data/runs/{run_dag}/{run_name}" if run_dag else f"data/runs/{run_name}"
    lines = ["--- UPSTREAM DAG ROUTING ---"]
    for dep in active_cfg[dep_key]:
        load_k = f"{dag_id}.load_{dep}_current_run"
        try:
            is_current = bool(active_cfg[load_k])
        except KeyError as e:
            raise KeyError(f"[GLOBAL-ARC-25] Missing routing strategy key: {load_k}") from e
        if is_current:
            s_dir = get_stage_dir_name(active_cfg, dep, dag_name=run_dag)
            lines.append(f"   -> {dep}: CURRENT RUN ({run_rel}/{s_dir})")
        else:
            r_id = f"{dag_id}.fallback_{dep}_run_id"
            l_fb, u_fb = f"{dag_id}.fallback_{dep}_dir", f"{dep}.fallback_dir"
            if r_id in active_cfg and str(active_cfg[r_id]).strip():
                raw_id = str(active_cfg[r_id]).strip()
                raw_p = Path(raw_id)
                if raw_p.exists():
                    fb = raw_id
                else:
                    base_r = Path(str(active_cfg["global.output_base_dir"]).strip().strip('"').strip("'"))
                    resolved_run = base_r / raw_id
                    if "dags.registry" in active_cfg:
                        try:
                            resolved_run = resolve_run_dir(active_cfg, run_override=raw_id, runs_base_dir=base_r)
                        except FileNotFoundError:
                            fb_dag = infer_run_dag(active_cfg, raw_id)
                            resolved_run = (base_r / fb_dag / Path(raw_id).name) if fb_dag else (base_r / raw_id)
                    cand_p = get_stage_run_dir(active_cfg, resolved_run, dep)
                    fb = (cand_p if cand_p.exists() else (resolved_run / dep)).as_posix()
            elif l_fb in active_cfg or u_fb in active_cfg:
                fb_p = Path(str(active_cfg[l_fb] if l_fb in active_cfg else active_cfg[u_fb]).strip().strip('"').strip("'"))
                if not fb_p.exists() and "dags.registry" in active_cfg:
                    inferred_dag = infer_run_dag(active_cfg, fb_p.parent.name)
                    if inferred_dag is not None:
                        try:
                            mig_run = resolve_run_dir(
                                active_cfg,
                                run_override=fb_p.parent.name,
                                runs_base_dir=fb_p.parent.parent,
                                dag_name=inferred_dag,
                            )
                            cand_m = mig_run / fb_p.name
                            if cand_m.exists():
                                fb_p = cand_m
                        except FileNotFoundError:
                            pass
                fb = fb_p.as_posix()
            else:
                raise KeyError(
                    f"[REG-GEN-SRC-01] Missing fallback directory key: {r_id}, {l_fb} or {u_fb}"
                )
            lines.append(f"   -> {dep}: FALLBACK ({fb})")
    return "\n".join(lines) + "\n\n"


def generate_txt_audit_step(
    run_name: str,
    base_dir: Path,
    conn: duckdb.DuckDBPyConnection,
    parquet_files: List[Path],
    dag_id: str,
    config: Optional[Dict[str, Any]] = None,
) -> Path:
    """[TOOL-AUDIT-00] Streams audit_schema_<dag_id>.txt and audit_samples_<dag_id>.txt to disk."""
    from config.settings import CONFIG
    active_cfg = config if config is not None else CONFIG
    samples_limit = int(active_cfg["global.audit_samples_limit"])
    max_sum_rows = int(active_cfg["global.audit_fast_summarize_max_rows"])
    max_struct_items = int(active_cfg["global.audit_struct_array_max_items"])
    if samples_limit < 1:
        raise ValueError(f"[TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_samples_limit must be >= 1, got {samples_limit}.")
    if max_sum_rows < 0:
        raise ValueError(f"[TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_fast_summarize_max_rows must be >= 0, got {max_sum_rows}.")
    if max_struct_items < 1:
        raise ValueError(f"[TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_struct_array_max_items must be >= 1, got {max_struct_items}.")
    runs_root = base_dir / "data" / "runs"
    run_dag = infer_run_dag(active_cfg, run_name) if "dags.registry" in active_cfg else None
    if "dags.registry" in active_cfg:
        try:
            run_root = resolve_run_dir(active_cfg, run_override=run_name, runs_base_dir=runs_root)
        except FileNotFoundError:
            run_root = (
                get_dag_run_dir(active_cfg, run_dag, run_name, runs_base_dir=runs_root)
                if run_dag is not None
                else (runs_root / run_name)
            )
    else:
        run_root = runs_root / run_name
    stage_dir = get_stage_run_dir(active_cfg, run_root, dag_id, dag_name=run_dag)
    stage_dir.mkdir(parents=True, exist_ok=True)
    schema_file = stage_dir / f"audit_schema_{dag_id}.txt"
    samples_file = stage_dir / f"audit_samples_{dag_id}.txt"
    if not parquet_files:
        return schema_file
    routing_block = _format_routing_block(active_cfg, run_name, dag_id)
    schema_header = (
        f"=== GEO ETL AUDIT REPORT ({dag_id}) ===\n"
        f"RUN: {run_name}\nFILES: {len(parquet_files)}\n\n{routing_block}".rstrip() + "\n\n"
    )
    samples_header = (
        f"=== GEO ETL SAMPLES REPORT ({dag_id}) ===\n"
        f"RUN: {run_name}\nFILES: {len(parquet_files)}\n\n"
    )

    with open(schema_file, "w", encoding="utf-8") as schema_f, open(
        samples_file, "w", encoding="utf-8"
    ) as samples_f:
        schema_f.write(schema_header)
        samples_f.write(samples_header)
        schema_f.flush()
        samples_f.flush()

        for filepath in parquet_files:
            rel_str = (
                filepath.relative_to(base_dir).as_posix()
                if filepath.is_relative_to(base_dir) else filepath.name
            )
            banner = "=" * 100 + f"\nFILE: {rel_str}\n" + "=" * 100
            try:
                str_path = filepath.as_posix()
                total_rows, schema_rows = _build_fast_schema_rows(
                    conn, str_path, max_summarize_rows=max_sum_rows
                )
                tbl_str = format_ascii_table(("Column Name", "Column Type", "Null %"), schema_rows)
                schema_f.write(
                    f"\n{banner}\nTOTAL ROWS: {total_rows:,}\n\n"
                    f"--- SCHEMA & NULL STATS ---\n{tbl_str}\n\n"
                )
                schema_f.flush()

                samples_tbl = _build_vertical_samples_table(
                    conn, str_path, samples_limit=samples_limit, max_struct_items=max_struct_items
                )
                samples_f.write(
                    f"\n{banner}\n\n"
                    f"--- VERTICAL DATA PREVIEW (Up to {samples_limit} Records) ---\n"
                    f"{samples_tbl}\n\n"
                )
                samples_f.flush()
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-27] Error reading {filepath.name} for TXT Audit: {e}")
                raise RuntimeError(
                    f"[GLOBAL-ARC-27] Error reading {filepath.name} for TXT Audit: {e}"
                ) from e
    return schema_file