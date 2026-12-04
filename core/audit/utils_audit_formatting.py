# core/audit/utils_audit_formatting.py

import re
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from config.settings import CONFIG
from core.utils.utils_stats import format_ascii_table


def _parse_struct_fields(type_str: str) -> List[Tuple[str, str]]:
    s = type_str.strip()
    if not s.upper().startswith("STRUCT(") or not s.endswith(")"):
        return []
    fields: List[Tuple[str, str]] = []
    buf: List[str] = []
    depth, in_q = 0, False
    for ch in s[7:-1] + ",":
        if ch == '"':
            in_q = not in_q
        elif not in_q:
            if ch in ("(", "{", "["):
                depth += 1
            elif ch in (")", "}", "]"):
                depth -= 1
            elif ch == "," and depth == 0:
                m = re.match(r'^"?([^"\s]+)"?\s+(.+)$', "".join(buf).strip(), flags=re.DOTALL)
                if m:
                    fields.append((m.group(1), m.group(2).strip()))
                buf = []
                continue
        buf.append(ch)
    return fields


def get_top_level_struct_keys(struct_str: str) -> List[str]:
    return [k for k, _ in _parse_struct_fields(struct_str)]


def _build_fast_schema_rows(
    conn: duckdb.DuckDBPyConnection, str_path: str, max_summarize_rows: Optional[int] = None
) -> Tuple[int, List[Tuple[str, ...]]]:
    """[TOOL-AUDIT-00] & [GLOBAL-ARC-25] Zero-Pandas schema & null percentage extractor."""
    resolved_max_rows = (
        int(max_summarize_rows)
        if max_summarize_rows is not None
        else int(CONFIG["global.audit_fast_summarize_max_rows"])
    )
    if resolved_max_rows < 0:
        raise ValueError(
            f"[TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_fast_summarize_max_rows must be >= 0, got {resolved_max_rows}."
        )
    esc_path = str_path.replace("'", "''")
    res_cnt = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{esc_path}')").fetchone()
    total_rows = int(res_cnt[0]) if res_cnt and res_cnt[0] is not None else 0
    desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{esc_path}')").fetchall()
    if total_rows == 0:
        return 0, [(str(r[0]), str(r[1]), "0.00%") for r in desc_rows]
    if total_rows <= resolved_max_rows:
        sum_rows = conn.execute(
            f"SELECT column_name, column_type, null_percentage FROM (SUMMARIZE SELECT * FROM read_parquet('{esc_path}'))"
        ).fetchall()
        return total_rows, [(str(r[0]), str(r[1]), f"{float(r[2] or 0.0):.2f}%") for r in sum_rows]

    meta_rows = conn.execute(f"""
        SELECT split_part(path_in_schema, '.', 1) AS root_col,
               SUM(COALESCE(stats_null_count, 0)) AS null_cnt, SUM(COALESCE(num_values, 0)) AS val_cnt
        FROM parquet_metadata('{esc_path}') GROUP BY root_col
    """).fetchall()
    null_map = {str(r[0]): (round((float(r[1]) * 100.0) / float(r[2]), 2) if r[2] and float(r[2]) > 0 else 0.0) for r in meta_rows}
    return total_rows, [(str(r[0]), str(r[1]), f"{null_map.get(str(r[0]), 0.0):.2f}%") for r in desc_rows]


def _flatten_value(prefix: str, val: Any, col_type: str = "", max_items: Optional[int] = None) -> Dict[str, str]:
    limit_items = int(max_items) if max_items is not None else int(CONFIG["global.audit_struct_array_max_items"])
    if limit_items < 1:
        raise ValueError(
            f"[TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_struct_array_max_items must be >= 1, got {limit_items}."
        )
    c_type, u_type = col_type.strip(), col_type.strip().upper()
    if u_type.startswith("STRUCT(") and c_type.endswith("[]"):
        el_t = c_type[:-2].strip()
        if isinstance(val, (list, tuple)) and val:
            out = {k: v for i, it in enumerate(val[:limit_items]) for k, v in _flatten_value(f"{prefix}[{i}]", it, el_t, max_items=limit_items).items()}
            return {**out, f"{prefix}[...]": f"... ({len(val)} items total)"} if len(val) > limit_items else out
        return _flatten_value(f"{prefix}[0]", None, el_t, max_items=limit_items)
    if u_type.startswith("STRUCT("):
        sub_f = dict(_parse_struct_fields(c_type))
        if val is None or (isinstance(val, dict) and not val):
            return {k: v for sk, st in sub_f.items() for k, v in _flatten_value(f"{prefix}.{sk}", None, st, max_items=limit_items).items()} if sub_f else {prefix: "<NULL>" if val is None else "{}"}
        if isinstance(val, dict):
            keys = list(dict.fromkeys([*sub_f.keys(), *(str(k) for k in val.keys())]))
            return {k: v for sk in keys for k, v in _flatten_value(f"{prefix}.{sk}", val.get(sk), sub_f.get(sk, ""), max_items=limit_items).items()}
    if val is None:
        return {prefix: "<NULL>"}
    if isinstance(val, dict):
        is_map = u_type.startswith("MAP")
        if is_map and set(val.keys()) == {"key", "value"} and isinstance(val.get("key"), list):
            val = dict(zip(val["key"], val["value"]))
        keys = sorted(val.keys(), key=str) if is_map else list(val.keys())
        return {k: v for sk in keys for k, v in _flatten_value(f"{prefix}.{sk}", val[sk], max_items=limit_items).items()} if val else {prefix: "{}"}
    if isinstance(val, (list, tuple)):
        if not val:
            return {prefix: "[]"}
        if any(isinstance(it, dict) for it in val if it is not None):
            out = {k: v for i, it in enumerate(val[:limit_items]) for k, v in _flatten_value(f"{prefix}[{i}]", it, max_items=limit_items).items()}
            return {**out, f"{prefix}[...]": f"... ({len(val)} items total)"} if len(val) > limit_items else out
        head = ", ".join(str(x) for x in val[:3])
        return {prefix: f"[{head}]" if len(val) <= 3 else f"[{head}, ...] ({len(val)} items)"}
    return {prefix: str(val)}


def _hydrate_sparse_struct_arrays(
    conn: duckdb.DuckDBPyConnection,
    str_path: str,
    desc_rows: List[Tuple[Any, ...]],
    records_matrix: List[List[Any]],
    samples_limit: int,
) -> None:
    esc_path = str_path.replace("'", "''")
    proj = ", ".join(f"'<geom>' AS \"{r[0]}\"" if ("GEOMETRY" in str(r[1]).upper() or "BLOB" in str(r[1]).upper()) else f'"{r[0]}"' for r in desc_rows)
    for col_idx, (col_name, col_type, *_) in enumerate(desc_rows):
        c_name, c_type = str(col_name), str(col_type).strip()
        targets: List[Tuple[str, Optional[str]]] = []
        if c_type.upper().startswith("STRUCT(") and c_type.endswith("[]"):
            targets.append((f'"{c_name}"', None))
        elif c_type.upper().startswith("STRUCT("):
            targets.extend(
                (f'"{c_name}"."{sk}"', sk)
                for sk, st in _parse_struct_fields(c_type)
                if st.strip().upper().startswith("STRUCT(") and st.strip().endswith("[]")
            )
        for sql_expr, sub_k in targets:
            cur = [
                (r[col_idx].get(sub_k) if isinstance(r[col_idx], dict) else None) if sub_k else r[col_idx]
                for r in records_matrix
            ]
            max_cur = max((len(v) for v in cur if v), default=0)
            if any(not v for v in cur) or max_cur <= 1:
                rich = conn.execute(
                    f"SELECT {proj} FROM read_parquet('{esc_path}') "
                    f"WHERE {sql_expr} IS NOT NULL AND len({sql_expr}) > 0 "
                    f"ORDER BY len({sql_expr}) DESC LIMIT {int(samples_limit)}"
                ).fetchall()
                for i in range(len(records_matrix)):
                    if rich and not cur[i] and i < len(rich):
                        records_matrix[i] = list(rich[i])
                r0_val = (
                    (rich[0][col_idx].get(sub_k) if isinstance(rich[0][col_idx], dict) else None)
                    if (rich and sub_k)
                    else (rich[0][col_idx] if rich else None)
                )
                if r0_val and len(r0_val) > max_cur:
                    records_matrix[0] = list(rich[0])


def _build_vertical_samples_table(
    conn: duckdb.DuckDBPyConnection,
    str_path: str,
    samples_limit: Optional[int] = None,
    max_struct_items: Optional[int] = None,
) -> str:
    resolved_limit = (
        int(samples_limit) if samples_limit is not None else int(CONFIG["global.audit_samples_limit"])
    )
    if resolved_limit < 1:
        raise ValueError(
            f"[TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_samples_limit must be >= 1, got {resolved_limit}."
        )
    resolved_max_items = (
        int(max_struct_items)
        if max_struct_items is not None
        else int(CONFIG["global.audit_struct_array_max_items"])
    )
    if resolved_max_items < 1:
        raise ValueError(
            f"[TOOL-AUDIT-00] [GLOBAL-ARC-25] global.audit_struct_array_max_items must be >= 1, got {resolved_max_items}."
        )
    esc_path = str_path.replace("'", "''")
    desc_rows = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{esc_path}')").fetchall()
    if not desc_rows:
        return format_ascii_table(("Field Path", "Record #1"), [])
    proj = [f"'<geom>' AS \"{r[0]}\"" if ("GEOMETRY" in str(r[1]).upper() or "BLOB" in str(r[1]).upper()) else f'"{r[0]}"' for r in desc_rows]
    sample_records = conn.execute(
        f"SELECT {', '.join(proj)} FROM read_parquet('{esc_path}') USING SAMPLE reservoir({resolved_limit} ROWS) REPEATABLE (42)"
    ).fetchall()
    if not sample_records:
        return format_ascii_table(("Field Path", "Record #1"), [("<EMPTY_TABLE>", "-")])
    matrix = [list(rec) for rec in sample_records]
    _hydrate_sparse_struct_arrays(conn, str_path, desc_rows, matrix, resolved_limit)
    headers = ("Field Path", *[f"Record #{i}" for i in range(1, len(matrix) + 1)])
    rows_out: List[Tuple[str, ...]] = []
    for col_idx, (col_name, col_type, *_) in enumerate(desc_rows):
        flats = [_flatten_value(str(col_name), rec[col_idx], str(col_type), max_items=resolved_max_items) for rec in matrix]
        for k in dict.fromkeys(k for fl in flats for k in fl.keys()):
            rows_out.append((k, *[fl.get(k, "-") for fl in flats]))
    return format_ascii_table(headers, rows_out)