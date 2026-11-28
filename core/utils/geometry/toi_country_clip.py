# core/utils/geometry/toi_country_clip.py

from typing import Any, Dict, List, Optional, Sequence, Tuple
import duckdb

from core.utils.geometry.halo_envelope import ALLOWED_METRIC_CRS, compute_halo_bbox


def build_active_countries_sql_in(active_countries: Sequence[str]) -> str:
    """[GLOBAL-DEF-TOI] Formats a safe SQL IN literal list for non-wildcard ISO2 country codes."""
    codes = sorted({str(c).strip().upper() for c in active_countries if str(c).strip() and str(c).strip() != "*"})
    return ", ".join(f"'{c.replace(chr(39), chr(39) * 2)}'" for c in codes)


def detect_bbox_intersecting_countries(
    conn: duckdb.DuckDBPyConnection,
    area_expr: str,
    toi_bbox: Sequence[float],
) -> List[Dict[str, Any]]:
    """[GLOBAL-DEF-TOI] [GLOBAL-ARC-10] Detects all Overture country polygons intersecting toi_bbox with EPSG:3035 area_km2."""
    if len(toi_bbox) != 4:
        raise ValueError(f"[GLOBAL-DEF-TOI] Expected 4-element toi_bbox, got {len(toi_bbox)}.")
    x0, y0, x1, y1 = [float(v) for v in toi_bbox]
    cols_types = {str(r[0]): str(r[1]) for r in conn.execute(f"DESCRIBE SELECT * FROM {area_expr}").fetchall()}
    is_env = "country_iso2" in cols_types and "area_km2" in cols_types
    if is_env:
        is_metric = "EPSG:3035" in cols_types["geometry"]
        env_g = "ST_Transform(env.g, 'OGC:CRS84', 'EPSG:3035', true)" if is_metric else "env.g"
        inter_area = (
            f"ST_Area(ST_Intersection(a.geometry, {env_g})) / 1e6"
            if is_metric
            else f"ST_Area(ST_Transform(ST_Intersection(a.geometry, {env_g}), 'OGC:CRS84', 'EPSG:3035', true)) / 1e6"
        )
        sql = (
            f"WITH env AS (SELECT ST_MakeEnvelope({x0}, {y0}, {x1}, {y1}) AS g), "
            f"hits AS (SELECT UPPER(TRIM(CAST(a.country_iso2 AS VARCHAR))) AS country_iso2, {inter_area} AS area_km2 "
            f"FROM {area_expr} AS a, env WHERE a.geometry IS NOT NULL "
            f"AND NULLIF(TRIM(CAST(a.country_iso2 AS VARCHAR)), '') IS NOT NULL AND ST_Intersects(a.geometry, {env_g})) "
            f"SELECT country_iso2, SUM(area_km2) AS area_km2 FROM hits "
            f"WHERE area_km2 > 1e-6 GROUP BY 1 ORDER BY area_km2 DESC, country_iso2 ASC"
        )
    else:
        sub_col = "misc.subtype" if "misc" in cols_types else "subtype"
        c_col = "misc.country" if "misc" in cols_types else "country"
        sql = (
            f"WITH env AS (SELECT ST_MakeEnvelope({x0}, {y0}, {x1}, {y1}) AS g), "
            f"hits AS (SELECT UPPER(TRIM(CAST({c_col} AS VARCHAR))) AS country_iso2, "
            f"ST_Area(ST_Transform(ST_Intersection(a.geometry, env.g), 'OGC:CRS84', 'EPSG:3035', true)) / 1e6 AS area_km2 "
            f"FROM {area_expr} AS a, env WHERE a.geometry IS NOT NULL "
            f"AND LOWER(TRIM(CAST({sub_col} AS VARCHAR))) = 'country' "
            f"AND NULLIF(TRIM(CAST({c_col} AS VARCHAR)), '') IS NOT NULL "
            f"AND ST_Intersects(a.geometry, env.g)) "
            f"SELECT country_iso2, SUM(area_km2) AS area_km2 FROM hits "
            f"WHERE area_km2 > 1e-6 GROUP BY 1 ORDER BY area_km2 DESC, country_iso2 ASC"
        )
    rows = conn.execute(sql).fetchall()
    total_km2 = sum(float(r[1]) for r in rows)
    return [
        {
            "country_iso2": str(r[0]),
            "area_km2": round(float(r[1]), 4),
            "share_pct": round((100.0 * float(r[1]) / total_km2) if total_km2 > 0.0 else 0.0, 4),
        }
        for r in rows
    ]


def build_effective_toi_polygon_wkt(
    conn: duckdb.DuckDBPyConnection,
    area_expr: Optional[str],
    toi_bbox: Sequence[float],
    active_countries: Sequence[str],
    halo_buffer_km: float,
    metric_crs: str,
) -> Tuple[str, str, List[float], bool]:
    """[GLOBAL-DEF-TOI] [REG-DL-02] Computes (toi_eff_wkt, halo_eff_wkt, halo_eff_bbox, is_exact_rect) clipped to active countries."""
    if len(toi_bbox) != 4:
        raise ValueError(f"[GLOBAL-DEF-TOI] Expected 4-element toi_bbox, got {len(toi_bbox)}.")
    crs = str(metric_crs).strip()
    if crs not in ALLOWED_METRIC_CRS:
        raise ValueError(f"[GLOBAL-ARC-10] [GLOBAL-DEF-TOI] Unsupported metric_crs '{crs}'.")
    x0, y0, x1, y1 = [float(v) for v in toi_bbox]
    halo_km = float(halo_buffer_km)
    if halo_km < 0.0:
        raise ValueError(f"[GLOBAL-DEF-TOI] Negative halo_buffer_km={halo_km} is forbidden.")
    rect_wkt = f"POLYGON(({x0} {y0}, {x0} {y1}, {x1} {y1}, {x1} {y0}, {x0} {y0}))"
    h_bbox = compute_halo_bbox([x0, y0, x1, y1], halo_km)
    hx0, hy0, hx1, hy1 = h_bbox
    h_rect_wkt = f"POLYGON(({hx0} {hy0}, {hx0} {hy1}, {hx1} {hy1}, {hx1} {hy0}, {hx0} {hy0}))"
    c_in = build_active_countries_sql_in(active_countries)
    if not area_expr or not c_in:
        return rect_wkt, h_rect_wkt, h_bbox, True
    try:
        cols_types = {str(r[0]): str(r[1]) for r in conn.execute(f"DESCRIBE SELECT * FROM {area_expr}").fetchall()}
    except duckdb.Error:
        return rect_wkt, h_rect_wkt, h_bbox, True
    halo_m = halo_km * 1000.0
    is_env = "country_iso2" in cols_types and "area_km2" in cols_types
    if is_env and (crs in cols_types["geometry"] or "EPSG:3035" in cols_types["geometry"]):
        halo_m_expr = f"ST_Intersection(ST_Buffer(toi_m, {halo_m}), cu_m)" if halo_km > 0.0 else "toi_m"
        sql = (
            f"WITH cu_t AS (SELECT ST_Union_Agg(geometry) AS cu_m FROM {area_expr} "
            f"WHERE geometry IS NOT NULL AND UPPER(TRIM(CAST(country_iso2 AS VARCHAR))) IN ({c_in})), "
            f"base AS (SELECT cu_m, ST_Transform(ST_MakeEnvelope({x0}, {y0}, {x1}, {y1}), 'OGC:CRS84', '{crs}', true) AS bg_m "
            f"FROM cu_t WHERE cu_m IS NOT NULL AND NOT ST_IsEmpty(cu_m)), "
            f"clip AS (SELECT cu_m, ST_Covers(cu_m, bg_m) AS covers_rect, ST_Intersection(bg_m, cu_m) AS toi_m FROM base), "
            f"fin_m AS (SELECT covers_rect, toi_m, {halo_m_expr} AS halo_m_geom FROM clip WHERE toi_m IS NOT NULL AND NOT ST_IsEmpty(toi_m)), "
            f"fin AS (SELECT covers_rect, ST_Transform(toi_m, '{crs}', 'OGC:CRS84', true) AS toi_eff, "
            f"ST_Transform(halo_m_geom, '{crs}', 'OGC:CRS84', true) AS halo_eff FROM fin_m WHERE halo_m_geom IS NOT NULL AND NOT ST_IsEmpty(halo_m_geom)) "
            f"SELECT covers_rect, ST_AsText(toi_eff), ST_AsText(halo_eff), "
            f"ST_XMin(halo_eff), ST_YMin(halo_eff), ST_XMax(halo_eff), ST_YMax(halo_eff) FROM fin"
        )
    else:
        sub_col = "misc.subtype" if "misc" in cols_types else "subtype"
        c_col = "country_iso2" if is_env else ("misc.country" if "misc" in cols_types else "country")
        sub_pred = "" if is_env else f"AND LOWER(TRIM(CAST({sub_col} AS VARCHAR))) = 'country' "
        halo_expr = (
            f"ST_Intersection(ST_Transform(ST_Buffer(ST_Transform(toi_eff, 'OGC:CRS84', '{crs}', true), {halo_m}), "
            f"'{crs}', 'OGC:CRS84', true), cu)"
            if halo_km > 0.0
            else "toi_eff"
        )
        sql = (
            f"WITH cu_t AS (SELECT ST_Union_Agg(geometry) AS cu FROM {area_expr} "
            f"WHERE geometry IS NOT NULL {sub_pred}AND UPPER(TRIM(CAST({c_col} AS VARCHAR))) IN ({c_in})), "
            f"base AS (SELECT cu, ST_MakeEnvelope({x0}, {y0}, {x1}, {y1}) AS bg FROM cu_t WHERE cu IS NOT NULL AND NOT ST_IsEmpty(cu)), "
            f"clip AS (SELECT cu, ST_Covers(cu, bg) AS covers_rect, ST_Intersection(bg, cu) AS toi_eff FROM base), "
            f"fin AS (SELECT covers_rect, toi_eff, {halo_expr} AS halo_eff FROM clip WHERE toi_eff IS NOT NULL AND NOT ST_IsEmpty(toi_eff)) "
            f"SELECT covers_rect, ST_AsText(toi_eff), ST_AsText(halo_eff), "
            f"ST_XMin(halo_eff), ST_YMin(halo_eff), ST_XMax(halo_eff), ST_YMax(halo_eff) "
            f"FROM fin WHERE halo_eff IS NOT NULL AND NOT ST_IsEmpty(halo_eff)"
        )
    row = conn.execute(sql).fetchone()
    if row is None or not row[1] or not row[2]:
        return rect_wkt, h_rect_wkt, h_bbox, True
    if bool(row[0]) and halo_km == 0.0:
        return rect_wkt, rect_wkt, [x0, y0, x1, y1], True
    return str(row[1]), str(row[2]), [float(row[3]), float(row[4]), float(row[5]), float(row[6])], False
