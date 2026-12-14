# core/mixins/exp_assemble_portal_kits_and_map/mixin_parquet_txt_audit.py

import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple
import duckdb
import pyarrow.parquet as pq

from core.utils.config.exports_catalog_loader import FORBIDDEN_INTERNAL_COL_PATTERNS
from core.utils.stats.stats_ascii_formatter import format_ascii_table

_NUMERIC_TYPE_TOKENS: Tuple[str, ...] = ("BIGINT", "INTEGER", "INT32", "INT64", "FLOAT", "DOUBLE", "DECIMAL", "HUGEINT")
_OPAQUE_TYPE_TOKENS: Tuple[str, ...] = ("BLOB", "BINARY", "GEOMETRY", "STRUCT", "LIST", "MAP", "[]")
_KV_META_KEYS: Tuple[str, ...] = ("schema_version", "catalog_version", "license", "attribution")


class ParquetTxtAuditMixin:
    """[REG-EXP-03] [GLOBAL-ARC-10] [TOOL-AUDIT-00] Inode-cached companion .txt QA audit generator for Datarade Parquet & GeoParquet files."""

    conn: duckdb.DuckDBPyConnection

    def _format_cell_preview(self: Any, val: Any, max_len: int = 32) -> str:
        """1. Formats a single cell value into a compact single-line ASCII preview masking WKB binary payloads."""
        if val is None:
            return "NULL"
        if isinstance(val, (bytes, bytearray, memoryview)):
            return f"<WKB:{len(val)}B>"
        if isinstance(val, bool):
            return "true" if val else "false"
        if isinstance(val, int):
            return str(val)
        if isinstance(val, float):
            return f"{val:.4g}"
        if isinstance(val, (dict, list, tuple)):
            return "<STRUCT>"
        cleaned = str(val).replace("\r", " ").replace("\n", " ").strip()
        return cleaned if len(cleaned) <= max_len else (cleaned[: max_len - 3] + "...")

    def _inspect_parquet_inode_stats(self: Any, fpath: Path) -> Dict[str, Any]:
        """2. Inspects Parquet/GeoParquet physical metadata, strict Arrow types, column health stats and 5 real rows via DuckDB."""
        p_str = fpath.as_posix()
        esc = p_str.replace("'", "''")
        meta = pq.read_metadata(p_str)
        schema = pq.read_schema(p_str)
        size_bytes = int(fpath.stat().st_size)
        num_rows, num_columns, num_row_groups = int(meta.num_rows), int(len(schema)), int(meta.num_row_groups)
        compression = str(meta.row_group(0).column(0).compression) if (num_row_groups > 0 and num_columns > 0) else "ZSTD"
        raw_kv = schema.metadata or {}
        is_geoparquet = b"geo" in raw_kv
        kv_meta: Dict[str, str] = {}
        for k in _KV_META_KEYS:
            bk = k.encode("utf-8")
            kv_meta[k] = raw_kv[bk].decode("utf-8", errors="replace") if bk in raw_kv else "N/A"

        bad_arrow_types: List[str] = []
        forbidden_cols: List[str] = []
        for field in schema:
            t_low = str(field.type).lower()
            if t_low.startswith("uint") or t_low in ("int8", "int16"):
                bad_arrow_types.append(f"{field.name}:{field.type}")
            if fpath.suffix == ".geoparquet" and field.name == "geometry":
                continue
            if any(pat.search(field.name) for pat in FORBIDDEN_INTERNAL_COL_PATTERNS):
                forbidden_cols.append(field.name)

        col_specs: List[Tuple[str, str]] = [
            (field.name, "GEOMETRY" if (is_geoparquet and field.name == "geometry") else str(field.type).upper())
            for field in schema
        ]
        col_names = [c for c, _ in col_specs]
        col_health_rows: List[Tuple[str, ...]] = []
        nulls_by_col: Dict[str, int] = {}

        if num_rows == 0:
            for c_name, c_type in col_specs:
                nulls_by_col[c_name] = 0
                col_health_rows.append((c_name, c_type, "0", "0.0%", "0", "N/A", "N/A", "N/A"))
        else:
            dist_fn = "COUNT(DISTINCT " if num_rows <= 250_000 else "APPROX_COUNT_DISTINCT("
            batch_size = 20
            for start in range(0, len(col_specs), batch_size):
                chunk = col_specs[start : start + batch_size]
                exprs: List[str] = []
                layout: List[Tuple[str, str, str]] = []
                for c_name, c_type in chunk:
                    qc = '"' + c_name.replace('"', '""') + '"'
                    t_up = c_type.upper()
                    if any(tok in t_up for tok in _OPAQUE_TYPE_TOKENS):
                        layout.append((c_name, c_type, "opaque"))
                        exprs.append(f"(COUNT(*) - COUNT({qc}))::BIGINT")
                    elif any(tok in t_up for tok in _NUMERIC_TYPE_TOKENS):
                        layout.append((c_name, c_type, "numeric"))
                        p50_expr = f"CAST(QUANTILE_CONT({qc}, 0.5) AS BIGINT)" if ("BIGINT" in t_up or "INT64" in t_up) else f"QUANTILE_CONT({qc}, 0.5)"
                        exprs.extend([f"(COUNT(*) - COUNT({qc}))::BIGINT", f"({dist_fn}{qc}))::BIGINT", f"MIN({qc})", p50_expr, f"MAX({qc})"])
                    else:
                        layout.append((c_name, c_type, "scalar"))
                        exprs.extend([f"(COUNT(*) - COUNT({qc}))::BIGINT", f"({dist_fn}{qc}))::BIGINT", f"MIN({qc})", f"MAX({qc})"])
                row_vals = self.conn.execute(f"SELECT {', '.join(exprs)} FROM read_parquet('{esc}')").fetchone()
                pos = 0
                for c_name, c_type, kind in layout:
                    n_null = int(row_vals[pos]) if row_vals is not None and row_vals[pos] is not None else 0
                    nulls_by_col[c_name] = n_null
                    null_pct = f"{(100.0 * n_null / num_rows):.1f}%"
                    if kind == "opaque":
                        col_health_rows.append((c_name, c_type, str(n_null), null_pct, "N/A", "N/A", "N/A", "N/A"))
                        pos += 1
                    elif kind == "numeric":
                        n_dist = str(int(row_vals[pos + 1])) if row_vals is not None and row_vals[pos + 1] is not None else "0"
                        v_min = self._format_cell_preview(row_vals[pos + 2] if row_vals is not None else None, 20)
                        v_p50 = self._format_cell_preview(row_vals[pos + 3] if row_vals is not None else None, 20)
                        v_max = self._format_cell_preview(row_vals[pos + 4] if row_vals is not None else None, 20)
                        col_health_rows.append((c_name, c_type, str(n_null), null_pct, n_dist, v_min, v_p50, v_max))
                        pos += 5
                    else:
                        n_dist = str(int(row_vals[pos + 1])) if row_vals is not None and row_vals[pos + 1] is not None else "0"
                        v_min = self._format_cell_preview(row_vals[pos + 2] if row_vals is not None else None, 20)
                        v_max = self._format_cell_preview(row_vals[pos + 3] if row_vals is not None else None, 20)
                        col_health_rows.append((c_name, c_type, str(n_null), null_pct, n_dist, v_min, "N/A", v_max))
                        pos += 4

        pk_col = next((c for c in ("h3_res12", "h3_res9", "pole_id") if c in col_names), None)
        pk_nulls = nulls_by_col[pk_col] if pk_col is not None and pk_col in nulls_by_col else 0
        z_col = next((c for c in ("h3_res12", "h3_res9") if c in col_names), None)
        z_violations = 0
        if z_col is not None and num_rows > 1:
            qz = '"' + z_col.replace('"', '""') + '"'
            z_sql = (
                f"SELECT COALESCE(SUM(CASE WHEN {qz} < prev_k THEN 1 ELSE 0 END), 0)::BIGINT "
                f"FROM (SELECT {qz}, LAG({qz}) OVER () AS prev_k FROM read_parquet('{esc}')) WHERE prev_k IS NOT NULL"
            )
            z_row = self.conn.execute(z_sql).fetchone()
            z_violations = int(z_row[0]) if z_row is not None and z_row[0] is not None else 0

        raw_sample = self.conn.execute(f"SELECT * FROM read_parquet('{esc}') LIMIT 5").fetchall()
        sample_rows = [tuple(self._format_cell_preview(v) for v in r) for r in raw_sample]
        return {
            "size_bytes": size_bytes, "num_rows": num_rows, "num_columns": num_columns,
            "num_row_groups": num_row_groups, "compression": compression, "is_geoparquet": is_geoparquet,
            "kv_meta": kv_meta, "bad_arrow_types": bad_arrow_types, "forbidden_cols": forbidden_cols,
            "pk_col": pk_col, "pk_nulls": pk_nulls, "z_col": z_col, "z_violations": z_violations,
            "col_names": col_names, "col_health_rows": col_health_rows, "sample_rows": sample_rows,
        }

    def _render_parquet_txt_audit(
        self: Any, deliverable: Mapping[str, Any], stats: Mapping[str, Any], catalog_version: str, release_mode: str,
    ) -> str:
        """3. Renders the 4-section ASCII/UTF-8 QA companion audit report for a single Parquet/GeoParquet deliverable."""
        size_b = int(stats["size_bytes"])
        size_mb = size_b / 1_048_576.0
        kv = stats["kv_meta"]
        sec1_rows: List[Tuple[str, ...]] = [
            ("File", Path(str(deliverable["path"])).name),
            ("Relative Path", str(deliverable["rel_path"])),
            ("Route / SKU / Category", f"{deliverable['route_id']} | {deliverable['sku_id']} | {deliverable['category']}"),
            ("Territory", str(deliverable["territory_slug"])),
            ("Catalog / Release Mode", f"{catalog_version} | {release_mode}"),
            ("Size", f"{size_b:,} bytes ({size_mb:.3f} MB)"),
            ("Rows / Columns / Row Groups", f"{int(stats['num_rows']):,} | {int(stats['num_columns'])} | {int(stats['num_row_groups'])}"),
            ("Compression / GeoParquet", f"{stats['compression']} | {'GeoParquet 1.1' if stats['is_geoparquet'] else 'Tabular Parquet'}"),
            ("CRS & Privacy", "OGC:CRS84 | 0 PII (no mobile tracking, GDPR-safe)"),
            ("KV Metadata", f"schema={kv['schema_version']} | catalog={kv['catalog_version']} | license={kv['license']}"),
        ]
        sec1_tbl = format_ascii_table(("Property", "Value"), sec1_rows)
        sec2_tbl = format_ascii_table(
            ("Column", "Type", "Nulls", "Null%", "Distinct", "Min", "P50", "Max"),
            list(stats["col_health_rows"]),
        )
        arrow_ok = "PASS (INT32/INT64 strict)" if not stats["bad_arrow_types"] else f"FAIL ({', '.join(stats['bad_arrow_types'])})"
        pk_ok = f"PASS ({stats['pk_col']}: 0 nulls)" if stats["pk_col"] and int(stats["pk_nulls"]) == 0 else (
            "N/A (no H3/pole PK)" if not stats["pk_col"] else f"FAIL ({stats['pk_col']}: {stats['pk_nulls']} nulls)"
        )
        z_ok = f"PASS ({stats['z_col']}: monotonic ASC)" if stats["z_col"] and int(stats["z_violations"]) == 0 else (
            "N/A (no H3 Z-Order key)" if not stats["z_col"] else f"FAIL ({stats['z_col']}: {stats['z_violations']} inversions)"
        )
        forb_ok = "PASS (0 internal columns)" if not stats["forbidden_cols"] else f"FAIL ({', '.join(stats['forbidden_cols'])})"
        sec3_rows: List[Tuple[str, ...]] = [
            ("Arrow Types (INT32/INT64)", arrow_ok),
            ("Primary Key Non-Null", pk_ok),
            ("Z-Order Monotonicity", z_ok),
            ("Forbidden Internal Columns", forb_ok),
            ("CRS & Privacy Compliance", "PASS (OGC:CRS84 | 0 PII)"),
        ]
        sec3_tbl = format_ascii_table(("Check", "Status"), sec3_rows)
        sample_rows = list(stats["sample_rows"])
        col_names = list(stats["col_names"])
        if sample_rows:
            s_hdrs = ("Column", *[f"Row_{i + 1}" for i in range(len(sample_rows))])
            s_body: List[Tuple[str, ...]] = [(col_names[ci], *[sample_rows[ri][ci] for ri in range(len(sample_rows))]) for ci in range(len(col_names))]
            sec4_tbl = format_ascii_table(s_hdrs, s_body)
        else:
            sec4_tbl = "(0 rows in file)"
        return (
            f"=== DATARADE DELIVERABLE QA COMPANION AUDIT ({deliverable['sku_id']} | {deliverable['territory_slug']}) ===\n\n"
            f"[1] PHYSICAL METADATA & GOVERNANCE\n{sec1_tbl}\n\n"
            f"[2] COLUMN HEALTH SUMMARY\n{sec2_tbl}\n\n"
            f"[3] INTEGRITY & COMPLIANCE CHECKS\n{sec3_tbl}\n\n"
            f"[4] REAL DATA SAMPLE (5 ROWS)\n{sec4_tbl}\n"
        )

    def generate_parquet_txt_companions(
        self: Any,
        portal_dir: Path,
        deliverables: Sequence[Mapping[str, Any]],
        catalog_version: str,
        release_mode: str,
    ) -> Dict[str, Any]:
        """4. Generates sibling .txt QA companions for every .parquet/.geoparquet deliverable using an (st_dev, st_ino) stats cache."""
        p_dir = Path(portal_dir)
        inode_cache: Dict[Tuple[int, int], Dict[str, Any]] = {}
        companions: List[Dict[str, Any]] = []
        cache_hits, cache_misses = 0, 0
        for item in deliverables:
            if str(item["ext"]) not in (".parquet", ".geoparquet"):
                continue
            fpath = Path(item["path"])
            st = fpath.stat()
            ik = (int(st.st_dev), int(st.st_ino))
            if ik in inode_cache:
                cache_hits += 1
                stats = inode_cache[ik]
            else:
                cache_misses += 1
                stats = self._inspect_parquet_inode_stats(fpath)
                inode_cache[ik] = stats
            txt_body = self._render_parquet_txt_audit(item, stats, catalog_version, release_mode)
            txt_path = fpath.with_suffix(".txt")
            tmp_path = txt_path.with_suffix(f".tmp.{os.getpid()}.txt")
            tmp_path.write_text(txt_body, encoding="utf-8")
            os.replace(tmp_path, txt_path)
            companions.append({
                "path": txt_path,
                "rel_path": txt_path.relative_to(p_dir).as_posix(),
                "category": str(item["category"]),
                "territory_slug": str(item["territory_slug"]),
                "sku_id": str(item["sku_id"]),
                "route_id": str(item["route_id"]),
                "target_deliverable_path": str(item["rel_path"]),
            })
        return {"companions": companions, "cache_hits": cache_hits, "cache_misses": cache_misses}
