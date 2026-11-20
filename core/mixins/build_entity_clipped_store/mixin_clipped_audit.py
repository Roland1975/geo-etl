# core/mixins/build_entity_clipped_store/mixin_clipped_audit.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_execution import get_stage_run_dir
from core.utils.utils_stats import format_ascii_table

_CLIPPED_AUDIT_SQL = Path("core/sql/build_entity_clipped_store/02_clipped_audit.sql")


class ClippedStoreAuditMixin:
    """
    [REG-GEO-04], [GLOBAL-ARC-22] & [GLOBAL-ARC-43] Loads build_entity_store_cfg.csv for Stage 11
    and emits audit_clipped_fragmentation.parquet + 01_report_clipped_h3_fragmentation.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_clipped_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        return self.load_cfg_csv_to_temp_table(
            "build_entity_clipped_store.entity_cfg_csv", "tmp_cfg_clipped_store"
        )

    def generate_clipped_audit_report(
        self: Any, out_dir: Path, exported_files: List[Path]
    ) -> Tuple[Path, Path]:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        frag_pq = reports_dir / "audit_clipped_fragmentation.parquet"
        report_txt = reports_dir / "01_report_clipped_h3_fragmentation.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_clipped_fragmentation_audit ("
            "schema_key VARCHAR, distinct_master_entities BIGINT, total_clipped_fragments BIGINT, "
            "fragmentation_ratio DOUBLE, single_cell_bypass_pct DOUBLE, multi_cell_intersected_pct DOUBLE, "
            "max_fragments_per_entity BIGINT)"
        )
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_clipped_top5_entities ("
            "schema_key VARCHAR, entity_id VARCHAR, fragments_cnt BIGINT, distinct_h3_cells BIGINT)"
        )
        sql_tpl = _CLIPPED_AUDIT_SQL.read_text(encoding="utf-8")
        empty_geoms = 0
        for pq_path in sorted(exported_files):
            if pq_path.exists():
                pq_str = pq_path.as_posix()
                self.conn.execute(
                    self.render_sql(sql_tpl, pq_str=pq_str, schema_key=pq_path.stem)
                )
                emp_row = self.conn.execute(
                    f"SELECT COUNT(*) FILTER (WHERE geometry IS NULL OR ST_IsEmpty(geometry)) FROM read_parquet('{pq_str}')"
                ).fetchone()
                empty_geoms += int(emp_row[0]) if (emp_row and emp_row[0] is not None) else 0

        self.conn.execute(
            f"COPY (SELECT * FROM tmp_clipped_fragmentation_audit ORDER BY schema_key) "
            f"TO '{frag_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        rows = self.conn.execute(f"SELECT * FROM read_parquet('{frag_pq.as_posix()}') ORDER BY schema_key").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), f"{int(r[1]):,}", f"{int(r[2]):,}", f"{float(r[3]):.2f}x", f"{float(r[4]):.2f}%", f"{float(r[5]):.2f}%", f"{int(r[6]):,}")
            for r in rows
        ]
        top5 = self.conn.execute(
            "SELECT schema_key, entity_id, fragments_cnt, distinct_h3_cells FROM tmp_clipped_top5_entities ORDER BY schema_key, fragments_cnt DESC"
        ).fetchall()
        t2_rows: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}") for r in top5]

        up_map: Dict[str, int] = {}
        for cand_dir in (get_stage_run_dir(self.config, out_dir.parent, "build_entity_store"), out_dir.parent / "s10"):
            up_pq = cand_dir / "reports" / "audit_entity_store_stats.parquet"
            if up_pq.is_file():
                up_map = {
                    str(r[0]): int(r[1])
                    for r in self.conn.execute(f"SELECT schema_key, kept_rows FROM read_parquet('{up_pq.as_posix()}')").fetchall()
                }
                break
        tot_clipped = sum(int(r[1]) for r in rows)
        tot_master = sum(int(up_map.get(str(r[0]), int(r[1]))) for r in rows)
        lost_cnt = max(0, tot_master - tot_clipped)

        t1_str = format_ascii_table(
            ("Schema Key", "Master Entities", "Clipped Frags", "Frag Ratio", "Single-Cell %", "Multi-Cell %", "Max Frags"),
            t1_rows or [("-", "0", "0", "0.00x", "0.00%", "0.00%", "0")],
        )
        t2_str = format_ascii_table(
            ("Schema Key", "Entity ID", "Fragments Cnt", "Distinct H3 Cells"),
            t2_rows or [("-", "<NONE>", "0", "0")],
        )
        t3_str = format_ascii_table(
            ("Diagnostic Probe", "Metric / Breakdown", "Status"),
            [(
                "PROBE_CLIPPING_ENTITY_SURVIVAL",
                f"master_entities={tot_master:,} | clipped_distinct={tot_clipped:,} | lost_entities={lost_cnt} | empty_geoms={empty_geoms}",
                "OK" if (lost_cnt == 0 and empty_geoms == 0) else "WARN",
            )],
        )
        report_txt.write_text(
            "\n".join([
                "=" * 110, "REPORT 01 — PHYSICAL H3 CLIPPING FRAGMENTATION & SINGLE-CELL BYPASS AUDIT", "=" * 110,
                "", "--- TABLE 1: H3 FRAGMENTATION & BYPASS RATIO PER SCHEMA ---", t1_str,
                "", "--- TABLE 2: TOP 5 MOST FRAGMENTED ENTITIES PER SCHEMA ---", t2_str,
                "", "--- TABLE 3: DIAGNOSTIC PROBES : ENTITY CLIPPING SURVIVAL & GEOMETRY HYGIENE ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return frag_pq, report_txt
