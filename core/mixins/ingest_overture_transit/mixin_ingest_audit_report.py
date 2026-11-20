# core/mixins/ingest_overture_transit/mixin_ingest_audit_report.py
# VERSION ID: 03

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.audit.utils_audit_txt import get_top_level_struct_keys
from core.utils.utils_stats import format_ascii_table

_AUDIT_PROBES_SQL = Path("core/sql/ingest_overture_transit/02_ingest_audit_probes.sql")


class IngestAuditReportMixin:
    """
    [REG-DL-01], [REG-DL-02], [GLOBAL-ARC-10] & [GLOBAL-ARC-43] Materializes audit_ingest_summary.parquet
    and renders 01_report_ingest_health_and_blindspots.txt in 00_ingest_overture_transit/reports/.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _compute_ingest_blindspot_probes(
        self: Any, exported_map: Dict[str, Path]
    ) -> List[Tuple[str, ...]]:
        probes: List[Tuple[str, ...]] = []
        if "divisions_division" in exported_map and "global.toi" in self.config:
            min_lon, min_lat, max_lon, max_lat = [float(x) for x in self.config["global.toi"]]
            div_s = exported_map["divisions_division"].as_posix()
            q_div = (
                f"SELECT COUNT(*) FROM read_parquet('{div_s}') WHERE geometry IS NOT NULL "
                f"AND (ST_XMax(geometry) < {min_lon} OR ST_XMin(geometry) > {max_lon} "
                f"OR ST_YMax(geometry) < {min_lat} OR ST_YMin(geometry) > {max_lat}) "
                f"AND misc.hierarchy IS NOT NULL AND len(misc.hierarchy) >= 2"
            )
            r_div = self.conn.execute(q_div).fetchone()
            n_out = int(r_div[0]) if r_div else 0
            q_anc = (
                f"SELECT COUNT(DISTINCT h.division_id) FROM ("
                f"SELECT unnest(misc.hierarchy) AS h FROM read_parquet('{div_s}') "
                f"WHERE misc.hierarchy IS NOT NULL) "
                f"WHERE h.division_id IS NOT NULL AND h.division_id NOT IN (SELECT id FROM read_parquet('{div_s}'))"
            )
            r_anc = self.conn.execute(q_anc).fetchone()
            n_anc = int(r_anc[0]) if r_anc else 0
            probes.append(
                ("PROBE_DIV_PARENTS_OUTSIDE_TOI", f"{n_out:,} outside nodes, {n_anc:,} hierarchy ancestors preserved", "OK")
            )
        else:
            probes.append(("PROBE_DIV_PARENTS_OUTSIDE_TOI", "0 (divisions_division not exported)", "SKIPPED"))

        if "transit_route" in exported_map:
            rt_s = exported_map["transit_route"].as_posix()
            q_rt = (
                f"SELECT COUNT(*) FILTER (WHERE misc.route_type = 'route_rail' AND id NOT LIKE 'SNCB_%'), "
                f"COUNT(*) FILTER (WHERE misc.route_type = 'route_rail' AND id LIKE 'SNCB_%') "
                f"FROM read_parquet('{rt_s}')"
            )
            r_rt = self.conn.execute(q_rt).fetchone() or (0, 0)
            chords, rail_segs = int(r_rt[0]), int(r_rt[1])
            st = "OK" if chords == 0 else "WARN_UNREPLACED_CHORDS"
            probes.append(("PROBE_SNCB_RAIL_HYGIENE", f"chords={chords}, overture_rail_segs={rail_segs:,}", st))
        else:
            probes.append(("PROBE_SNCB_RAIL_HYGIENE", "0 (transit_route not exported)", "SKIPPED"))

        bil_tot, bil_split = 0, 0
        for pq_p in exported_map.values():
            p_s = pq_p.as_posix()
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM read_parquet('{p_s}')").fetchone()
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            conds = []
            if {"name_fr", "name_nl"}.issubset(m_keys):
                conds.append("COALESCE(CAST(misc.name_fr AS VARCHAR), '') != COALESCE(CAST(misc.name_nl AS VARCHAR), '')")
            if {"street_fr", "street_nl"}.issubset(m_keys):
                conds.append("COALESCE(CAST(misc.street_fr AS VARCHAR), '') != COALESCE(CAST(misc.street_nl AS VARCHAR), '')")
            if conds:
                row_b = self.conn.execute(
                    f"SELECT COUNT(*), COUNT(*) FILTER (WHERE {' OR '.join(conds)}) FROM read_parquet('{p_s}')"
                ).fetchone() or (0, 0)
                bil_tot += int(row_b[0])
                bil_split += int(row_b[1])
        pct_b = round((bil_split * 100.0) / bil_tot, 2) if bil_tot > 0 else 0.0
        probes.append(("PROBE_BILINGUAL_SPLIT", f"{bil_split:,}/{bil_tot:,} ({pct_b:.2f}% FR != NL)", "OK"))
        return probes

    def generate_ingest_audit_report(
        self: Any,
        out_dir: Path,
        exported_files: List[Path],
        cfg_rows: Dict[str, Dict[str, str]],
    ) -> Tuple[Path, Path]:
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        summary_pq = reports_dir / "audit_ingest_summary.parquet"
        report_txt = reports_dir / "01_report_ingest_health_and_blindspots.txt"
        rg_size = int(self.config["global.parquet_row_group_size"])

        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_ingest_audit_summary ("
            "schema_key VARCHAR, source_kind VARCHAR, cardinality VARCHAR, total_rows BIGINT, "
            "distinct_ids BIGINT, distinct_h3_res9 BIGINT, geom_types_found VARCHAR, "
            "null_name_pct DOUBLE, top_dim1_dim2_sample VARCHAR, hygiene_rule_applied VARCHAR, anomaly_status VARCHAR)"
        )
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_ingest_top5_pairs ("
            "schema_key VARCHAR, dim1_val VARCHAR, dim2_val VARCHAR, row_cnt BIGINT)"
        )

        sql_tpl = _AUDIT_PROBES_SQL.read_text(encoding="utf-8")
        exported_map: Dict[str, Path] = {p.stem: p for p in exported_files if p.exists()}
        for sk, pq_path in sorted(exported_map.items()):
            if sk not in cfg_rows:
                raise KeyError(f"[GLOBAL-ARC-25] Schema '{sk}' missing from ingest_overture_transit_cfg.csv")
            row_cfg = cfg_rows[sk]
            src_kind, card, hyg = row_cfg["source_kind"], row_cfg["cardinality"], row_cfg["hygiene_rule_enum"]
            d1_raw = row_cfg["filter_in_dim1"] or "NULL"
            d2_raw = row_cfg["filter_in_dim2"] or "NULL"
            pq_s = pq_path.as_posix()
            res_m = self.conn.execute(f"DESCRIBE SELECT misc FROM read_parquet('{pq_s}')").fetchone()
            m_keys = set(get_top_level_struct_keys(str(res_m[1]))) if res_m else set()
            d1_e = d1_raw if (d1_raw.startswith("misc.") and d1_raw[5:] in m_keys) else "NULL"
            d2_e = d2_raw if (d2_raw.startswith("misc.") and d2_raw[5:] in m_keys) else "NULL"
            self.conn.execute(
                self.render_sql(
                    sql_tpl, pq_str=pq_s, schema_key=sk, source_kind=src_kind,
                    cardinality=card, hygiene_rule=hyg, dim1_expr=d1_e, dim2_expr=d2_e,
                )
            )

        self.conn.execute(
            f"COPY (SELECT * FROM tmp_ingest_audit_summary ORDER BY schema_key) "
            f"TO '{summary_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        s_rows = self.conn.execute(
            f"SELECT schema_key, source_kind, cardinality, total_rows, distinct_h3_res9, "
            f"geom_types_found, null_name_pct, anomaly_status FROM read_parquet('{summary_pq.as_posix()}') ORDER BY schema_key"
        ).fetchall()
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}", f"{int(r[4]):,}", str(r[5]), f"{float(r[6]):.2f}%", str(r[7]))
            for r in s_rows
        ]
        t2_raw = self.conn.execute("SELECT schema_key, dim1_val, dim2_val, row_cnt FROM tmp_ingest_top5_pairs ORDER BY schema_key, row_cnt DESC").fetchall()
        t2_rows: List[Tuple[str, ...]] = [(str(r[0]), str(r[1]), str(r[2]), f"{int(r[3]):,}") for r in t2_raw]
        t3_rows = self._compute_ingest_blindspot_probes(exported_map)

        t1_str = format_ascii_table(("Schema Key", "Source Kind", "Cardinality", "Rows", "H3 Res9 Cnt", "Geom Type", "Null Name %", "Status"), t1_rows or [("-", "-", "-", "0", "0", "EMPTY", "0.00%", "OK")])
        t2_str = format_ascii_table(("Schema Key", "Filter Dim 1", "Filter Dim 2", "Rows"), t2_rows or [("-", "<NULL>", "<NULL>", "0")])
        t3_str = format_ascii_table(("Blindspot Probe", "Diagnostic Metric", "Status"), t3_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 115,
                "REPORT 01 — INGEST OVERTURE & TRANSIT HEALTH, TAXONOMY & BLINDSPOTS",
                "=" * 115, "",
                "--- TABLE 1: INVENTORY & STRICT MULTI* GEOMETRY INVARIANT ---", t1_str, "",
                "--- TABLE 2: TOP 5 CROSS-DISTRIBUTION (FILTER_IN_DIM1 x FILTER_IN_DIM2) ---", t2_str, "",
                "--- TABLE 3: BLINDSPOT & HYGIENE PROBES ---", t3_str, "",
            ]),
            encoding="utf-8",
        )
        return summary_pq, report_txt
