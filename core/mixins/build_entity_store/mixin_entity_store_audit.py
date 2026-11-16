# core/mixins/build_entity_store/mixin_entity_store_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table

_ENTITY_AUDIT_SQL = Path("core/sql/build_entity_store/02_entity_store_audit.sql")
_STRATEGY_ENUM_MAP: Dict[str, str] = {
    "POINT_CENTROID_0D": "point",
    "LINE_SEGMENTIZE_1N": "line",
    "POLYGON_WKB_POLYFILL": "polygon",
    "MIXED_TOPOLOGY": "mixed",
}


class EntityStoreAuditMixin:
    """
    [REG-GEO-04], [REG-FLT-GEO-01] & [GLOBAL-ARC-43] Loads build_entity_store_cfg.csv and emits
    audit_entity_store_stats.parquet + 01_report_entity_store_indexing_and_pruning.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_entity_cfg(
        self: Any, cfg_key: str = "build_entity_store.entity_cfg_csv"
    ) -> Dict[str, Dict[str, str]]:
        if getattr(self, "_entity_cfg_cache", None) is None:
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/build_entity_store_cfg.csv"
            self._entity_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_entity_store"
            )
        return self._entity_cfg_cache

    @staticmethod
    def resolve_strategy_code(raw_enum: str) -> str:
        clean = raw_enum.strip().upper()
        if clean in _STRATEGY_ENUM_MAP:
            return _STRATEGY_ENUM_MAP[clean]
        if clean.lower() in ("point", "line", "polygon", "mixed"):
            return clean.lower()
        raise ValueError(
            f"[GLOBAL-ARC-25] Unsupported h3_index_strategy '{raw_enum}' in build_entity_store_cfg.csv."
        )

    def generate_entity_store_audit_report(
        self: Any,
        out_dir: Path,
        exported_files: List[Path],
        input_counts: Optional[Dict[str, int]] = None,
    ) -> Tuple[Path, Path]:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        stats_pq = reports_dir / "audit_entity_store_stats.parquet"
        report_txt = reports_dir / "01_report_entity_store_indexing_and_pruning.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])
        cfg_rows = self.get_entity_cfg()
        in_map = input_counts or {}

        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_entity_store_audit ("
            "schema_key VARCHAR, h3_index_strategy VARCHAR, input_rows BIGINT, kept_rows BIGINT, "
            "pruned_rows BIGINT, avg_h3_res9_per_entity DOUBLE, p90_h3_res10_per_entity DOUBLE, zero_h3_cell_cnt BIGINT)"
        )
        sql_tpl = _ENTITY_AUDIT_SQL.read_text(encoding="utf-8")
        for pq_path in sorted(exported_files):
            if not pq_path.exists():
                continue
            sk = pq_path.stem
            pq_s = pq_path.as_posix()
            cols = set(self.get_relation_columns(f"read_parquet('{pq_s}')"))
            r9_e = "COALESCE(len(h3_res9), 0)" if "h3_res9" in cols else "1"
            r10_e = "COALESCE(len(h3_res10), 0)" if "h3_res10" in cols else "1"
            strat_enum = cfg_rows.get(sk, {}).get("h3_index_strategy", "MIXED_TOPOLOGY")
            self.conn.execute(
                self.render_sql(
                    sql_tpl, pq_str=pq_s, schema_key=sk, h3_strategy=strat_enum,
                    input_rows=int(in_map.get(sk, 0)), res9_len_expr=r9_e, res10_len_expr=r10_e,
                )
            )

        self.conn.execute(
            f"COPY (SELECT * FROM tmp_entity_store_audit ORDER BY schema_key) "
            f"TO '{stats_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        rows = self.conn.execute(f"SELECT * FROM read_parquet('{stats_pq.as_posix()}') ORDER BY schema_key").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}", f"{int(r[4]):,}", f"{float(r[5]):.2f}", f"{float(r[6]):.2f}", str(int(r[7])))
            for r in rows
        ]
        tot_z = sum(int(r[7]) for r in rows)
        t1_str = format_ascii_table(
            ("Schema Key", "H3 Strategy", "Input Rows", "Kept Rows", "Pruned", "Avg Res9", "P90 Res10", "h3_cell==0"),
            t1_rows or [("-", "-", "0", "0", "0", "0.00", "0.00", "0")],
        )
        t2_str = format_ascii_table(
            ("Probe Name", "Diagnostic Metric", "Status"),
            [("PROBE_CANONICAL_H3_CELL_ANCHOR", f"zero_h3_cell_cnt={tot_z}", "OK" if tot_z == 0 else "WARN")],
        )
        report_txt.write_text(
            "\n".join([
                "=" * 110, "REPORT 01 — ENTITY STORE H3 INDEXING, SIMPLIFICATION & AREA PRUNING", "=" * 110,
                "", "--- TABLE 1: INDEXING & PRUNING METRICS PER SCHEMA ---", t1_str,
                "", "--- TABLE 2: CANONICAL H3_CELL ANCHOR PROBE ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return stats_pq, report_txt
