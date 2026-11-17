# core/mixins/compute_local_nuisances_res12/mixin_local_nuisances_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class LocalNuisancesAuditMixin:
    """
    [REG-SUPER-01] & [GLOBAL-ARC-43] Loads local_nuisances_cfg.csv into DuckDB and emits
    audit_nuisances_perim.parquet + 01_report_nuisance_and_perimeter_distances.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_local_nuisances_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads local_nuisances_cfg.csv into tmp_cfg_local_nuisances and caches row dicts."""
        if getattr(self, "_local_nuisances_cfg_cache", None) is None:
            cfg_key = "compute_local_nuisances_res12.local_nuisances_cfg_csv"
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/local_nuisances_cfg.csv"
            self._local_nuisances_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_local_nuisances"
            )
        return self._local_nuisances_cfg_cache

    def generate_local_nuisances_audit_report(
        self: Any, out_dir: Path, out_nuisances_table: str
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_nuisances_perim.parquet and writes 01_report_nuisance_and_perimeter_distances.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_nuisances_perim.parquet"
        report_txt = reports_dir / "01_report_nuisance_and_perimeter_distances.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])
        cfg = self.get_local_nuisances_cfg()

        sub_queries: List[str] = []
        for idx, (col_name, row_cfg) in enumerate(cfg.items(), start=1):
            if row_cfg["enabled"].strip().lower() != "true":
                continue
            fb = float(row_cfg["fallback_max_dist_m"])
            kind = row_cfg["nuisance_or_amenity_kind"].strip()
            rule = row_cfg["geom_measurement_rule_enum"].strip()
            sub_queries.append(
                f"SELECT {idx}::INTEGER AS ord_idx, '{col_name}'::VARCHAR AS dist_col_name, "
                f"'{kind}'::VARCHAR AS nuisance_or_amenity_kind, '{rule}'::VARCHAR AS geom_rule, "
                f"{fb}::DOUBLE AS fallback_max_dist_m, "
                f"ROUND(COALESCE(MIN({col_name}), {fb}), 1)::DOUBLE AS min_m, "
                f"ROUND(COALESCE(QUANTILE_CONT({col_name}, 0.10), {fb}), 1)::DOUBLE AS p10_m, "
                f"ROUND(COALESCE(MEDIAN({col_name}), {fb}), 1)::DOUBLE AS median_m, "
                f"ROUND(COALESCE(QUANTILE_CONT({col_name}, 0.90), {fb}), 1)::DOUBLE AS p90_m, "
                f"ROUND(COALESCE(COUNT(*) FILTER (WHERE {col_name} >= {fb}) * 100.0 / NULLIF(COUNT(*), 0), 100.0), 2)::DOUBLE AS pct_at_fallback_cap, "
                f"COUNT(*) FILTER (WHERE {col_name} <= 0.0)::BIGINT AS count_inside_0m, "
                f"CASE WHEN COUNT(*) > 0 AND COUNT(*) FILTER (WHERE {col_name} >= {fb}) = COUNT(*) THEN 'WARN_100PCT_CAP' ELSE 'OK' END::VARCHAR AS status "
                f"FROM {out_nuisances_table}"
            )

        union_sql = (
            "SELECT dist_col_name, nuisance_or_amenity_kind, geom_rule, fallback_max_dist_m, "
            "min_m, p10_m, median_m, p90_m, pct_at_fallback_cap, count_inside_0m, status "
            "FROM (" + " UNION ALL ".join(sub_queries) + ") ORDER BY ord_idx ASC"
        )
        self.conn.execute(
            f"COPY ({union_sql}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        pq_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()

        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), str(r[2]), f"{float(r[3]):.1f}m",
                f"{float(r[4]):.1f}m", f"{float(r[5]):.1f}m", f"{float(r[6]):.1f}m", f"{float(r[7]):.1f}m",
                f"{float(r[8]):.2f}%", f"{int(r[9]):,}", str(r[10]),
            )
            for r in pq_rows
        ]
        capped_cols = [str(r[0]) for r in pq_rows if str(r[10]) != "OK"]
        capped_str = ", ".join(capped_cols) if capped_cols else "NONE"
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_100PCT_FALLBACK_CAP",
                f"capped_100pct_cols={len(capped_cols)} ({capped_str})",
                "OK" if not capped_cols else "WARN",
            )
        ]

        t1_str = format_ascii_table(
            ("Distance_Column", "Kind", "Geom_Rule", "Fallback_Cap", "Min_m", "P10_m", "Median_m", "P90_m", "Pct_At_Fallback_Cap", "Count_Inside_0m", "Status"),
            t1_rows or [("-", "-", "-", "0.0m", "0.0m", "0.0m", "0.0m", "0.0m", "0.00%", "0", "OK")],
        )
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 125,
                "REPORT 01 — H3 RES 12 LOCALIZED NUISANCE (1D_TRACE) & PERIMETER (2D_POLY_BOUNDARY) DISTANCES AUDIT",
                "=" * 125, "",
                "--- TABLE 1: 10 LOCALIZED DISTANCE DISTRIBUTIONS (HALO H3_RES8 K=3) ---", t1_str, "",
                "--- TABLE 2: 100% FALLBACK CAP ANOMALY PROBE (PROBE_100PCT_FALLBACK_CAP) ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
