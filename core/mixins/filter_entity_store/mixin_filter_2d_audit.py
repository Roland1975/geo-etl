# core/mixins/filter_entity_store/mixin_filter_2d_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.utils.utils_stats import format_ascii_table

_FILTER_AUDIT_SQL = Path("core/sql/filter_entity_store/02_filter_2d_audit.sql")


class FilterEntityStoreAuditMixin:
    """
    [REG-FLT-SEM-01], [REG-FLT-DEDUP-01] & [GLOBAL-ARC-43] Loads filter_entity_store_cfg.csv
    and emits audit_filter_2d_cross_matrix.parquet + 01_report_2d_dim1_dim2_cross_matrix.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_filter_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        if getattr(self, "_filter_cfg_cache", None) is None:
            cfg_key = "filter_entity_store.filter_cfg_csv"
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/filter_entity_store_cfg.csv"
            self._filter_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_filter_store"
            )
        return self._filter_cfg_cache

    def _compute_filter_probes(self: Any, exported_map: Dict[str, Path]) -> List[Tuple[str, ...]]:
        probes: List[Tuple[str, ...]] = []
        dedup_clusters, dedup_siblings = 0, 0
        for sk in ("addresses_address", "places_place", "transit_stop"):
            if sk in exported_map:
                row = self.conn.execute(
                    f"SELECT COUNT(*) FILTER (WHERE len(siblings_ids) > 0), COALESCE(SUM(len(siblings_ids)), 0) "
                    f"FROM read_parquet('{exported_map[sk].as_posix()}')"
                ).fetchone() or (0, 0)
                dedup_clusters += int(row[0])
                dedup_siblings += int(row[1])
        probes.append(("PROBE_ANTI_STACKING_DEDUP", f"clusters={dedup_clusters:,}, merged_siblings={dedup_siblings:,}", "OK"))

        if "buildings_building" in exported_map:
            b_row = self.conn.execute(
                f"SELECT COUNT(DISTINCT entity_id), COUNT(DISTINCT entity_id) FILTER (WHERE misc.subtype IS NULL) "
                f"FROM read_parquet('{exported_map['buildings_building'].as_posix()}')"
            ).fetchone() or (0, 0)
            tot_b, null_b = int(b_row[0]), int(b_row[1])
            pct_n = round((null_b * 100.0) / tot_b, 2) if tot_b > 0 else 0.0
            probes.append(("PROBE_BUILDINGS_NULL_SUBTYPE", f"{null_b:,}/{tot_b:,} ({pct_n:.2f}% <NULL> kept)", "OK"))
        else:
            probes.append(("PROBE_BUILDINGS_NULL_SUBTYPE", "0 (buildings_building not exported)", "SKIPPED"))
        return probes

    def generate_filter_2d_audit_report(
        self: Any, out_dir: Path, exported_files: List[Path]
    ) -> Tuple[Path, Path]:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        mat_pq = reports_dir / "audit_filter_2d_cross_matrix.parquet"
        report_txt = reports_dir / "01_report_2d_dim1_dim2_cross_matrix.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])
        cfg_rows = self.get_filter_cfg()

        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_filter_2d_cross_matrix ("
            "schema_key VARCHAR, dim1_val VARCHAR, dim2_val VARCHAR, fragments_cnt BIGINT, "
            "distinct_entities BIGINT, unpacked_with_siblings BIGINT, pct_entities DOUBLE, cum_pct DOUBLE)"
        )
        sql_tpl = _FILTER_AUDIT_SQL.read_text(encoding="utf-8")
        exported_map = {p.stem: p for p in exported_files if p.exists()}
        for sk, pq_path in sorted(exported_map.items()):
            row_cfg = cfg_rows.get(sk, {})
            d1_raw = row_cfg.get("filter_in_dim1", "") or "NULL"
            d2_raw = row_cfg.get("preserve_dim2", "") or "NULL"
            pq_s = pq_path.as_posix()
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM read_parquet('{pq_s}')").fetchone()
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            d1_e = d1_raw if (d1_raw.startswith("misc.") and d1_raw[5:] in m_keys) else "NULL"
            d2_e = d2_raw if (d2_raw.startswith("misc.") and d2_raw[5:] in m_keys) else "NULL"
            self.conn.execute(
                self.render_sql(sql_tpl, pq_str=pq_s, schema_key=sk, dim1_expr=d1_e, dim2_expr=d2_e)
            )

        self.conn.execute(
            f"COPY (SELECT * FROM tmp_filter_2d_cross_matrix ORDER BY schema_key, distinct_entities DESC, dim1_val, dim2_val) "
            f"TO '{mat_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        rows = self.conn.execute(f"SELECT * FROM read_parquet('{mat_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{int(r[4]):,}", f"{int(r[5]):,}", f"{float(r[6]):.2f}%", f"{float(r[7]):.2f}%")
            for r in rows
        ]
        t1_str = format_ascii_table(
            ("Schema Key", "Dim 1 (Filter)", "Dim 2 (Preserve)", "Fragments", "Entities", "Unpacked (+Sibs)", "Entities %", "Cum %"),
            t1_rows or [("-", "<NULL>", "<NULL>", "0", "0", "0", "0.00%", "0.00%")],
        )
        t2_str = format_ascii_table(("Probe Name", "Diagnostic Metric", "Status"), self._compute_filter_probes(exported_map))
        report_txt.write_text(
            "\n".join([
                "=" * 115, "REPORT 01 — 2D SEMANTIC CROSS-MATRIX (DIM1 x DIM2) & ANTI-STACKING AUDIT", "=" * 115,
                "", "--- TABLE 1: 2D (DIM1 x DIM2) DISTRIBUTION PER ACTIVE SCHEMA ---", t1_str,
                "", "--- TABLE 2: ANTI-STACKING DEDUPLICATION & NULL SUBTYPE PROBES ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return mat_pq, report_txt
