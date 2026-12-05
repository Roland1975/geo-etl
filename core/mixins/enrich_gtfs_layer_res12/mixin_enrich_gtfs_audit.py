# core/mixins/enrich_gtfs_layer_res12/mixin_enrich_gtfs_audit.py

import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_stats import format_ascii_table

logger = logging.getLogger(__name__)
_TRANSIT_NUIS_COLS: Tuple[str, ...] = ("dist_rail_track_m", "dist_tram_track_m", "dist_bus_route_m")


class EnrichGtfsAuditMixin:
    """
    [REG-SUPER-01], [GLOBAL-ARC-25], [GLOBAL-ARC-31] & [GLOBAL-ARC-43]
    Loads and validates the 3 transit SSOT CSVs (facade_snapping, gtfs_route_types, local_nuisances)
    and emits Parquet-First + ASCII audit reports for Stage 15 (enrich_gtfs_layer_res12).
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def load_enrich_gtfs_cfgs(self: Any) -> Dict[str, Any]:
        """1. Loads and Fail-Fast validates transit snapping, route taxonomy, and 3 transit nuisance CSV rules."""
        ini_halo_k = int(self.config["enrich_gtfs_layer_res12.h3_res8_halo_ring_k"])
        raw_snap = self.load_cfg_csv_to_temp_table(
            "enrich_gtfs_layer_res12.facade_snapping_cfg_csv", "tmp_cfg_facade_snapping_15"
        )
        by_role: Dict[str, Dict[str, str]] = {}
        for _, row in sorted(raw_snap.items(), key=lambda kv: (kv[1]["country_iso2"] != "*", kv[1]["rule_id"])):
            role = row["entity_role"].strip()
            if role in ("TRANSIT_ROUTE", "TRANSIT_STOP"):
                by_role.setdefault(role, row)
        for req_role, exp_rule, exp_mode in (
            ("TRANSIT_ROUTE", "SURFACE_CORRIDOR_DWITHIN", "SUMMARY_ONLY"),
            ("TRANSIT_STOP", "POINT_NEAREST_MAGNET", "1:1_ENTITY"),
        ):
            if req_role not in by_role:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing '{req_role}' rule in facade_snapping_cfg.csv.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing '{req_role}' rule in facade_snapping_cfg.csv.")
            rc = by_role[req_role]
            en_v = rc["enabled"].strip().lower()
            if en_v not in {"true", "false"}:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{rc['enabled']}' for '{req_role}'.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{rc['enabled']}' for '{req_role}'.")
            if rc["snapping_rule_enum"].strip() != exp_rule or rc["export_rows_mode"].strip() != exp_mode:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Unexpected rule/mode for '{req_role}' in facade_snapping_cfg.csv.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Unexpected rule/mode for '{req_role}' in facade_snapping_cfg.csv.")
        rt_cfg, st_cfg = by_role["TRANSIT_ROUTE"], by_role["TRANSIT_STOP"]
        stop_op_raw = st_cfg["default_operator_fallback"].strip()
        if not stop_op_raw or stop_op_raw.upper() == "NONE":
            logger.error("[REG-SUPER-01] [GLOBAL-ARC-25] Empty or NONE default_operator_fallback for TRANSIT_STOP.")
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Empty or NONE default_operator_fallback for TRANSIT_STOP.")

        gtfs_rt = self.load_cfg_csv_to_temp_table(
            "enrich_gtfs_layer_res12.gtfs_route_types_cfg_csv", "tmp_cfg_gtfs_route_types_15"
        )
        rt_whens: List[str] = []
        default_route_lbl, stop_default_type = "", ""
        for code_k, r_rt in gtfs_rt.items():
            en_rt = r_rt["enabled"].strip().lower()
            if en_rt not in {"true", "false"}:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{r_rt['enabled']}' in gtfs_route_types_cfg for '{code_k}'.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{r_rt['enabled']}' in gtfs_route_types_cfg for '{code_k}'.")
            if en_rt != "true":
                continue
            r_lbl = r_rt["route_label"].strip().replace("'", "''")
            s_lbl = r_rt["stop_label"].strip().replace("'", "''")
            if not r_lbl or not s_lbl:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Empty route_label/stop_label in gtfs_route_types_cfg for '{code_k}'.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Empty route_label/stop_label in gtfs_route_types_cfg for '{code_k}'.")
            rt_whens.append(f"WHEN '{code_k.strip().replace(chr(39), chr(39) * 2)}' THEN '{r_lbl}'")
            if code_k.strip() == "3" or (not default_route_lbl and r_rt["mode"].strip().lower() == "bus"):
                default_route_lbl, stop_default_type = r_lbl, s_lbl
        if not rt_whens or not default_route_lbl or not stop_default_type:
            logger.error("[REG-SUPER-01] [GLOBAL-ARC-25] Missing active bus route_type in gtfs_route_types_cfg.csv.")
            raise ValueError("[REG-SUPER-01] [GLOBAL-ARC-25] Missing active bus route_type in gtfs_route_types_cfg.csv.")
        route_type_case_sql = (
            f"CASE COALESCE(CAST(misc.route_type AS VARCHAR), '') {' '.join(rt_whens)} "
            f"ELSE COALESCE(CAST(misc.route_type AS VARCHAR), '{default_route_lbl}') END"
        )

        nuis_cfg = self.load_cfg_csv_to_temp_table(
            "enrich_gtfs_layer_res12.local_nuisances_cfg_csv", "tmp_cfg_local_nuisances_15"
        )
        nuis_rows: Dict[str, Dict[str, str]] = {}
        for col_name in _TRANSIT_NUIS_COLS:
            if col_name not in nuis_cfg:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing '{col_name}' in local_nuisances_cfg.csv.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Missing '{col_name}' in local_nuisances_cfg.csv.")
            r_n = nuis_cfg[col_name]
            en_n = r_n["enabled"].strip().lower()
            if en_n not in {"true", "false"}:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{r_n['enabled']}' for '{col_name}'.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid enabled='{r_n['enabled']}' for '{col_name}'.")
            if r_n["filter_sql_rule_enum"].strip() != "ROUTE_TYPE_IN" or r_n["geom_measurement_rule_enum"].strip() != "LINE_TRACE_DISTANCE_M":
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid filter/geom rule for '{col_name}' in local_nuisances_cfg.csv.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Invalid filter/geom rule for '{col_name}' in local_nuisances_cfg.csv.")
            csv_k = int(r_n["h3_res8_halo_ring_k"].strip())
            if csv_k != ini_halo_k:
                logger.error(f"[REG-SUPER-01] [GLOBAL-ARC-25] Mismatch h3_res8_halo_ring_k={csv_k} vs INI={ini_halo_k} for '{col_name}'.")
                raise ValueError(f"[REG-SUPER-01] [GLOBAL-ARC-25] Mismatch h3_res8_halo_ring_k={csv_k} vs INI={ini_halo_k} for '{col_name}'.")
            nuis_rows[col_name] = r_n

        return {
            "halo_ring_k": ini_halo_k,
            "route_enabled_sql": "TRUE" if rt_cfg["enabled"].strip().lower() == "true" else "FALSE",
            "stop_enabled_sql": "TRUE" if st_cfg["enabled"].strip().lower() == "true" else "FALSE",
            "route_bbox_pad_m": float(rt_cfg["bbox_pad_m"]),
            "route_snap_max_dist_m": float(rt_cfg["snap_max_dist_m"]),
            "stop_snap_max_dist_m": float(st_cfg["snap_max_dist_m"]),
            "stop_default_op": stop_op_raw.replace("'", "''"),
            "stop_default_type": stop_default_type,
            "route_type_case_sql": route_type_case_sql,
            "rl_vals": self.parse_pipe_to_sql_in_list(nuis_rows["dist_rail_track_m"]["filter_values_pipe"], lowercase=True) if nuis_rows["dist_rail_track_m"]["enabled"].strip().lower() == "true" else "'__DISABLED__'",
            "tr_vals": self.parse_pipe_to_sql_in_list(nuis_rows["dist_tram_track_m"]["filter_values_pipe"], lowercase=True) if nuis_rows["dist_tram_track_m"]["enabled"].strip().lower() == "true" else "'__DISABLED__'",
            "bu_vals": self.parse_pipe_to_sql_in_list(nuis_rows["dist_bus_route_m"]["filter_values_pipe"], lowercase=True) if nuis_rows["dist_bus_route_m"]["enabled"].strip().lower() == "true" else "'__DISABLED__'",
            "fb_rl": float(nuis_rows["dist_rail_track_m"]["fallback_max_dist_m"]),
            "fb_tr": float(nuis_rows["dist_tram_track_m"]["fallback_max_dist_m"]),
            "fb_bu": float(nuis_rows["dist_bus_route_m"]["fallback_max_dist_m"]),
            "nuis_rows": nuis_rows,
        }

    def generate_enrich_gtfs_audit_report(
        self: Any, out_dir: Path, out_features_table: str, out_nuisances_table: str
    ) -> Tuple[Path, Path]:
        """2. Materializes reports/audit_enrich_gtfs_layer.parquet and writes reports/01_report_enrich_gtfs_layer.txt."""
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq = reports_dir / "audit_enrich_gtfs_layer.parquet"
        report_txt = reports_dir / "01_report_enrich_gtfs_layer.txt"
        cfgs = self.load_enrich_gtfs_cfgs()
        nuis_rows: Dict[str, Dict[str, str]] = cfgs["nuis_rows"]

        sub_queries: List[str] = []
        for idx, col_name in enumerate(_TRANSIT_NUIS_COLS, start=1):
            fb = float(nuis_rows[col_name]["fallback_max_dist_m"])
            sub_queries.append(
                f"SELECT {idx}::INTEGER AS ord_idx, '{col_name}'::VARCHAR AS dist_col_name, {fb}::DOUBLE AS fallback_max_dist_m, "
                f"ROUND(COALESCE(MIN({col_name}), {fb}), 1)::DOUBLE AS min_m, "
                f"ROUND(COALESCE(QUANTILE_CONT({col_name}, 0.10), {fb}), 1)::DOUBLE AS p10_m, "
                f"ROUND(COALESCE(MEDIAN({col_name}), {fb}), 1)::DOUBLE AS median_m, "
                f"ROUND(COALESCE(QUANTILE_CONT({col_name}, 0.90), {fb}), 1)::DOUBLE AS p90_m, "
                f"ROUND(COALESCE(COUNT(*) FILTER (WHERE {col_name} >= {fb}) * 100.0 / NULLIF(COUNT(*), 0), 100.0), 2)::DOUBLE AS pct_at_fallback_cap, "
                f"CASE WHEN COUNT(*) > 0 AND COUNT(*) FILTER (WHERE {col_name} >= {fb}) = COUNT(*) THEN 'WARN_100PCT_CAP' ELSE 'OK' END::VARCHAR AS status "
                f"FROM {out_nuisances_table}"
            )
        union_sql = (
            "SELECT dist_col_name, fallback_max_dist_m, min_m, p10_m, median_m, p90_m, pct_at_fallback_cap, status "
            "FROM (" + " UNION ALL ".join(sub_queries) + ") ORDER BY ord_idx ASC"
        )
        pq_rows = self.export_audit_parquet(union_sql, audit_pq)

        f_stats = self.conn.execute(
            f"SELECT COUNT(*)::BIGINT, COUNT(*) FILTER (WHERE h3_res12 > 0)::BIGINT, "
            f"COUNT(*) FILTER (WHERE h3_res12 = 0)::BIGINT FROM {out_features_table}"
        ).fetchone()
        n_stats = self.conn.execute(
            f"SELECT COUNT(*)::BIGINT, COUNT(*) FILTER (WHERE n_stops > 0)::BIGINT, "
            f"COUNT(*) FILTER (WHERE n_routes > 0)::BIGINT, COUNT(*) FILTER (WHERE has_tram)::BIGINT, "
            f"COUNT(*) FILTER (WHERE has_bus)::BIGINT FROM {out_nuisances_table}"
        ).fetchone()
        tot_stops, snap_stops, unsnap_stops = (int(f_stats[0]), int(f_stats[1]), int(f_stats[2])) if f_stats else (0, 0, 0)
        tot_mags, mag_stops, mag_routes, mag_tram, mag_bus = (int(n_stats[0]), int(n_stats[1]), int(n_stats[2]), int(n_stats[3]), int(n_stats[4])) if n_stats else (0, 0, 0, 0, 0)
        snap_pct = round(snap_stops * 100.0 / tot_stops, 2) if tot_stops > 0 else 0.0

        bad_wkb: List[str] = []
        for tbl in (out_features_table, out_nuisances_table):
            for desc_r in self.conn.execute(f"DESCRIBE {tbl}").fetchall():
                col_n, col_t = str(desc_r[0]), str(desc_r[1])
                if col_n.lower() in ("geometry", "geom") or col_n.lower().startswith("wkb") or col_t.upper().startswith("GEOMETRY"):
                    bad_wkb.append(f"{tbl}.{col_n}:{col_t}")

        capped_cols = [str(r[0]) for r in pq_rows if str(r[7]) != "OK"]
        t1_rows: List[Tuple[str, ...]] = [
            (str(r[0]), f"{float(r[1]):.1f}m", f"{float(r[2]):.1f}m", f"{float(r[3]):.1f}m", f"{float(r[4]):.1f}m", f"{float(r[5]):.1f}m", f"{float(r[6]):.2f}%", str(r[7]))
            for r in pq_rows
        ]
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_GTFS_SNAPPING_COVERAGE",
                f"stops={tot_stops:,} (snapped={snap_stops:,} [{snap_pct:.2f}%], unsnapped={unsnap_stops:,}) | magnets={tot_mags:,} (with_stops={mag_stops:,}, with_routes={mag_routes:,}, tram={mag_tram:,}, bus={mag_bus:,})",
                "OK" if (tot_stops == 0 or snap_stops > 0) else "WARN",
            ),
            (
                "PROBE_TRANSIT_NUISANCES_FALLBACK_CAP",
                f"capped_100pct_cols={len(capped_cols)} ({', '.join(capped_cols) if capped_cols else 'NONE'})",
                "OK" if not capped_cols else "WARN",
            ),
            (
                "PROBE_ZERO_WKB_SCALAR",
                f"wkb_violations={len(bad_wkb)} ({', '.join(bad_wkb) if bad_wkb else 'NONE'})",
                "OK" if not bad_wkb else "FAIL",
            ),
        ]
        t1_str = format_ascii_table(("Distance_Column", "Fallback_Cap", "Min_m", "P10_m", "Median_m", "P90_m", "Pct_At_Cap", "Status"), t1_rows)
        t2_str = format_ascii_table(("Diagnostic Probe", "Metric / Breakdown", "Status"), t2_rows)
        report_txt.write_text(
            "\n".join([
                "=" * 120,
                "REPORT 01 — STAGE 15 LEAN GTFS LAYER ENRICHMENT RES 12 (SNAPPING & 3 TRANSIT NUISANCES)",
                "=" * 120, "",
                "--- TABLE 1: 3 TRANSIT LINEAR NUISANCE DISTRIBUTIONS (HALO H3_RES8 K=3) ---", t1_str, "",
                "--- TABLE 2: GTFS SNAPPING, FALLBACK CAP & ZERO-WKB PROBES ---", t2_str, "",
            ]),
            encoding="utf-8",
        )
        return audit_pq, report_txt
