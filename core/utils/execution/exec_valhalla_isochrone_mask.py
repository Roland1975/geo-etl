# core/utils/execution/exec_valhalla_isochrone_mask.py

import csv, json, logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import duckdb

from core.udfs.udfs_spatial import _H3_PARENT_MACRO_SQL
from core.utils.execution.exec_valhalla_cache import resolve_valhalla_cache_paths
from core.utils.execution.exec_valhalla_h3_coverage import compute_profile_required_h3_res6, parse_pinned_res6_scope
from core.utils.execution.exec_valhalla_h3_partitions import list_h3_res6_partitions, resolve_partition_parquet_expr
from core.utils.execution.exec_valhalla_v3_layout import resolve_valhalla_v3_cache_paths

logger = logging.getLogger(__name__)
_PROFILE_COLS = (
    "tier_id", "mode", "valhalla_costing", "enabled", "is_matrix_routable", "is_isochrone_enabled", "origin_res", "target_res",
    "isochrone_contours_min_pipe", "denoise", "generalize", "costing_opt_key", "costing_opt_value", "date_time_type",
    "cache_scope", "contract_ref", "code_entrypoint",
)
_VALID_PROFILE_SCOPES = frozenset({"legacy_v2", "v3", "shared", "profile", "all"})
_VALID_CACHE_SCOPES = frozenset({"legacy_v2", "shared", "profile"})


def load_valhalla_routing_profiles_csv(config: Dict[str, Any], scope: str = "legacy_v2") -> List[Dict[str, Any]]:
    """[REG-VAL-10] [REG-VAL-12] [GLOBAL-ARC-25] Strictly loads and validates unified Valhalla profiles CSV."""
    if scope not in _VALID_PROFILE_SCOPES:
        tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-25] Unsupported Valhalla profiles scope: {scope!r}"
        logger.error(tagged_msg); raise ValueError(tagged_msg)
    csv_path = Path(str(config["global.valhalla_routing_profiles_cfg_csv"]))
    if not csv_path.is_file():
        tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-25] Missing Valhalla profiles CSV: {csv_path}"
        logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    max_contours, exp_t_res = int(config["global.valhalla_isochrone_max_contours"]), int(config["global.valhalla_isochrone_target_res"])
    allowed_o_res, allowed_t_res = {int(r) for r in config["global.valhalla_isochrone_allowed_origin_res"]}, {int(r) for r in config["global.valhalla_isochrone_allowed_target_res"]}
    lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    if not reader.fieldnames or any(c not in reader.fieldnames for c in _PROFILE_COLS):
        tagged_msg = f"[REG-VAL-12] [GLOBAL-ARC-25] Invalid columns in {csv_path}: {reader.fieldnames}"
        logger.error(tagged_msg); raise ValueError(tagged_msg)
    profiles: List[Dict[str, Any]] = []
    seen_tiers: Set[str] = set()
    for idx, raw_row in enumerate(reader, start=1):
        for col in _PROFILE_COLS:
            val = raw_row[col]
            if val is None or not val.strip() or val.strip().upper() == "NULL": raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-25] Empty/NULL '{col}' at row {idx} of {csv_path}")
        tier_id = raw_row["tier_id"].strip()
        if not tier_id or tier_id in seen_tiers: raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-25] Duplicate or empty tier_id '{tier_id}' at row {idx} of {csv_path}")
        seen_tiers.add(tier_id)
        c_scope = raw_row["cache_scope"].strip().lower()
        if c_scope not in _VALID_CACHE_SCOPES: raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-25] Invalid cache_scope '{c_scope}' for tier '{tier_id}' at row {idx}")
        for bcol in ("enabled", "is_matrix_routable", "is_isochrone_enabled"):
            if raw_row[bcol].strip() not in ("true", "false"): raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-25] Invalid {bcol}='{raw_row[bcol]}' at row {idx}")
        if raw_row["enabled"].strip() != "true": continue
        mode, costing = raw_row["mode"].strip().lower(), raw_row["valhalla_costing"].strip()
        o_res, t_res, dt_type = int(raw_row["origin_res"].strip()), int(raw_row["target_res"].strip()), int(raw_row["date_time_type"].strip())
        if o_res not in allowed_o_res: raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-27] Unsupported origin_res={o_res} for tier '{tier_id}' (allowed={sorted(allowed_o_res)}).")
        if c_scope == "legacy_v2":
            if t_res != exp_t_res: raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-27] Unsupported legacy_v2 target_res={t_res} for tier '{tier_id}' (expected={exp_t_res}).")
        else:
            if t_res not in allowed_t_res: raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-27] Unsupported v3 target_res={t_res} for tier '{tier_id}' (allowed={sorted(allowed_t_res)}).")
            if (c_scope == "profile") != (dt_type == 1): raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-27] Inconsistent cache_scope='{c_scope}' vs date_time_type={dt_type} for tier '{tier_id}'.")
        contours = sorted({int(c.strip()) for c in raw_row["isochrone_contours_min_pipe"].split("|") if c.strip()})
        if not (1 <= len(contours) <= max_contours): raise ValueError(f"[REG-VAL-10] [REG-VAL-12] [GLOBAL-ARC-27] Profile '{tier_id}' has {len(contours)} contours (max={max_contours}).")
        opt_key = raw_row["costing_opt_key"].strip()
        if "." not in opt_key: raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-25] Invalid costing_opt_key='{opt_key}' at row {idx}")
        sec, param = opt_key.split(".", 1); f_val = float(raw_row["costing_opt_value"].strip())
        opt_val: Any = int(f_val) if f_val.is_integer() else f_val
        if (scope == "v3" and c_scope not in ("shared", "profile")) or (scope not in ("all", "v3") and c_scope != scope): continue
        profiles.append({
            "tier_id": tier_id, "cache_scope": c_scope, "contract_ref": raw_row["contract_ref"].strip(), "mode": mode,
            "valhalla_costing": costing, "costing": costing, "is_matrix_routable": raw_row["is_matrix_routable"].strip() == "true",
            "is_isochrone_enabled": raw_row["is_isochrone_enabled"].strip() == "true", "origin_res": o_res, "target_res": t_res,
            "contours": contours, "denoise": float(raw_row["denoise"].strip()), "generalize": float(raw_row["generalize"].strip()),
            "costing_options": {sec: {param: opt_val}}, "date_time_type": dt_type,
        })
    if not profiles: raise ValueError(f"[REG-VAL-12] [GLOBAL-ARC-25] No enabled profiles for scope '{scope}' in {csv_path}")
    return profiles


def resolve_isochrones_res9_mask_info(
    conn: duckdb.DuckDBPyConnection, config: Dict[str, Any], active_modes: Sequence[str], origins_tbl: str, r9_col: str, r8_col: str,
    scope: str = "legacy_v2", return_tier_map: bool = False, res_cols: Optional[Dict[int, str]] = None,
) -> Tuple[Optional[str], Dict[Any, Any]]:
    """[GLOBAL-ARC-14], [REG-VAL-10] & [REG-VAL-12] Resolves H3 Res 6 partitioned Res 9 or Pyramid v3 isochrones expr & origin coverage."""
    if scope != "legacy_v2" or return_tier_map:
        eff_scope = "v3" if scope == "legacy_v2" else scope
        active_set = {str(m).strip().lower() for m in active_modes if str(m).strip()}
        profs = [p for p in load_valhalla_routing_profiles_csv(config, scope=eff_scope) if p["is_isochrone_enabled"] and str(p["mode"]) in active_set] if active_set else []
        if not profs: return None, {}
        v3_paths = resolve_valhalla_v3_cache_paths(config)
        conn.execute(_H3_PARENT_MACRO_SQL)
        t_rows = conn.execute(f"SELECT DISTINCT h3_to_parent_macro({r9_col}, 6) FROM {origins_tbl} WHERE {r9_col} > 0 UNION SELECT DISTINCT h3_to_parent_macro({r8_col}, 6) FROM {origins_tbl} WHERE {r8_col} > 0").fetchall()
        touched_tiles = sorted({f"{int(r[0]):x}" for r in t_rows if r[0] and int(r[0]) > 0})
        prof_tiles = set(compute_profile_required_h3_res6(config)) if touched_tiles else set()
        req_tiles = [t for t in touched_tiles if t in prof_tiles] if prof_tiles else touched_tiles
        if touched_tiles and prof_tiles and not req_tiles:
            logger.info("[REG-VAL-12] Skipping v3 isochrone mask: 0/%d wave tiles inside GTFS profile polygon.", len(touched_tiles)); return None, {}
        cov_tf = (" AND h3_to_parent_macro({expr}, 6) IN (" + ",".join(str(int(t, 16)) for t in req_tiles) + ")") if (req_tiles and len(req_tiles) < len(touched_tiles)) else ""
        pin_scope = parse_pinned_res6_scope(config["global.pinned_res6_scope"]) if "global.pinned_res6_scope" in config else []
        sub_exprs: List[str] = []
        for sc_k, d_key in (("shared", "shared_isochrones_dir"), ("profile", "transit_isochrones_dir")):
            if any(str(p["cache_scope"]) == sc_k for p in profs):
                d_p = Path(v3_paths[d_key])
                p_expr, _ = resolve_partition_parquet_expr(d_p, required_tiles=req_tiles or None, pinned_scope=pin_scope or None)
                if p_expr is None:
                    tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing H3 Res 6 v3 {sc_k} isochrone partitions for tiles {req_tiles[:5]} in {d_p.as_posix()}; run 'make infra'."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
                sub_exprs.append(p_expr)
        iso_v3_expr = sub_exprs[0] if len(sub_exprs) == 1 else "(" + " UNION ALL ".join(f"SELECT * FROM {e}" for e in sub_exprs) + ")"
        tbl_cols = {str(r[0]) for r in conn.execute(f"DESCRIBE {origins_tbl}").fetchall()}
        modes_v3_in = ", ".join(f"'{m}'" for m in sorted(active_set))
        pres_pairs = {(str(r[0]), int(r[1])) for r in conn.execute(f"SELECT DISTINCT mode::VARCHAR, origin_res::INTEGER FROM {iso_v3_expr} WHERE mode IN ({modes_v3_in})").fetchall() if r[0] is not None and r[1] is not None}
        req_pairs = sorted({(str(p["mode"]), int(p["origin_res"])) for p in profs})
        miss_pairs = [pr for pr in req_pairs if pr not in pres_pairs]
        if miss_pairs:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing required v3 isochrone (mode, origin_res) pair(s) {miss_pairs}; run 'make infra'."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
        min_cov = float(config["global.valhalla_isochrone_min_coverage_ratio"])
        cov_pairs: Set[Tuple[str, int]] = set()
        for m_name, o_res in req_pairs:
            o_expr = f"o.{res_cols[o_res]}" if (res_cols and o_res in res_cols) else (("o.h3_res10" if "h3_res10" in tbl_cols else ("h3_to_parent_macro(o.origin_res11, 10)" if "origin_res11" in tbl_cols else ("h3_to_parent_macro(o.h3_res12, 10)" if "h3_res12" in tbl_cols else ""))) if o_res == 10 else (f"o.{r9_col}" if o_res == 9 else (f"o.{r8_col}" if o_res == 8 else ("o.h3_res7" if "h3_res7" in tbl_cols else f"h3_to_parent_macro(o.{r9_col}, 7)"))))
            if not o_expr:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Cannot resolve origin_res={o_res} column in {origins_tbl} (cols={sorted(tbl_cols)})."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
            c_row = conn.execute(f"SELECT COUNT(DISTINCT {o_expr}), COUNT(DISTINCT i.origin_h3) FROM {origins_tbl} o LEFT JOIN (SELECT DISTINCT origin_h3 FROM {iso_v3_expr} WHERE mode = '{m_name}' AND origin_res = {o_res}) i ON {o_expr} = i.origin_h3 WHERE {o_expr} > 0{cov_tf.format(expr=o_expr) if cov_tf else ''}").fetchone()
            tot_o, cov_o = (int(c_row[0]) if (c_row and c_row[0]) else 0), (int(c_row[1]) if (c_row and c_row[1]) else 0)
            if tot_o == 0: continue
            if (cov_o / tot_o) >= min_cov: cov_pairs.add((m_name, o_res))
            else:
                tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Isochrone v3 coverage for (mode='{m_name}', origin_res={o_res}) is {cov_o}/{tot_o} (< {min_cov:.0%}); run 'make infra'."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
        if not cov_pairs:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Empty v3 offline isochrones coverage for active modes {list(active_modes)}."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
        tier_map: Dict[Tuple[str, int], Tuple[int, int]] = {(str(p["mode"]), int(c)): (int(p["origin_res"]), int(p["target_res"])) for p in profs if (str(p["mode"]), int(p["origin_res"])) in cov_pairs for c in p["contours"]}
        return (iso_v3_expr, tier_map) if return_tier_map else (iso_v3_expr, {m: max(o_r for m2, o_r in cov_pairs if m2 == m) for m in sorted({m2 for m2, _ in cov_pairs})})
    cache_info = resolve_valhalla_cache_paths(config)
    iso_dir, iso_path, prof_mp = Path(cache_info["isochrones_res9_dir"]), Path(cache_info["isochrones_res9_path"]), Path(cache_info["profile_manifest_path"])
    pm_layout = ""
    if prof_mp.is_file():
        try:
            pm_doc = json.loads(prof_mp.read_text(encoding="utf-8"))
            if isinstance(pm_doc, dict): pm_layout = str(pm_doc.get("cache_layout", "")).strip()
        except (OSError, ValueError) as exc:
            logger.warning("[REG-VAL-12] Ignoring unreadable profile manifest %s: %s", prof_mp.as_posix(), exc)
    avail_parts = list_h3_res6_partitions(iso_dir)
    if not avail_parts:
        if pm_layout not in ("h3_res6_v1", "h3_res6_v2") and iso_path.is_file():
            iso_expr: Optional[str] = f"read_parquet('{iso_path.as_posix()}')"
            src_label = iso_path.as_posix()
        else:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing offline isochrones Parquet/partitions at {iso_dir.as_posix()} (legacy={iso_path.as_posix()}); run 'make infra' or disable isochrones in INI."
            logger.error(tagged_msg); raise FileNotFoundError(tagged_msg)
    modes_in = ", ".join(f"'{m}'" for m in active_modes)
    if not modes_in: return None, {}
    cov_tile_filter = ""
    if avail_parts:
        conn.execute(_H3_PARENT_MACRO_SQL)
        t_rows = conn.execute(f"SELECT DISTINCT h3_to_parent_macro({r9_col}, 6) FROM {origins_tbl} WHERE {r9_col} > 0 UNION SELECT DISTINCT h3_to_parent_macro({r8_col}, 6) FROM {origins_tbl} WHERE {r8_col} > 0").fetchall()
        touched_tiles = sorted({f"{int(r[0]):x}" for r in t_rows if r[0] and int(r[0]) > 0})
        prof_tiles = set(compute_profile_required_h3_res6(config)) if touched_tiles else set()
        req_tiles = [t for t in touched_tiles if t in prof_tiles] if prof_tiles else touched_tiles
        if touched_tiles and prof_tiles and not req_tiles:
            logger.info("[REG-VAL-12] Skipping isochrone mask: 0/%d wave tiles inside GTFS profile polygon.", len(touched_tiles))
            return None, {}
        if req_tiles and len(req_tiles) < len(touched_tiles):
            cov_tile_filter = " AND h3_to_parent_macro(o.{col}, 6) IN (" + ",".join(str(int(t, 16)) for t in req_tiles) + ")"
        pin_scope = parse_pinned_res6_scope(config["global.pinned_res6_scope"]) if "global.pinned_res6_scope" in config else []
        iso_expr, matched = resolve_partition_parquet_expr(iso_dir, required_tiles=req_tiles if req_tiles else None, pinned_scope=pin_scope or None)
        if iso_expr is None:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing H3 Res 6 isochrone partitions for touched tiles {req_tiles[:5]} in {iso_dir.as_posix()}; run 'make infra'."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
        src_label = f"{iso_dir.as_posix()} ({len(matched)} partitions)"
    min_cov_ratio = float(config["global.valhalla_isochrone_min_coverage_ratio"])
    iso_res_rows = conn.execute(f"SELECT mode::VARCHAR, MIN(origin_res)::INTEGER FROM {iso_expr} WHERE mode IN ({modes_in}) GROUP BY 1").fetchall()
    iso_modes = {str(r[0]): int(r[1]) for r in iso_res_rows if r[0] is not None and r[1] is not None}
    missing_modes = [m for m in active_modes if m not in iso_modes]
    if missing_modes:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Missing required isochrone mode(s) {missing_modes} in {src_label}; run 'make infra' or disable isochrones in INI."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
    mode_res_map: Dict[str, int] = {}
    for m_name in active_modes:
        o_res = iso_modes[m_name]
        o_col = r8_col if o_res == 8 else r9_col
        cov_row = conn.execute(
            f"SELECT COUNT(DISTINCT o.{o_col}), COUNT(DISTINCT i.origin_h3) FROM {origins_tbl} o "
            f"LEFT JOIN (SELECT DISTINCT origin_h3 FROM {iso_expr} WHERE mode = '{m_name}' AND origin_res = {o_res}) i "
            f"ON o.{o_col} = i.origin_h3 WHERE o.{o_col} > 0{cov_tile_filter.format(col=o_col) if cov_tile_filter else ''}"
        ).fetchone()
        tot_o, cov_o = (int(cov_row[0]) if (cov_row and cov_row[0]) else 0), (int(cov_row[1]) if (cov_row and cov_row[1]) else 0)
        if tot_o == 0: continue
        if (cov_o / tot_o) >= min_cov_ratio: mode_res_map[m_name] = o_res
        else:
            tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Isochrone coverage for mode='{m_name}' is {cov_o}/{tot_o} (< {min_cov_ratio:.0%}); run 'make infra' or disable isochrones in INI."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
    if not mode_res_map:
        tagged_msg = f"[GLOBAL-ARC-14] [REG-VAL-12] Empty offline isochrones coverage for active modes {list(active_modes)} at {src_label}."; logger.error(tagged_msg); raise RuntimeError(tagged_msg)
    return iso_expr, mode_res_map


def build_sparse_delta_items_from_view(conn: duckdb.DuckDBPyConnection, view_name: str, origin_col: str) -> List[Tuple[int, str, List[Any], List[Tuple[int, float, float]]]]:
    """[REG-VAL-09] & [REG-VAL-11] Materializes LPT-sorted (block_res8, mode, srcs, tgts) items from a candidate view."""
    srcs_map: Dict[Tuple[int, str], List[Any]] = {}
    cur_s = conn.execute(f"SELECT block_res8, mode, {origin_col}, FIRST(s_lon), FIRST(s_lat), LIST(target_res11) FROM {view_name} GROUP BY 1, 2, 3 ORDER BY block_res8 ASC, mode ASC, {origin_col} ASC")
    while (chunk_s := cur_s.fetchmany(50000)):
        for r in chunk_s:
            srcs_map.setdefault((int(r[0]), str(r[1])), []).append((int(r[2]), float(r[3]), float(r[4]), frozenset(int(x) for x in r[5])))
    tgts_map: Dict[Tuple[int, str], List[Tuple[int, float, float]]] = {}
    cur_t = conn.execute(f"SELECT block_res8, mode, target_res11, FIRST(t_lon), FIRST(t_lat) FROM {view_name} GROUP BY 1, 2, 3 ORDER BY block_res8 ASC, mode ASC, target_res11 ASC")
    while (chunk_t := cur_t.fetchmany(50000)):
        for r in chunk_t:
            tgts_map.setdefault((int(r[0]), str(r[1])), []).append((int(r[2]), float(r[3]), float(r[4])))
    items: List[Tuple[int, str, List[Any], List[Tuple[int, float, float]]]] = [(blk, mode, s_list, tgts_map[(blk, mode)]) for (blk, mode), s_list in srcs_map.items() if s_list and tgts_map.get((blk, mode))]
    items.sort(key=lambda it: (-len(it[2]) * len(it[3]), it[0], it[1]))
    return items
