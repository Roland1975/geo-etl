# core/mixins/probe_regional_macro_routes/mixin_macro_routes_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class MacroRoutesAuditMixin:
    """
    [REG-VAL-05] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_macro_routes_res9.parquet + 01_report_macro_routes_and_transit_probes.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_36_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_36 and caches row dicts."""
        if getattr(self, "_routing_tuples_36_cfg_cache", None) is None:
            cfg_key = "probe_regional_macro_routes.routing_tuples_cfg_csv"
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/routing_tuples_cfg.csv"
            self._routing_tuples_36_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_routing_tuples_36"
            )
        return self._routing_tuples_36_cfg_cache

    def generate_macro_routes_audit_report(
        self: Any,
        out_dir: Path,
        out_macro_edges_table: str,
        out_probes_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_macro_routes_res9.parquet and writes 01_report_macro_routes_and_transit_probes.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_macro_routes_res9.parquet"
        report_txt = reports_dir / "01_report_macro_routes_and_transit_probes.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        q_audit = (
            f"SELECT macro_cat, mode, "
            f"COUNT(*)::BIGINT AS edge_cnt, "
            f"COUNT(DISTINCT parent_res9)::BIGINT AS covered_res9_cnt, "
            f"COUNT(DISTINCT entity_id)::BIGINT AS uniq_entities, "
            f"ROUND(COALESCE(MEDIAN(travel_time_sec), 0.0), 1)::DOUBLE AS med_tt_s, "
            f"ROUND(COALESCE(QUANTILE_CONT(travel_time_sec, 0.90), 0.0), 1)::DOUBLE AS p90_tt_s, "
            f"ROUND(COALESCE(MEDIAN(network_dist_m), 0.0), 1)::DOUBLE AS med_dist_m "
            f"FROM {out_macro_edges_table} "
            f"GROUP BY 1, 2 ORDER BY macro_cat ASC, mode ASC"
        )
        self.conn.execute(
            f"COPY ({q_audit}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        pq_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]),
                str(r[1]),
                f"{int(r[2]):,}",
                f"{int(r[3]):,}",
                f"{int(r[4]):,}",
                f"{float(r[5]):.1f}s",
                f"{float(r[6]):.1f}s",
                f"{float(r[7]):.1f}m",
            )
            for r in pq_rows
        ]

        probe_row = self.conn.execute(
            f"SELECT COUNT(*), "
            f"ROUND(COALESCE(MEDIAN(tt_transit_hub_s), 0.0), 1), "
            f"ROUND(COALESCE(MEDIAN(tt_auto_hub_s), 0.0), 1), "
            f"ROUND(COALESCE(MEDIAN(tc_vs_car_ratio), 1.0), 2), "
            f"ROUND(COALESCE(MIN(tc_vs_car_ratio), 1.0), 2), "
            f"ROUND(COALESCE(MAX(tc_vs_car_ratio), 1.0), 2) "
            f"FROM {out_probes_table}"
        ).fetchone() or (0, 0.0, 0.0, 1.0, 1.0, 1.0)
        p_cnt = int(probe_row[0])
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_TRANSIT_VS_AUTO_HUB_RATIO",
                (
                    f"probed_res9_parents={p_cnt} | med_transit={float(probe_row[1]):.1f}s | "
                    f"med_auto={float(probe_row[2]):.1f}s | ratio(med/min/max)="
                    f"{float(probe_row[3]):.2f}/{float(probe_row[4]):.2f}/{float(probe_row[5]):.2f}"
                ),
                "OK" if p_cnt > 0 else "WARN",
            )
        ]

        t1_str = format_ascii_table(
            ("Macro_Cat", "Mode", "Edge_Cnt", "Covered_Res9_Cnt", "Uniq_Entities", "Med_TT_s", "P90_TT_s", "Med_Dist_m"),
            t1_rows or [("-", "-", "0", "0", "0", "0.0s", "0.0s", "0.0m")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — STAGE 36: REGIONAL MACRO K-NN ROUTES (H3 RES 9) & MULTIMODAL HUB PROBES AUDIT",
                "=" * 125, "",
                "--- TABLE 1: REGIONAL MACRO K-NN EDGES DISTRIBUTION BY (MACRO_CAT, MODE) ---", t1_str, "",
                "--- TABLE 2: MULTIMODAL VS AUTO HUB PROBE DIAGNOSTIC (PROBE_TRANSIT_VS_AUTO_HUB_RATIO) ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
