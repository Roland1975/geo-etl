# tools/mixins/inspect_capsule/mixin_value_sample_comparator.py

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import pyarrow as pa
import pyarrow.parquet as pq

from core.engine import get_duckdb_connection

NATURAL_COMPOSITE_KEYS: Dict[str, Tuple[str, ...]] = {
    "super_magnet_features.parquet": ("h3_res12", "entity_role", "entity_id"),
    "res12_tt_edges.parquet": ("origin_res12", "target_res12", "mode"),
    "road_topology_res12.parquet": ("h3_res12", "class_prio", "segment_id"),
    "building_3d_bosa_res12.parquet": ("h3_res12", "h3_res9", "entity_id"),
}
_SPINE_PRIORITY_NAMES: Tuple[str, ...] = ("res12_tt_matrix.parquet", "super_magnet_index.parquet")
_COL_BATCH_SIZE = 50


class ValueSampleComparatorMixin:
    """[TOOL-DEVEX-06] Deterministic N-row h3_res12 value-by-value comparator with strict WHERE IN pushdown."""

    @staticmethod
    def select_deterministic_h3_res12_sample(
        conn: Any, common_tables: Mapping[str, Tuple[Path, Path]], sample_size: int = 100
    ) -> Tuple[Optional[str], List[int]]:
        if sample_size < 0:
            raise ValueError(f"[TOOL-DEVEX-06] [GLOBAL-ARC-27] Invalid sample_size={sample_size} (must be >= 0).")
        if sample_size == 0 or not common_tables:
            return None, []

        candidates: List[Tuple[int, str, Path, Path]] = []
        for rel_key in sorted(common_tables.keys()):
            new_p, ref_p = common_tables[rel_key]
            new_names = set(pq.read_schema(new_p.as_posix()).names)
            ref_names = set(pq.read_schema(ref_p.as_posix()).names)
            if "h3_res12" not in new_names or "h3_res12" not in ref_names:
                continue
            fname = Path(rel_key).name
            prio = _SPINE_PRIORITY_NAMES.index(fname) if fname in _SPINE_PRIORITY_NAMES else len(_SPINE_PRIORITY_NAMES)
            candidates.append((prio, rel_key, new_p, ref_p))

        if not candidates:
            return None, []
        candidates.sort(key=lambda item: (item[0], item[1]))
        _, spine_rel_key, spine_new, spine_ref = candidates[0]
        new_sql = spine_new.as_posix().replace("'", "''")
        ref_sql = spine_ref.as_posix().replace("'", "''")
        q_spine = (
            "SELECT a.h3_res12 FROM "
            f"(SELECT DISTINCT h3_res12 FROM read_parquet('{new_sql}') WHERE h3_res12 IS NOT NULL) a "
            f"SEMI JOIN (SELECT DISTINCT h3_res12 FROM read_parquet('{ref_sql}') WHERE h3_res12 IS NOT NULL) b "
            "USING (h3_res12) ORDER BY md5(CAST(a.h3_res12 AS VARCHAR)) ASC, a.h3_res12 ASC LIMIT ?"
        )
        rows = conn.execute(q_spine, [int(sample_size)]).fetchall()
        return spine_rel_key, [int(r[0]) for r in rows]

    @staticmethod
    def _compare_single_table_sample(
        conn: Any, rel_key: str, new_path: Path, ref_path: Path, sample_ids: Sequence[int]
    ) -> Optional[Dict[str, Any]]:
        sch_new = pq.read_schema(new_path.as_posix())
        sch_ref = pq.read_schema(ref_path.as_posix())
        new_names, ref_names = set(sch_new.names), set(sch_ref.names)
        if "h3_res12" in new_names and "h3_res12" in ref_names:
            key_col = "h3_res12"
        elif "origin_res12" in new_names and "origin_res12" in ref_names:
            key_col = "origin_res12"
        else:
            return None

        nat_keys = NATURAL_COMPOSITE_KEYS[new_path.name] if new_path.name in NATURAL_COMPOSITE_KEYS else ()
        join_keys = nat_keys if (nat_keys and all(k in new_names and k in ref_names for k in nat_keys)) else (key_col,)

        comp_cols: List[str] = []
        numeric_cols: set[str] = set()
        for field in sch_new:
            cname = field.name
            if cname in join_keys or cname not in ref_names or cname == "geometry":
                continue
            tn, tr = field.type, sch_ref.field(cname).type
            is_skip = (
                pa.types.is_nested(tn) or pa.types.is_binary(tn) or pa.types.is_large_binary(tn) or pa.types.is_fixed_size_binary(tn)
                or pa.types.is_nested(tr) or pa.types.is_binary(tr) or pa.types.is_large_binary(tr) or pa.types.is_fixed_size_binary(tr)
            )
            if is_skip:
                continue
            comp_cols.append(cname)
            n_num = (pa.types.is_integer(tn) or pa.types.is_floating(tn) or pa.types.is_decimal(tn)) and not pa.types.is_boolean(tn)
            r_num = (pa.types.is_integer(tr) or pa.types.is_floating(tr) or pa.types.is_decimal(tr)) and not pa.types.is_boolean(tr)
            if n_num and r_num:
                numeric_cols.add(cname)

        in_csv = ", ".join(str(int(x)) for x in sample_ids)
        proj_cols = list(join_keys) + comp_cols
        proj_sql = ", ".join(f'"{c.replace(chr(34), chr(34) * 2)}"' for c in proj_cols)
        part_sql = ", ".join(f'"{k.replace(chr(34), chr(34) * 2)}"' for k in join_keys)
        using_sql = f"{part_sql}, __cmp_rn"
        new_p_sql = new_path.as_posix().replace("'", "''")
        ref_p_sql = ref_path.as_posix().replace("'", "''")
        key_q = key_col.replace('"', '""')

        conn.execute(f'CREATE OR REPLACE TEMP TABLE _cmp_new AS SELECT {proj_sql}, ROW_NUMBER() OVER (PARTITION BY {part_sql} ORDER BY {part_sql}) AS __cmp_rn FROM read_parquet(\'{new_p_sql}\') WHERE "{key_q}" IN ({in_csv})')
        conn.execute(f'CREATE OR REPLACE TEMP TABLE _cmp_ref AS SELECT {proj_sql}, ROW_NUMBER() OVER (PARTITION BY {part_sql} ORDER BY {part_sql}) AS __cmp_rn FROM read_parquet(\'{ref_p_sql}\') WHERE "{key_q}" IN ({in_csv})')
        col_diffs: List[Dict[str, Any]] = []
        rows_compared = 0
        try:
            if not comp_cols:
                cnt_row = conn.execute(f"SELECT COUNT(*) FROM _cmp_new a FULL OUTER JOIN _cmp_ref b USING ({using_sql})").fetchone()
                rows_compared = int(cnt_row[0] or 0) if cnt_row else 0
            for idx in range(0, len(comp_cols), _COL_BATCH_SIZE):
                batch = comp_cols[idx : idx + _COL_BATCH_SIZE]
                exprs: List[str] = ["COUNT(*)"]
                for col in batch:
                    cq = f'"{col.replace(chr(34), chr(34) * 2)}"'
                    exprs.append(f"CASE WHEN COUNT(*) = 0 THEN 100.0 ELSE 100.0 * SUM(CASE WHEN a.{cq} IS NOT DISTINCT FROM b.{cq} THEN 1 ELSE 0 END) / COUNT(*) END")
                    exprs.append(f"100.0 * (COALESCE(AVG(CASE WHEN a.{cq} IS NULL THEN 1.0 ELSE 0.0 END), 0.0) - COALESCE(AVG(CASE WHEN b.{cq} IS NULL THEN 1.0 ELSE 0.0 END), 0.0))")
                    if col in numeric_cols:
                        exprs.append(f"COALESCE(MAX(CASE WHEN a.{cq} IS NOT NULL AND b.{cq} IS NOT NULL THEN ABS(CAST(a.{cq} AS DOUBLE) - CAST(b.{cq} AS DOUBLE)) END), 0.0)")
                        exprs.append(f"COALESCE(MAX(CASE WHEN a.{cq} IS NOT NULL AND b.{cq} IS NOT NULL THEN ABS(CAST(a.{cq} AS DOUBLE) - CAST(b.{cq} AS DOUBLE)) / GREATEST(ABS(CAST(b.{cq} AS DOUBLE)), 1e-9) END), 0.0)")
                row_vals = conn.execute(f"SELECT {', '.join(exprs)} FROM _cmp_new a FULL OUTER JOIN _cmp_ref b USING ({using_sql})").fetchone()
                if row_vals is None:
                    continue
                rows_compared, pos = int(row_vals[0] or 0), 1
                for col in batch:
                    exact_pct, null_delta = float(row_vals[pos]), float(row_vals[pos + 1])
                    pos += 2
                    if col in numeric_cols:
                        max_abs: Optional[float] = float(row_vals[pos])
                        max_rel: Optional[float] = float(row_vals[pos + 1])
                        pos += 2
                    else:
                        max_abs, max_rel = None, None
                    col_diffs.append({"table": rel_key, "column": col, "exact_match_pct": exact_pct, "max_abs_diff": max_abs, "max_rel_diff": max_rel, "null_rate_delta_pct": null_delta})
        finally:
            conn.execute("DROP TABLE IF EXISTS _cmp_new")
            conn.execute("DROP TABLE IF EXISTS _cmp_ref")

        if not col_diffs:
            return {"table": rel_key, "key_col": key_col, "join_keys": list(join_keys), "rows_compared": rows_compared, "cols_checked": 0, "worst_col": "-", "exact_match_pct": 100.0, "max_abs_diff": None, "max_rel_diff": None, "null_rate_delta_pct": 0.0, "column_diffs": []}
        worst = min(col_diffs, key=lambda d: (float(d["exact_match_pct"]), -(float(d["max_abs_diff"]) if d["max_abs_diff"] is not None else -1.0), str(d["column"])))
        num_abs = [float(d["max_abs_diff"]) for d in col_diffs if d["max_abs_diff"] is not None]
        num_rel = [float(d["max_rel_diff"]) for d in col_diffs if d["max_rel_diff"] is not None]
        worst_null = max(col_diffs, key=lambda d: abs(float(d["null_rate_delta_pct"])))
        return {"table": rel_key, "key_col": key_col, "join_keys": list(join_keys), "rows_compared": rows_compared, "cols_checked": len(col_diffs), "worst_col": str(worst["column"]), "exact_match_pct": min(float(d["exact_match_pct"]) for d in col_diffs), "max_abs_diff": max(num_abs) if num_abs else None, "max_rel_diff": max(num_rel) if num_rel else None, "null_rate_delta_pct": float(worst_null["null_rate_delta_pct"]), "column_diffs": col_diffs}

    def compare_value_samples_100_rows(
        self: Any,
        common_tables: Mapping[str, Tuple[Path, Path]],
        sample_size: int = 100,
        sample_ids: Optional[Sequence[int]] = None,
    ) -> Dict[str, Any]:
        conn = get_duckdb_connection(self.config, context_id="inspect_capsule_sample_cmp")
        try:
            if sample_ids is not None:
                spine_table: Optional[str] = "pinned_sample"
                resolved_ids: List[int] = [int(x) for x in sample_ids]
            else:
                spine_table, resolved_ids = self.select_deterministic_h3_res12_sample(conn, common_tables, sample_size=sample_size)
            table_results: List[Dict[str, Any]] = []
            divergent_columns: List[Dict[str, Any]] = []
            if resolved_ids:
                for rel_key in sorted(common_tables.keys()):
                    new_p, ref_p = common_tables[rel_key]
                    tbl_res = self._compare_single_table_sample(conn, rel_key, new_p, ref_p, resolved_ids)
                    if tbl_res is not None:
                        table_results.append(tbl_res)
                        divergent_columns.extend(cd for cd in tbl_res["column_diffs"] if float(cd["exact_match_pct"]) < 100.0)
            return {"spine_table": spine_table, "sample_size_requested": int(sample_size), "sample_size_actual": len(resolved_ids), "sample_h3_res12": resolved_ids, "tables": table_results, "divergent_columns": divergent_columns}
        finally:
            conn.close()

    @staticmethod
    def format_sample_comparison_table(sample_report: Mapping[str, Any]) -> Tuple[List[Tuple[str, ...]], List[Tuple[str, ...]]]:
        summary_rows: List[Tuple[str, ...]] = [
            (
                str(t["table"]), str(t["key_col"]), str(t["rows_compared"]), str(t["cols_checked"]),
                f"{float(t['exact_match_pct']):.2f}%",
                "-" if t["max_abs_diff"] is None else f"{float(t['max_abs_diff']):.6g}",
                "-" if t["max_rel_diff"] is None else f"{float(t['max_rel_diff']):.6g}",
                f"{float(t['null_rate_delta_pct']):+.2f}%", str(t["worst_col"]),
            )
            for t in sample_report["tables"]
        ]
        divergent_rows: List[Tuple[str, ...]] = [
            (
                str(d["table"]), str(d["column"]), f"{float(d['exact_match_pct']):.2f}%",
                "-" if d["max_abs_diff"] is None else f"{float(d['max_abs_diff']):.6g}",
                "-" if d["max_rel_diff"] is None else f"{float(d['max_rel_diff']):.6g}",
                f"{float(d['null_rate_delta_pct']):+.2f}%",
            )
            for d in sample_report["divergent_columns"]
        ]
        return summary_rows, divergent_rows
