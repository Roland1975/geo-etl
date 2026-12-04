# core/mixins/probe_regional_macro_routes/mixin_macro_routes_audit.py

from pathlib import Path
from typing import Any, Dict, List, Tuple
import duckdb

from core.utils.utils_execution import coalesce_valhalla_r7_tasks, load_valhalla_routing_profiles_csv
from core.utils.utils_stats import format_ascii_table


class MacroRoutesAuditMixin:
    """
    [REG-VAL-05], [REG-VAL-06] & [GLOBAL-ARC-43] Loads routing_tuples_cfg.csv into DuckDB and emits
    audit_macro_routes_res9.parquet + 01_report_macro_routes_and_transit_probes.txt.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def get_routing_tuples_36_cfg(self: Any) -> Dict[str, Dict[str, str]]:
        """1. Loads routing_tuples_cfg.csv into tmp_cfg_routing_tuples_36 and caches row dicts."""
        return self.load_cfg_csv_to_temp_table(
            "probe_regional_macro_routes.routing_tuples_cfg_csv", "tmp_cfg_routing_tuples_36"
        )

    def _build_macro_tasks_and_probe_plan(
        self: Any,
        batches: List[Tuple[int, List[Tuple[int, float, float]], Dict[str, List[Tuple[int, float, float]]]]],
        parent_origins: List[Tuple[int, float, float]],
        src_step: int,
        tgt_step: int,
    ) -> Tuple[
        List[Tuple[str, List[Any], List[Tuple[int, float, float]]]],
        List[Tuple[int, float, float]],
        Dict[int, Tuple[int, float, float]],
        Dict[int, List[int]],
    ]:
        """1. Coalesces sibling block_res8 macro matrix batches by configured parent H3 res and deduplicates /route probes."""
        matrix_modes = [p["mode"] for p in load_valhalla_routing_profiles_csv(self.config) if p["is_matrix_routable"]]
        coalesce_res = int(self.config["global.valhalla_coalesce_parent_h3_res"])
        max_eff_src = int(self.config["probe_regional_macro_routes.valhalla_max_eff_src_step"])
        dedup_min_parents = int(self.config["probe_regional_macro_routes.probe_dedup_min_parents"])
        hub_min_dist_m = float(self.config["probe_regional_macro_routes.hub_min_dist_m"])
        hub_prio_cats = [str(x) for x in self.config["probe_regional_macro_routes.hub_priority_macro_cats"]]
        block_mode_items: List[Tuple[int, str, List[Any], List[Tuple[int, float, float]]]] = []
        for blk, s_list, t_map in batches:
            for m in matrix_modes:
                if t_map.get(m):
                    t_list = t_map[m]
                    t_ids = frozenset(pt[0] for pt in t_list)
                    block_mode_items.append((blk, m, [(s[0], s[1], s[2], t_ids) for s in s_list], t_list))
        tasks_spec = coalesce_valhalla_r7_tasks(block_mode_items, src_step, tgt_step, coalesce_res, max_eff_src)

        if len(parent_origins) > dedup_min_parents:
            probe_origins: List[Tuple[int, float, float]] = []
            fanout_by_rep: Dict[int, List[int]] = {}
            rep_by_blk: Dict[int, int] = {}
            for r in self.conn.execute(
                "SELECT block_res8, parent_res9, lon, lat FROM tmp_macro_sampled_parents ORDER BY block_res8 ASC, is_auto_routable DESC, parent_res9 ASC"
            ).fetchall():
                blk, r9, lon, lat = int(r[0]), int(r[1]), float(r[2]), float(r[3])
                if blk not in rep_by_blk:
                    rep_by_blk[blk] = r9
                    probe_origins.append((r9, lon, lat))
                    fanout_by_rep[r9] = [r9]
                else:
                    fanout_by_rep[rep_by_blk[blk]].append(r9)
            p_src_sql = "(SELECT * FROM tmp_macro_sampled_parents QUALIFY row_number() OVER (PARTITION BY block_res8 ORDER BY is_auto_routable DESC, parent_res9 ASC) = 1)"
        else:
            probe_origins = list(parent_origins)
            fanout_by_rep = {orig[0]: [orig[0]] for orig in parent_origins}
            p_src_sql = "tmp_macro_sampled_parents"

        hub_cats_sql = ", ".join(f"'{cat}'" for cat in hub_prio_cats)
        hub_primary = hub_prio_cats[0]
        hub_min_d2 = hub_min_dist_m * hub_min_dist_m
        q_hubs = (
            f"SELECT p.parent_res9, t.target_res11, t.lat, t.lon, "
            f"((t.x_3812 - p.x_3812)*(t.x_3812 - p.x_3812) + (t.y_3812 - p.y_3812)*(t.y_3812 - p.y_3812)) AS d2 "
            f"FROM {p_src_sql} p JOIN tmp_macro_unique_targets t "
            f"ON t.macro_cat IN ({hub_cats_sql}) "
            f"AND ((t.x_3812 - p.x_3812)*(t.x_3812 - p.x_3812) + (t.y_3812 - p.y_3812)*(t.y_3812 - p.y_3812)) > {hub_min_d2} "
            f"QUALIFY row_number() OVER (PARTITION BY p.parent_res9 ORDER BY (t.macro_cat = '{hub_primary}') DESC, d2 ASC, t.target_res11 ASC) = 1"
        )
        hub_by_r9 = {int(r[0]): (int(r[1]), float(r[2]), float(r[3])) for r in self.conn.execute(q_hubs).fetchall()}
        return tasks_spec, probe_origins, hub_by_r9, fanout_by_rep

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
        pq_rows = self.export_audit_parquet(q_audit, audit_pq)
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

        max_stored_tt = int(self.config["global.valhalla_max_stored_tt_sec"])
        probe_row = self.conn.execute(
            f"WITH clamped AS (SELECT tt_transit_hub_s, "
            f"LEAST({max_stored_tt}, GREATEST(1, tt_transit_hub_s))::DOUBLE AS c_tr_s, "
            f"LEAST({max_stored_tt}, GREATEST(1, tt_auto_hub_s))::DOUBLE AS c_au_s FROM {out_probes_table}), "
            f"scored AS (SELECT tt_transit_hub_s, c_tr_s, c_au_s, "
            f"ROUND(c_tr_s / GREATEST(1.0, c_au_s), 2)::DOUBLE AS c_ratio FROM clamped) "
            f"SELECT COUNT(*), ROUND(COALESCE(MEDIAN(c_tr_s), 0.0), 1), ROUND(COALESCE(MEDIAN(c_au_s), 0.0), 1), "
            f"ROUND(COALESCE(MEDIAN(c_ratio), 1.0), 2), ROUND(COALESCE(MIN(c_ratio), 1.0), 2), "
            f"ROUND(COALESCE(MAX(c_ratio), 1.0), 2), ROUND(COALESCE(MAX(tt_transit_hub_s), 0.0), 1), "
            f"COUNT(*) FILTER (WHERE c_ratio > 50.0), ROUND(COALESCE(MAX(c_tr_s), 0.0), 1) FROM scored"
        ).fetchone() or (0, 0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0, 0.0)
        p_cnt, max_tr_s, ext_rat, max_c_tr_s = int(probe_row[0]), float(probe_row[6]), int(probe_row[7]), float(probe_row[8])
        tot_r9_row = self.conn.execute(
            "SELECT COUNT(*), COUNT(*) FILTER (WHERE NOT is_auto_routable) FROM tmp_macro_sampled_parents"
        ).fetchone() or (0, 0)
        tot_r9, non_auto_r9 = int(tot_r9_row[0]), int(tot_r9_row[1])
        cov_by_mode: Dict[str, int] = {}
        for r in pq_rows:
            m_key, cov_c = str(r[1]), int(r[3])
            cov_by_mode[m_key] = min(cov_by_mode[m_key], cov_c) if m_key in cov_by_mode else cov_c
        auto_miss = max(0, tot_r9 - cov_by_mode["auto"]) if "auto" in cov_by_mode else 0
        cov_parts = ", ".join(f"{m}={cov_by_mode[m]:,}/{tot_r9:,}" for m in ("auto", "bicycle", "pedestrian") if m in cov_by_mode) or "none"
        t2_rows: List[Tuple[str, ...]] = [
            (
                "PROBE_TRANSIT_VS_AUTO_HUB_RATIO",
                (
                    f"probed_res9_parents={p_cnt} | med_transit={float(probe_row[1]):.1f}s | "
                    f"max_tt_transit_s={max_tr_s:.1f}s | med_auto={float(probe_row[2]):.1f}s | ratio(med/min/max)="
                    f"{float(probe_row[3]):.2f}/{float(probe_row[4]):.2f}/{float(probe_row[5]):.2f} | "
                    f"extreme_ratio_cnt(>50x)={ext_rat}"
                ),
                "WARN" if (p_cnt == 0 or (p_cnt > 100 and (max_c_tr_s > 7200.0 or ext_rat > 0))) else "OK",
            ),
            (
                "PROBE_MACRO_RES9_COVERAGE",
                f"total_res9_parents={tot_r9:,} | non_auto_anchors={non_auto_r9:,}/{tot_r9:,} | min_covered_by_mode=({cov_parts}) | auto_missing_res9={auto_miss}/{tot_r9}",
                "WARN" if (tot_r9 > 100 and auto_miss > 0) else "OK",
            ),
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
