# core/mixins/build_road_magnets_res12/mixin_road_magnets_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table


class RoadMagnetsAuditMixin:
    """
    [REG-SUPER-01] & [GLOBAL-ARC-43] Loads road_magnets_cfg.csv into DuckDB and emits
    audit_road_magnets_topo.parquet + 01_report_road_topology_and_divisions.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_road_magnets_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads road_magnets_cfg.csv into tmp_cfg_road_magnets and caches row dicts."""
        if getattr(self, "_road_magnets_cfg_cache", None) is None:
            cfg_key = "build_road_magnets_res12.road_magnets_cfg_csv"
            if cfg_key not in self.config:
                self.config[cfg_key] = "config/csv/road_magnets_cfg.csv"
            self._road_magnets_cfg_cache = self.load_cfg_csv_to_temp_table(
                cfg_key, "tmp_cfg_road_magnets"
            )
        return self._road_magnets_cfg_cache

    def generate_road_magnets_audit_report(
        self: Any,
        out_dir: Path,
        out_road_topo_table: str,
        out_road_magnets_table: str,
        out_div_lookup_table: str,
        out_highway_targets_table: str,
    ) -> Tuple[Path, Path]:
        """1. Materializes audit_road_magnets_topo.parquet and writes 01_report_road_topology_and_divisions.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_road_magnets_topo.parquet"
        report_txt = reports_dir / "01_report_road_topology_and_divisions.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        q_t = (
            f"WITH t_agg AS (SELECT road_class, flow_direction, COUNT(*)::BIGINT AS topo_rows_1n, ROUND(COALESCE(AVG(max_speed_kmh),0.0),1)::DOUBLE AS avg_speed_kmh, "
            f"ROUND(COALESCE(COUNT(*) FILTER (WHERE is_cobblestone_seg)*100.0/NULLIF(COUNT(*),0),0.0),2)::DOUBLE AS cobble_pct, ROUND(COALESCE(COUNT(*) FILTER (WHERE is_true_intersection)*100.0/NULLIF(COUNT(*),0),0.0),2)::DOUBLE AS true_intersect_pct FROM {out_road_topo_table} GROUP BY 1, 2), "
            f"m_agg AS (SELECT road_class, flow_direction, COUNT(*)::BIGINT AS magnets_1_1, COUNT(*) FILTER (WHERE h3_res12 = anchor_res11_h3_res12)::BIGINT AS res11_anchors, COUNT(*) FILTER (WHERE h3_res12 = anchor_res9_h3_res12)::BIGINT AS res9_anchors FROM {out_road_magnets_table} GROUP BY 1, 2), "
            f"comb AS (SELECT t.road_class, t.flow_direction, t.topo_rows_1n, COALESCE(m.magnets_1_1,0)::BIGINT AS magnets_1_1, COALESCE(m.res11_anchors,0)::BIGINT AS res11_anchors, COALESCE(m.res9_anchors,0)::BIGINT AS res9_anchors, t.avg_speed_kmh, t.cobble_pct, t.true_intersect_pct, 0 AS is_tot FROM t_agg t LEFT JOIN m_agg m ON t.road_class = m.road_class AND t.flow_direction = m.flow_direction "
            f"UNION ALL SELECT 'ALL_CLASSES'::VARCHAR, 'ALL_DIRECTIONS'::VARCHAR, (SELECT COUNT(*)::BIGINT FROM {out_road_topo_table}), (SELECT COUNT(*)::BIGINT FROM {out_road_magnets_table}), (SELECT COUNT(DISTINCT anchor_res11_h3_res12)::BIGINT FROM {out_road_magnets_table}), (SELECT COUNT(DISTINCT anchor_res9_h3_res12)::BIGINT FROM {out_road_magnets_table}), "
            f"(SELECT ROUND(COALESCE(AVG(max_speed_kmh),0.0),1)::DOUBLE FROM {out_road_topo_table}), (SELECT ROUND(COALESCE(COUNT(*) FILTER (WHERE is_cobblestone_seg)*100.0/NULLIF(COUNT(*),0),0.0),2)::DOUBLE FROM {out_road_topo_table}), (SELECT ROUND(COALESCE(COUNT(*) FILTER (WHERE is_true_intersection)*100.0/NULLIF(COUNT(*),0),0.0),2)::DOUBLE FROM {out_road_topo_table}), 1 AS is_tot) "
            f"SELECT road_class, flow_direction, topo_rows_1n, magnets_1_1, res11_anchors, res9_anchors, avg_speed_kmh, cobble_pct, true_intersect_pct FROM comb ORDER BY is_tot ASC, topo_rows_1n DESC, road_class ASC, flow_direction ASC"
        )
        self.conn.execute(
            f"COPY ({q_t}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )

        topo_rows = self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (
                str(r[0]), str(r[1]), f"{int(r[2]):,}", f"{int(r[3]):,}",
                f"{int(r[4]):,}", f"{int(r[5]):,}", f"{float(r[6]):.1f}",
                f"{float(r[7]):.2f}%", f"{float(r[8]):.2f}%",
            )
            for r in topo_rows
        ]

        q_div = (
            f"SELECT div_hash_id, COALESCE(country_fr, '-'), COALESCE(region_fr, '-'), COALESCE(admin_fr, '-'), "
            f"COALESCE(locality_fr, '-'), COALESCE(neighborhood_fr, '<NONE>'), magnets_and_cells_cnt "
            f"FROM {out_div_lookup_table} ORDER BY magnets_and_cells_cnt DESC, div_hash_id ASC LIMIT 10"
        )
        div_rows = self.conn.execute(q_div).fetchall()
        t2_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), str(r[5]), f"{int(r[6]):,}")
            for r in div_rows
        ]

        p_row = self.conn.execute(
            f"SELECT COUNT(*) FILTER (WHERE div_hash_id = 0), "
            f"COUNT(*) FILTER (WHERE crossroad_segments_cnt >= 3 AND is_true_intersection) "
            f"FROM {out_road_magnets_table}"
        ).fetchone() or (0, 0)
        div_zero, hi_deg = int(p_row[0]), int(p_row[1])
        hw_rows = self.conn.execute(
            f"SELECT target_slug, COUNT(*) FROM {out_highway_targets_table} GROUP BY 1 ORDER BY 1 ASC"
        ).fetchall()
        hw_summary = ", ".join(f"{r[0]}={int(r[1])}" for r in hw_rows) if hw_rows else "NONE=0"
        t3_rows: List[Tuple[str, ...]] = [
            ("PROBE_DIV_HASH_ZERO", f"magnets_with_div_hash_0={div_zero}", "OK" if div_zero == 0 else "WARN"),
            ("PROBE_HIGH_DEGREE_CROSSROADS", f"true_intersections_deg_ge_3={hi_deg}", "OK"),
            ("PROBE_HIGHWAY_TARGETS_BY_RULE", hw_summary, "OK" if hw_rows else "WARN"),
        ]

        t1_str = format_ascii_table(
            ("Road_Class", "Flow_Direction", "Topo_Rows_1N", "Magnets_1_1", "Res11_Anchors", "Res9_Anchors", "Avg_Speed_kmh", "Cobble_Pct", "True_Intersect_Pct"),
            t1_rows or [("-", "-", "0", "0", "0", "0", "0.0", "0.00%", "0.00%")],
        )
        t2_str = format_ascii_table(
            ("div_hash_id", "country_fr", "region_fr", "admin_fr", "locality_fr", "neighborhood_fr", "magnets_and_cells_cnt"),
            t2_rows or [("0", "-", "-", "-", "-", "<NONE>", "0")],
        )
        t3_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t3_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 115,
                "REPORT 01 — H3 RES 12 ROAD TOPOLOGY (1:N), MAGNETS (1:1), 0D DIVISIONS & HIGHWAY TARGETS",
                "=" * 115, "",
                "--- TABLE 1: GLOBAL COMPRESSION (RES12 -> RES11 -> RES9) & ROAD_CLASS x FLOW_DIRECTION ---", t1_str, "",
                "--- TABLE 2: TOP 10 ADMINISTRATIVE DIVISION TUPLES (0D POINT-IN-POLYGON, STRICT L5) ---", t2_str, "",
                "--- TABLE 3: ROAD TOPOLOGY, DIVISIONS & HIGHWAY TARGETS DIAGNOSTIC PROBES ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
