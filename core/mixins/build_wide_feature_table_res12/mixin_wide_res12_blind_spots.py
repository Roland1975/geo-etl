# core/mixins/build_wide_feature_table_res12/mixin_wide_res12_blind_spots.py

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import duckdb
import h3.api.basic_int as h3_int
import pyarrow as pa

_ISO_CNT_RE = re.compile(r"^(.+)_(\d+)m_(pedestrian|bicycle|transit|auto)_count$")
_ISO_BOOL_RE = re.compile(r"^is_(.+)_(\d+)m_(pedestrian|bicycle|transit|auto)$")
_FAM_BATCH_SIZE, _AGG_BATCH_SIZE, _MIN_STARVATION_ZONE_CELLS = 200, 100, 100
_MOTORWAY_STRUCTURAL_SLUGS = ("highway_motorway_onramp", "highway_motorway_axis")
_STRUCTURAL_MW_WARN_PCT, _UNKNOWN_WARN_PCT = 5.0, 1.0


class WideRes12BlindSpotsMixin:
    """[REG-WIDE-02] [REG-WIDE-01] [GLOBAL-ARC-10] [GLOBAL-ARC-43] [GLOBAL-ARC-51] [TOOL-AUDIT-00] Executes the 5 non-blocking DuckDB blind-spot probes on Stage 52 wide_feature_{bool,count}_res12."""
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]

    def _run_spatial_orphans_and_dead_targets(self: Any, bool_expr: str, count_expr: str, magnet_index_expr: Optional[str], origins_res11_expr: Optional[str], targets_exprs: Dict[str, Optional[str]], tt_edges_expr: Optional[str]) -> Dict[str, Any]:
        """1. Runs PROBE_SPATIAL_ORPHANS (1 km metric grid [GLOBAL-ARC-51]) and PROBE_DEAD_TARGETS."""
        bool_cols = self.get_relation_columns(bool_expr)
        transit_cols, ped_cols = [c for c in bool_cols if c.startswith("is_") and c.endswith("_transit")], [c for c in bool_cols if c.startswith("is_") and c.endswith("_pedestrian")]
        bbox_3035: Optional[Tuple[float, float, float, float]] = None
        has_mag = bool(magnet_index_expr and self.get_relation_columns(magnet_index_expr))
        if has_mag and magnet_index_expr is not None:
            r_bb = self.conn.execute(f"SELECT MIN(ST_XMin(geometry))::DOUBLE, MIN(ST_YMin(geometry))::DOUBLE, MAX(ST_XMax(geometry))::DOUBLE, MAX(ST_YMax(geometry))::DOUBLE FROM {magnet_index_expr} WHERE geometry IS NOT NULL").fetchone()
            if r_bb and r_bb[0] is not None:
                bbox_3035 = (float(r_bb[0]), float(r_bb[1]), float(r_bb[2]), float(r_bb[3]))

        tgt_parts: List[str] = []
        for t_key, anchor_col in (("targets_0d", "target_res11"), ("targets_1d", "target_res11"), ("targets_2d_s1", "anchor_res11"), ("targets_2d_sn", "anchor_res11")):
            t_expr = targets_exprs[t_key] if t_key in targets_exprs else None
            t_cols = set(self.get_relation_columns(t_expr)) if t_expr else set()
            if t_expr and t_cols:
                coloc_e, r9_e = ("COALESCE(is_colocated_origin_res11, TRUE)::BOOLEAN" if "is_colocated_origin_res11" in t_cols else "TRUE::BOOLEAN"), ("COALESCE(target_res9, 0)::BIGINT" if "target_res9" in t_cols else "0::BIGINT")
                w_e, tc_e = ("walk_s_m::VARCHAR" if "walk_s_m" in t_cols else "'0:0'::VARCHAR"), ("tc_s_m::VARCHAR" if "tc_s_m" in t_cols else "'0:0'::VARCHAR")
                tgt_parts.append(f"SELECT tuple_slug::VARCHAR AS tuple_slug, {anchor_col}::BIGINT AS anchor_res11, {r9_e} AS target_res9, x_3812::DOUBLE AS tx, y_3812::DOUBLE AS ty, lat::DOUBLE AS lat, lon::DOUBLE AS lon, {coloc_e} AS is_colocated, {w_e} AS walk_s_m, {tc_e} AS tc_s_m FROM {t_expr} WHERE x_3812 IS NOT NULL AND y_3812 IS NOT NULL")
        has_tgts = bool(tgt_parts)
        if has_tgts:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_bs_targets AS " + " UNION ALL ".join(tgt_parts))
            has_tgts = int((self.conn.execute("SELECT COUNT(*) FROM tmp_bs_targets").fetchone() or (0,))[0]) > 0

        transit_orphans, ped_orphans, pop_cnt = 0, 0, 0
        orphan_samples: List[Dict[str, Any]] = []
        if has_mag and magnet_index_expr is not None and has_tgts and (transit_cols or ped_cols):
            has_t_e = f"COALESCE(list_contains([{', '.join(f'b.{c}' for c in transit_cols)}], TRUE), FALSE)" if transit_cols else "FALSE"
            has_p_e = f"COALESCE(list_contains([{', '.join(f'b.{c}' for c in ped_cols)}], TRUE), FALSE)" if ped_cols else "FALSE"
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_bs_pop AS SELECT c.h3_res12::BIGINT AS h3_res12, c.total_local_buildings_count::INTEGER AS n_bld, c.total_local_bosa_units_count::INTEGER AS n_bosa, ST_XMin(m.geometry)::DOUBLE AS ox, ST_YMin(m.geometry)::DOUBLE AS oy, ({has_t_e})::BOOLEAN AS has_t, ({has_p_e})::BOOLEAN AS has_p FROM {count_expr} c JOIN {magnet_index_expr} m ON c.h3_res12 = m.h3_res12 LEFT JOIN {bool_expr} b ON c.h3_res12 = b.h3_res12 WHERE (c.total_local_buildings_count > 0 OR c.total_local_bosa_units_count > 0) AND m.geometry IS NOT NULL")
            pop_cnt = int((self.conn.execute("SELECT COUNT(*) FROM tmp_bs_pop").fetchone() or (0,))[0])
            if pop_cnt > 0:
                self.load_cfg_csv_to_temp_table("prep_targets_0d_point.routing_tuples_cfg_csv", "tmp_cfg_routing_bs_52")
                self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_bs_tgrid AS SELECT DISTINCT f.tuple_slug, f.tx, f.ty, f.elig_ped, f.elig_tc, (FLOOR(f.tx / 1000.0)::BIGINT + dx.dx) AS gx, (FLOOR(f.ty / 1000.0)::BIGINT + dy.dy) AS gy FROM (SELECT t.tuple_slug, t.tx, t.ty, (COALESCE(NULLIF(TRIM(rt.walk_s_m), ''), NULLIF(TRIM(t.walk_s_m), ''), '0:0') != '0:0') AS elig_ped, (COALESCE(NULLIF(TRIM(rt.tc_s_m), ''), NULLIF(TRIM(t.tc_s_m), ''), '0:0') != '0:0') AS elig_tc FROM tmp_bs_targets t LEFT JOIN tmp_cfg_routing_bs_52 rt ON t.tuple_slug = rt.tuple_slug WHERE COALESCE(NULLIF(TRIM(rt.walk_s_m), ''), NULLIF(TRIM(t.walk_s_m), ''), '0:0') != '0:0' OR COALESCE(NULLIF(TRIM(rt.tc_s_m), ''), NULLIF(TRIM(t.tc_s_m), ''), '0:0') != '0:0') f CROSS JOIN (VALUES (-1),(0),(1)) dx(dx) CROSS JOIN (VALUES (-1),(0),(1)) dy(dy)")
                for kind, flag_col, elig_col, active in (("transit", "has_t", "elig_tc", bool(transit_cols)), ("pedestrian", "has_p", "elig_ped", bool(ped_cols))):
                    if not active:
                        continue
                    rows = self.conn.execute(f"WITH o AS (SELECT h3_res12, n_bld, n_bosa, ox, oy, FLOOR(ox / 1000.0)::BIGINT AS gx, FLOOR(oy / 1000.0)::BIGINT AS gy FROM tmp_bs_pop WHERE NOT {flag_col}), m AS (SELECT o.h3_res12, o.ox, o.oy, o.n_bld, o.n_bosa, MIN(SQRT((o.ox - t.tx)*(o.ox - t.tx) + (o.oy - t.ty)*(o.oy - t.ty))) AS min_d, ARG_MIN(t.tuple_slug, (o.ox - t.tx)*(o.ox - t.tx) + (o.oy - t.ty)*(o.oy - t.ty)) AS slug FROM o JOIN tmp_bs_tgrid t ON o.gx = t.gx AND o.gy = t.gy AND t.{elig_col} WHERE (o.ox - t.tx)*(o.ox - t.tx) + (o.oy - t.ty)*(o.oy - t.ty) < 1000000.0 GROUP BY 1, 2, 3, 4, 5) SELECT COUNT(*) OVER() AS tot, h3_res12, ox, oy, n_bld, n_bosa, ROUND(min_d, 1), slug FROM m ORDER BY n_bosa DESC, n_bld DESC, min_d ASC LIMIT 80").fetchall()
                    cnt = int(rows[0][0]) if rows else 0
                    transit_orphans, ped_orphans = (cnt, ped_orphans) if kind == "transit" else (transit_orphans, cnt)
                    orphan_samples.extend({"h3_res12": int(r[1]), "kind": kind, "x_3035": float(r[2]), "y_3035": float(r[3]), "n_buildings": int(r[4]), "n_bosa_units": int(r[5]), "min_target_dist_m": float(r[6]), "nearest_slug": str(r[7])} for r in rows)
        orphan_samples = sorted(orphan_samples, key=lambda d: (-int(d["n_bosa_units"]), -int(d["n_buildings"]), float(d["min_target_dist_m"])))[:80]

        dead_total, total_targets, actionable_dead, structural_mw_dead, mw_total = 0, 0, 0, 0, 0
        dead_by_slug: List[Dict[str, Any]] = []; dead_samples: List[Dict[str, Any]] = []
        if has_tgts and tt_edges_expr and self.get_relation_columns(tt_edges_expr):
            has_orig = bool(origins_res11_expr and self.get_relation_columns(origins_res11_expr))
            r6_src = magnet_index_expr if (has_mag and magnet_index_expr is not None) else (bool_expr if "h3_res8" in bool_cols else (origins_res11_expr if has_orig else None))
            halo_r6 = sorted({int(n) for (r6,) in (self.conn.execute(f"SELECT DISTINCT h3_to_parent_macro(h3_res8, 6)::BIGINT FROM {r6_src} WHERE h3_res8 > 0").fetchall() if r6_src else []) if r6 and int(r6) > 0 for n in h3_int.grid_disk(int(r6), 1)})
            scope_f = ""
            if halo_r6:
                self.conn.register("v_bs_scope_r6", pa.table({"r6": pa.array(halo_r6, type=pa.int64())}))
                try:
                    self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_bs_scope_r6 AS SELECT r6 FROM v_bs_scope_r6")
                finally:
                    self.conn.unregister("v_bs_scope_r6")
                r9_k = "COALESCE(NULLIF(u.target_res9, 0), NULLIF(o.h3_res9, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 9))" if (has_orig and origins_res11_expr is not None) else "COALESCE(NULLIF(u.target_res9, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 9))"
                scope_f = f" AND h3_to_parent_macro({r9_k}, 6) IN (SELECT r6 FROM tmp_bs_scope_r6)"
            proj_sql = f"SELECT u.tuple_slug, COALESCE(NULLIF(o.anchor_res12, 0), h3_latlng_to_cell_udf(u.lat, u.lon, 12))::BIGINT AS target_res12, FIRST(u.tx) AS tx, FIRST(u.ty) AS ty, BOOL_OR(u.is_colocated)::BOOLEAN AS is_colocated FROM tmp_bs_targets u LEFT JOIN {origins_res11_expr} o ON u.anchor_res11 = o.origin_res11 WHERE u.anchor_res11 IS NOT NULL AND u.anchor_res11 > 0{scope_f} GROUP BY 1, 2" if (has_orig and origins_res11_expr is not None) else f"SELECT u.tuple_slug, h3_latlng_to_cell_udf(u.lat, u.lon, 12)::BIGINT AS target_res12, FIRST(u.tx) AS tx, FIRST(u.ty) AS ty, BOOL_OR(u.is_colocated)::BOOLEAN AS is_colocated FROM tmp_bs_targets u WHERE u.lat IS NOT NULL AND u.lon IS NOT NULL{scope_f} GROUP BY 1, 2"
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_bs_proj_tgts AS {proj_sql}")
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_bs_dead_tgts AS SELECT t.tuple_slug, t.target_res12, t.tx, t.ty, t.is_colocated FROM tmp_bs_proj_tgts t LEFT JOIN (SELECT DISTINCT target_res12 FROM {tt_edges_expr}) e ON t.target_res12 = e.target_res12 WHERE t.target_res12 > 0 AND e.target_res12 IS NULL")
            for slug, tot, dead, dead_nc in self.conn.execute("SELECT p.tuple_slug, COUNT(*) AS tot, COUNT(d.target_res12) AS dead, COUNT(d.target_res12) FILTER (WHERE NOT d.is_colocated) AS dead_non_coloc FROM tmp_bs_proj_tgts p LEFT JOIN tmp_bs_dead_tgts d ON p.tuple_slug = d.tuple_slug AND p.target_res12 = d.target_res12 WHERE p.target_res12 > 0 GROUP BY 1 ORDER BY dead DESC, p.tuple_slug ASC").fetchall():
                t_i, d_i, nc_i = int(tot), int(dead), int(dead_nc)
                total_targets, dead_total = total_targets + t_i, dead_total + d_i
                if str(slug) in _MOTORWAY_STRUCTURAL_SLUGS:
                    mw_total, structural_mw_dead, actionable_dead = mw_total + t_i, structural_mw_dead + nc_i, actionable_dead + (d_i - nc_i)
                else:
                    actionable_dead += d_i
                if d_i > 0:
                    dead_by_slug.append({"tuple_slug": str(slug), "dead_count": d_i, "total_targets": t_i, "dead_pct": round(d_i * 100.0 / max(1, t_i), 2)})
            dead_samples = [{"x_3035": float(r[0]), "y_3035": float(r[1]), "tuple_slug": str(r[2]), "target_res12": int(r[3])} for r in self.conn.execute("SELECT tx, ty, tuple_slug, target_res12 FROM tmp_bs_dead_tgts ORDER BY tuple_slug, target_res12 LIMIT 80").fetchall()]
        structural_mw_pct = round(structural_mw_dead * 100.0 / max(1, mw_total), 2) if mw_total > 0 else 0.0
        dead_status = "WARN" if (actionable_dead > 0 or structural_mw_pct >= _STRUCTURAL_MW_WARN_PCT) else "OK"
        dead_metric = float(actionable_dead if actionable_dead > 0 else (structural_mw_dead if structural_mw_pct >= _STRUCTURAL_MW_WARN_PCT else 0))
        self.conn.execute("DROP TABLE IF EXISTS tmp_bs_targets; DROP TABLE IF EXISTS tmp_bs_pop; DROP TABLE IF EXISTS tmp_bs_tgrid; DROP TABLE IF EXISTS tmp_bs_scope_r6; DROP TABLE IF EXISTS tmp_bs_proj_tgts; DROP TABLE IF EXISTS tmp_bs_dead_tgts;")
        return {"spatial_orphans": {"status": "WARN" if (transit_orphans + ped_orphans) > 0 else "OK", "transit_orphans": transit_orphans, "pedestrian_orphans": ped_orphans, "populated_cells": pop_cnt, "samples": orphan_samples}, "dead_targets": {"status": dead_status, "dead_total": dead_total, "total_targets": total_targets, "dead_pct": round(dead_total * 100.0 / max(1, total_targets), 2) if total_targets > 0 else 0.0, "actionable_dead_total": actionable_dead, "structural_motorway_dead": structural_mw_dead, "motorway_targets_total": mw_total, "structural_motorway_pct": structural_mw_pct, "metric_value": dead_metric, "by_slug": dead_by_slug[:30], "samples": dead_samples}, "bbox_3035": bbox_3035}

    def _run_territory_starvation_and_contours(self: Any, bool_expr: str, count_expr: str, division_lookup_expr: Optional[str], div_bridge_expr: Optional[str]) -> Dict[str, Any]:
        """2. Runs PROBE_TERRITORY_STARVATION, PROBE_MONOTONICITY_AND_BOOL_COUNT & PROBE_DEAD_HORIZON_PLATEAUS."""
        wide_cfg = self.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.wide_isochrone_tuples_cfg_csv", "tmp_cfg_wide_bs_52")
        macro_cfg = self.load_cfg_csv_to_temp_table("build_wide_feature_table_res12.macro_feature_groups_cfg_csv", "tmp_cfg_macro_bs_52")
        bool_cols, count_cols = self.get_relation_columns(bool_expr), self.get_relation_columns(count_expr)
        bool_set = set(bool_cols)

        has_dl, has_br = bool(division_lookup_expr and self.get_relation_columns(division_lookup_expr)), bool(div_bridge_expr and self.get_relation_columns(div_bridge_expr))
        dl_join = f"LEFT JOIN {division_lookup_expr} dl ON b.div_hash_id = dl.div_hash_id" if has_dl else ""
        br_join = f"LEFT JOIN (SELECT h3_cell, FIRST(NULLIF(NULLIF(TRIM(country_iso2), ''), '*') ORDER BY hierarchy_level DESC, division_id ASC) FILTER (WHERE NULLIF(NULLIF(TRIM(country_iso2), ''), '*') IS NOT NULL) AS country_iso2, FIRST(NULLIF(NULLIF(TRIM(language_zone), ''), '*') ORDER BY hierarchy_level DESC, division_id ASC) FILTER (WHERE NULLIF(NULLIF(TRIM(language_zone), ''), '*') IS NOT NULL) AS language_zone FROM {div_bridge_expr} GROUP BY 1) br ON b.h3_res9 = br.h3_cell" if has_br else ""
        c_iso = "COALESCE(NULLIF(TRIM(dl.country_iso2), ''), NULLIF(TRIM(br.country_iso2), ''), 'UNKNOWN')" if (has_dl and has_br) else ("COALESCE(NULLIF(TRIM(dl.country_iso2), ''), 'UNKNOWN')" if has_dl else ("COALESCE(NULLIF(TRIM(br.country_iso2), ''), 'UNKNOWN')" if has_br else "'UNKNOWN'"))
        l_zone = "COALESCE(NULLIF(NULLIF(TRIM(dl.language_zone), ''), '*'), NULLIF(NULLIF(TRIM(br.language_zone), ''), '*'), 'UNKNOWN')" if (has_dl and has_br) else ("COALESCE(NULLIF(NULLIF(TRIM(dl.language_zone), ''), '*'), 'UNKNOWN')" if has_dl else ("COALESCE(NULLIF(NULLIF(TRIM(br.language_zone), ''), '*'), 'UNKNOWN')" if has_br else "'UNKNOWN'"))
        self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_bs_terr AS SELECT b.h3_res12::BIGINT AS h3_res12, {c_iso}::VARCHAR AS country_iso2, {l_zone}::VARCHAR AS language_zone FROM {bool_expr} b {dl_join} {br_join}")

        col_to_fam: Dict[str, str] = {}
        for col in bool_cols:
            if col in ("has_route_tram", "has_route_bus"):
                col_to_fam[col] = "local_routes"
                continue
            m_iso = _ISO_BOOL_RE.match(col)
            slug = m_iso.group(1) if m_iso else (col[4:] if col.startswith("has_") else "")
            if slug in macro_cfg:
                col_to_fam[col] = slug
            elif slug in wide_cfg and wide_cfg[slug]["macro_feature_group"].strip() != "NONE":
                col_to_fam[col] = wide_cfg[slug]["macro_feature_group"].strip()

        fam_cols = list(col_to_fam.keys())
        zone_cells: Dict[Tuple[str, str], int] = {}; zone_fam_vals: Dict[Tuple[str, str, str], List[float]] = {}
        for i in range(0, len(fam_cols), _FAM_BATCH_SIZE):
            batch = fam_cols[i : i + _FAM_BATCH_SIZE]
            aggs = ", ".join(f"AVG(CASE WHEN b.{c} THEN 100.0 ELSE 0.0 END)::DOUBLE" for c in batch)
            for row in self.conn.execute(f"SELECT t.country_iso2, t.language_zone, COUNT(*)::BIGINT, {aggs} FROM {bool_expr} b JOIN tmp_bs_terr t ON b.h3_res12 = t.h3_res12 GROUP BY 1, 2").fetchall():
                zk = (str(row[0]), str(row[1]))
                zone_cells[zk] = int(row[2])
                for idx_c, col_name in enumerate(batch):
                    zone_fam_vals.setdefault((zk[0], zk[1], col_to_fam[col_name]), []).append(float(row[3 + idx_c] or 0.0))

        zones = sorted(zone_cells.keys())
        unknown_cells = sum(n for (c, l), n in zone_cells.items() if c == "UNKNOWN" or l == "UNKNOWN")
        unknown_pct = round(unknown_cells * 100.0 / max(1, sum(zone_cells.values())), 2)
        unknown_warn, non_unk = (unknown_cells > 0 and unknown_pct >= _UNKNOWN_WARN_PCT), [zk for zk in zones if zk[0] != "UNKNOWN" and zk[1] != "UNKNOWN"]
        low_n_zones = [f"{c}/{l} ({zone_cells[(c, l)]})" for c, l in non_unk if zone_cells[(c, l)] < _MIN_STARVATION_ZONE_CELLS]
        eval_zones = [zk for zk in non_unk if zone_cells[zk] >= _MIN_STARVATION_ZONE_CELLS]
        heatmap_rows: List[Dict[str, Any]] = []; by_fam: Dict[str, List[Tuple[Tuple[str, str], float]]] = {}
        for (c_code, l_code, fam), vals in sorted(zone_fam_vals.items()):
            avg_p, z_n = round(sum(vals) / max(1, len(vals)), 2), zone_cells[(c_code, l_code)]
            is_low_n = z_n < _MIN_STARVATION_ZONE_CELLS
            heatmap_rows.append({"country_iso2": c_code, "language_zone": l_code, "family": fam, "avg_true_pct": avg_p, "col_count": len(vals), "zone_cells": z_n, "is_low_n": is_low_n})
            if not is_low_n and c_code != "UNKNOWN" and l_code != "UNKNOWN":
                by_fam.setdefault(fam, []).append(((c_code, l_code), avg_p))
        starv_alerts: List[Dict[str, Any]] = []
        for fam, z_vals in (sorted(by_fam.items()) if len(eval_zones) >= 2 else ()):
            if len(z_vals) < 2:
                continue
            (lo_z, lo_v), (hi_z, hi_v), sv = min(z_vals, key=lambda x: x[1]), max(z_vals, key=lambda x: x[1]), sorted(v for _, v in z_vals)
            ref_v = (sv[len(sv) // 2] if len(sv) % 2 else (sv[len(sv) // 2 - 1] + sv[len(sv) // 2]) / 2.0) if len(sv) >= 3 else hi_v
            gap = round(ref_v - lo_v, 2)
            if gap >= 25.0 or (lo_v == 0.0 and hi_v >= 20.0):
                starv_alerts.append({"family": fam, "min_zone": f"{lo_z[0]}/{lo_z[1]}", "min_pct": lo_v, "max_zone": f"{hi_z[0]}/{hi_z[1]}", "max_pct": hi_v, "ref_pct": round(ref_v, 2), "gap_pp": gap})
        self.conn.execute("DROP TABLE IF EXISTS tmp_bs_terr;")

        contours_by_sm: Dict[Tuple[str, str], List[int]] = {}; parity_checks: List[Tuple[str, str]] = []
        for col in count_cols:
            m_c = _ISO_CNT_RE.match(col)
            if m_c:
                sl, c_min, mode = m_c.group(1), int(m_c.group(2)), m_c.group(3)
                contours_by_sm.setdefault((sl, mode), []).append(c_min)
                b_col = f"is_{sl}_{c_min}m_{mode}"
                if b_col in bool_set:
                    parity_checks.append((f"parity:{col}", f"(c.{col} > 0 AND NOT b.{b_col}) OR (c.{col} = 0 AND b.{b_col})"))
            elif col.endswith("_local_count") and f"has_{col[:-12]}" in bool_set:
                b_col = f"has_{col[:-12]}"
                parity_checks.append((f"parity:{col}", f"(c.{col} > 0 AND NOT b.{b_col}) OR (c.{col} = 0 AND b.{b_col})"))

        count_mono: List[Tuple[str, str]] = []; bool_mono: List[Tuple[str, str]] = []; plateau_pairs: List[Tuple[str, str, int, int, str, str]] = []
        for (sl, mode), c_list in sorted(contours_by_sm.items()):
            sc = sorted(set(c_list))
            pair_set: List[Tuple[int, int]] = [(sc[i], sc[i + 1]) for i in range(len(sc) - 1)]
            if len(sc) >= 2:
                pair_set.extend(p for p in ((sc[0], sc[-1]), (15, 60)) if p[0] in sc and p[1] in sc and p not in pair_set)
            for t1, t2 in zip(sc, sc[1:]):
                count_mono.append((f"{sl}:{t1}m->{t2}m:{mode}", f"{sl}_{t1}m_{mode}_count > {sl}_{t2}m_{mode}_count"))
                if f"is_{sl}_{t1}m_{mode}" in bool_set and f"is_{sl}_{t2}m_{mode}" in bool_set:
                    bool_mono.append((f"{sl}:{t1}m->{t2}m:{mode}", f"is_{sl}_{t1}m_{mode} AND NOT is_{sl}_{t2}m_{mode}"))
            plateau_pairs.extend((sl, mode, t_lo, t_hi, f"{sl}_{t_lo}m_{mode}_count", f"{sl}_{t_hi}m_{mode}_count") for t_lo, t_hi in pair_set)

        cnt_mono_v, bool_mono_v, parity_v = 0, 0, 0
        m3_top: List[Dict[str, Any]] = []
        for i in range(0, len(bool_mono), _AGG_BATCH_SIZE):
            chunk = bool_mono[i : i + _AGG_BATCH_SIZE]
            b_row = self.conn.execute(f"SELECT {', '.join(f'COALESCE(SUM(({expr})::INTEGER), 0)::BIGINT' for _, expr in chunk)} FROM {bool_expr}").fetchone()
            for idx_c, (lbl, _) in enumerate(chunk):
                v = int(b_row[idx_c] or 0) if b_row else 0
                if v > 0:
                    bool_mono_v += v; m3_top.append({"kind": "bool_mono", "pair": lbl, "violations": v})
        cnt_specs: List[Tuple[str, Any, str]] = [("cm", lbl, expr) for lbl, expr in count_mono]
        for idx_p, (_, _, _, _, c_lo, c_hi) in enumerate(plateau_pairs):
            cnt_specs.append(("peq", idx_p, f"{c_hi} > 0 AND {c_hi} = {c_lo}"))
            cnt_specs.append(("pact", idx_p, f"{c_hi} > 0"))
        p_eq, p_act = [0] * len(plateau_pairs), [0] * len(plateau_pairs)
        for i in range(0, len(cnt_specs), _AGG_BATCH_SIZE):
            chunk_c = cnt_specs[i : i + _AGG_BATCH_SIZE]
            c_row = self.conn.execute(f"SELECT {', '.join(f'COALESCE(SUM(({expr})::INTEGER), 0)::BIGINT' for _, _, expr in chunk_c)} FROM {count_expr}").fetchone()
            for idx_c, (tag, key, _) in enumerate(chunk_c):
                v = int(c_row[idx_c] or 0) if c_row else 0
                if tag == "cm" and v > 0:
                    cnt_mono_v += v; m3_top.append({"kind": "count_mono", "pair": str(key), "violations": v})
                elif tag == "peq":
                    p_eq[int(key)] = v
                elif tag == "pact":
                    p_act[int(key)] = v
        for i in range(0, len(parity_checks), _AGG_BATCH_SIZE):
            chunk_p = parity_checks[i : i + _AGG_BATCH_SIZE]
            m_row = self.conn.execute(f"SELECT {', '.join(f'COALESCE(SUM(({expr})::INTEGER), 0)::BIGINT' for _, expr in chunk_p)} FROM {bool_expr} b JOIN {count_expr} c ON b.h3_res12 = c.h3_res12").fetchone()
            for idx_c, (lbl, _) in enumerate(chunk_p):
                v = int(m_row[idx_c] or 0) if m_row else 0
                if v > 0:
                    parity_v += v; m3_top.append({"kind": "parity", "pair": lbl, "violations": v})
        m3_top.sort(key=lambda d: -int(d["violations"]))
        plateau_alerts: List[Dict[str, Any]] = []
        for idx_p, (sl, mode, t_lo, t_hi, _, _) in enumerate(plateau_pairs):
            eq_c, act_c = p_eq[idx_p], p_act[idx_p]
            if act_c > 0 and round(eq_c * 100.0 / float(act_c), 2) >= 98.0:
                plateau_alerts.append({"tuple_slug": sl, "mode": mode, "pair": f"{t_lo}m->{t_hi}m", "active_rows": act_c, "plateau_pct": round(eq_c * 100.0 / float(act_c), 2)})
        plateau_alerts.sort(key=lambda d: (-float(d["plateau_pct"]), -int(d["active_rows"]), str(d["tuple_slug"])))
        pairs_checked = len(count_mono) + len(bool_mono) + len(parity_checks)
        return {
            "territory_starvation": {"status": "WARN" if (starv_alerts or unknown_warn) else "OK", "zones_count": len(zones), "evaluated_zones_count": len(eval_zones), "zones": [f"{c}/{l}" for c, l in zones], "low_n_zones": low_n_zones, "min_zone_cells": _MIN_STARVATION_ZONE_CELLS, "unknown_cells": unknown_cells, "unknown_pct": unknown_pct, "unknown_warn": unknown_warn, "comparison_mode": "median" if len(eval_zones) >= 3 else "max_min", "heatmap_rows": heatmap_rows, "alerts": starv_alerts[:25]},
            "monotonicity_and_parity": {"status": "WARN" if (cnt_mono_v + bool_mono_v + parity_v) > 0 else "OK", "count_mono_viol": cnt_mono_v, "bool_mono_viol": bool_mono_v, "bool_count_mismatch": parity_v, "pairs_checked": pairs_checked, "top_violations": m3_top[:25]},
            "dead_horizon_plateaus": {"status": "WARN" if plateau_alerts else "OK", "pairs_checked": len(plateau_pairs), "alerts_count": len(plateau_alerts), "alerts": plateau_alerts[:40]},
        }

    def _build_blind_spots_diagnostics(self: Any, probe_results: Dict[str, Any]) -> Tuple[List[Tuple[str, str, str, float, str, str]], List[Dict[str, str]]]:
        """3. Builds flat rows for audit_wide_blind_spots.parquet and SSOT CSV / upstream diagnostics."""
        p1, p2, p3, p4, p5 = (probe_results[k] for k in ("spatial_orphans", "territory_starvation", "monotonicity_and_parity", "dead_horizon_plateaus", "dead_targets"))
        low_n_tag = f", low_n(<{p2['min_zone_cells']})=[{', '.join(p2['low_n_zones'])}]" if p2["low_n_zones"] else ""
        rows: List[Tuple[str, str, str, float, str, str]] = [
            ("PROBE_SPATIAL_ORPHANS", str(p1["status"]), "orphan_cells_total", float(int(p1["transit_orphans"]) + int(p1["pedestrian_orphans"])), f"transit={p1['transit_orphans']}, pedestrian={p1['pedestrian_orphans']} / populated={p1['populated_cells']}", "Audit facade_snapping_cfg.csv, gtfs_sources_cfg.csv & Stages 19, 35..37"),
            ("PROBE_TERRITORY_STARVATION", str(p2["status"]), "starvation_alerts_count", float(len(p2["alerts"]) + (1 if p2["unknown_warn"] else 0)), f"zones={p2['evaluated_zones_count']}/{p2['zones_count']} ({', '.join(p2['zones']) or 'UNKNOWN'}{low_n_tag}), unknown={p2['unknown_cells']} ({p2['unknown_pct']}%), alerts={len(p2['alerts'])}", "Audit street_lexical_rules_cfg.csv, division_levels_cfg.csv & macro_feature_groups_cfg.csv"),
            ("PROBE_MONOTONICITY_AND_BOOL_COUNT", str(p3["status"]), "total_violations", float(int(p3["count_mono_viol"]) + int(p3["bool_mono_viol"]) + int(p3["bool_count_mismatch"])), f"count_mono={p3['count_mono_viol']}, bool_mono={p3['bool_mono_viol']}, parity={p3['bool_count_mismatch']} ({p3['pairs_checked']} checks)", "Audit wide_isochrone_tuples_cfg.csv, macro_feature_groups_cfg.csv & Stage 52"),
            ("PROBE_DEAD_HORIZON_PLATEAUS", str(p4["status"]), "plateau_pairs_ge_98pct", float(p4["alerts_count"]), f"alerts={p4['alerts_count']} / {p4['pairs_checked']} contour pairs (>=98% identical)", "Audit wide_isochrone_tuples_cfg.csv, macro_feature_groups_cfg.csv, gtfs_sources_cfg.csv & Stages 35..37"),
            ("PROBE_DEAD_TARGETS", str(p5["status"]), "dead_targets_total", float(p5["metric_value"]), f"actionable={p5['actionable_dead_total']}, structural_mw={p5['structural_motorway_dead']}/{p5['motorway_targets_total']} ({p5['structural_motorway_pct']}%) | total_dead={p5['dead_total']}/{p5['total_targets']} ({p5['dead_pct']}%) across {len(p5['by_slug'])} slugs", "Audit routing_tuples_cfg.csv, targets_0d_hygiene_cfg.csv & Stages 31..34, 35..37"),
        ]
        interps: List[Dict[str, str]] = [
            {"probe_id": "PROBE_SPATIAL_ORPHANS", "severity": str(p1["status"]), "title": "Populated H3 Res 12 Cells Without Transit/Pedestrian Isochrones (< 1 km)", "csv_ssot": "facade_snapping_cfg.csv, gtfs_sources_cfg.csv, wide_isochrone_tuples_cfg.csv", "upstream_stages": "19, 35..37", "explanation": f"{p1['transit_orphans']} transit and {p1['pedestrian_orphans']} pedestrian orphans out of {p1['populated_cells']} populated cells."},
            {"probe_id": "PROBE_TERRITORY_STARVATION", "severity": str(p2["status"]), "title": "Cross-Border & Linguistic Zone Feature Coverage Parity", "csv_ssot": "division_levels_cfg.csv, street_lexical_rules_cfg.csv, macro_feature_groups_cfg.csv", "upstream_stages": "18, Overture Stage 30", "explanation": f"Evaluated {p2['evaluated_zones_count']}/{p2['zones_count']} zone(s) ({p2['comparison_mode']} ref, unknown={p2['unknown_cells']} [{p2['unknown_pct']}%]{low_n_tag}); {len(p2['alerts'])} macro-family gap(s) >= 25 pp."},
            {"probe_id": "PROBE_MONOTONICITY_AND_BOOL_COUNT", "severity": str(p3["status"]), "title": "Isochrone Monotonicity & Boolean/Count Strict Parity", "csv_ssot": "wide_isochrone_tuples_cfg.csv, macro_feature_groups_cfg.csv", "upstream_stages": "52 (build_wide_feature_table_res12)", "explanation": f"count_mono={p3['count_mono_viol']}, bool_mono={p3['bool_mono_viol']}, parity={p3['bool_count_mismatch']} across {p3['pairs_checked']} checks."},
            {"probe_id": "PROBE_DEAD_HORIZON_PLATEAUS", "severity": str(p4["status"]), "title": "Saturated Contour Plateaus (>= 98% Identical Between Horizons)", "csv_ssot": "wide_isochrone_tuples_cfg.csv, macro_feature_groups_cfg.csv, gtfs_sources_cfg.csv", "upstream_stages": "35..37, Infra isochrones Res 9", "explanation": f"{p4['alerts_count']} / {p4['pairs_checked']} contour pairs exhibit >= 98% identical non-zero counts."},
            {"probe_id": "PROBE_DEAD_TARGETS", "severity": str(p5["status"]), "title": "Unrouted Targets (Stages 31..34) Absent from res12_tt_edges (Stage 37)", "csv_ssot": "routing_tuples_cfg.csv, targets_0d_hygiene_cfg.csv", "upstream_stages": "31..34, 35..37", "explanation": f"actionable={p5['actionable_dead_total']}, structural_mw={p5['structural_motorway_dead']}/{p5['motorway_targets_total']} ({p5['structural_motorway_pct']}%); total={p5['dead_total']}/{p5['total_targets']} ({p5['dead_pct']}%) absent from res12_tt_edges."},
        ]
        return rows, interps

    def generate_wide_res12_blind_spots_audit(self: Any, out_dir: Path, bool_expr: str, count_expr: str, magnet_index_expr: Optional[str] = None, origins_res11_expr: Optional[str] = None, targets_0d_expr: Optional[str] = None, targets_1d_expr: Optional[str] = None, targets_2d_s1_expr: Optional[str] = None, targets_2d_sn_expr: Optional[str] = None, tt_edges_expr: Optional[str] = None, division_lookup_expr: Optional[str] = None, div_bridge_expr: Optional[str] = None, div_contours_expr: Optional[str] = None, out_html_override: Optional[Path] = None, run_label: str = "") -> Tuple[Path, Path, Dict[str, Any]]:
        """4. Orchestrates the 5 blind-spot probes, exports audit_wide_blind_spots.parquet & renders HTML/SVG."""
        reports_dir = Path(out_dir) / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        audit_pq, out_html = reports_dir / "audit_wide_blind_spots.parquet", Path(out_html_override) if out_html_override is not None else (reports_dir / "02_report_wide_feature_blind_spots.html")
        res_15 = self._run_spatial_orphans_and_dead_targets(bool_expr=bool_expr, count_expr=count_expr, magnet_index_expr=magnet_index_expr, origins_res11_expr=origins_res11_expr, targets_exprs={"targets_0d": targets_0d_expr, "targets_1d": targets_1d_expr, "targets_2d_s1": targets_2d_s1_expr, "targets_2d_sn": targets_2d_sn_expr}, tt_edges_expr=tt_edges_expr)
        res_234 = self._run_territory_starvation_and_contours(bool_expr=bool_expr, count_expr=count_expr, division_lookup_expr=division_lookup_expr, div_bridge_expr=div_bridge_expr)
        probe_results: Dict[str, Any] = {"spatial_orphans": res_15["spatial_orphans"], "territory_starvation": res_234["territory_starvation"], "monotonicity_and_parity": res_234["monotonicity_and_parity"], "dead_horizon_plateaus": res_234["dead_horizon_plateaus"], "dead_targets": res_15["dead_targets"]}
        bbox_3035: Optional[Tuple[float, float, float, float]] = res_15["bbox_3035"]
        contours_geojson: List[Dict[str, Any]] = []
        if div_contours_expr and self.get_relation_columns(div_contours_expr):
            bb_w = f"AND ST_XMax(geometry) >= {bbox_3035[0]} AND ST_XMin(geometry) <= {bbox_3035[2]} AND ST_YMax(geometry) >= {bbox_3035[1]} AND ST_YMin(geometry) <= {bbox_3035[3]}" if bbox_3035 is not None else ""
            contours_geojson = [json.loads(str(raw_g)) for (raw_g,) in self.conn.execute(f"SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology(geometry, 150.0)) FROM {div_contours_expr} WHERE geometry IS NOT NULL {bb_w} LIMIT 40").fetchall() if raw_g]

        audit_rows, interpretations = self._build_blind_spots_diagnostics(probe_results)
        self.conn.register("v_wide_bs_audit_rows", pa.table({"probe_id": [r[0] for r in audit_rows], "status": [r[1] for r in audit_rows], "metric_key": [r[2] for r in audit_rows], "metric_value": [float(r[3]) for r in audit_rows], "detail": [r[4] for r in audit_rows], "recommended_action": [r[5] for r in audit_rows]}))
        try:
            self.export_audit_parquet("SELECT * FROM v_wide_bs_audit_rows", audit_pq, fetch_rows=False)
        finally:
            self.conn.unregister("v_wide_bs_audit_rows")
        payload: Dict[str, Any] = {"run_label": run_label or Path(out_dir).parent.name, "total_rows": int((self.conn.execute(f"SELECT COUNT(*) FROM {bool_expr}").fetchone() or (0,))[0]), "probes": probe_results, "interpretations": interpretations, "contours_geojson": contours_geojson, "bbox_3035": bbox_3035, "summary_rows": [{"probe_id": r[0], "status": r[1], "metric_key": r[2], "metric_value": r[3], "detail": r[4], "recommended_action": r[5]} for r in audit_rows]}
        self.render_blind_spots_html_report(out_html, payload)
        return audit_pq, out_html, payload
