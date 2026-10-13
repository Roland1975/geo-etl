# steps/utils_portal_geojson.py
# VERSION ID: 02

import json
import logging
import duckdb
import h3
import shapely
import shapely.wkb
import shapely.geometry
from pathlib import Path
from typing import Dict, Any, Optional

from config.settings import CONFIG
from core.udfs_spatial import parse_hull_profile

logger = logging.getLogger(__name__)


def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
    """
    UDF for DuckDB: Converts an H3 BIGINT index back into a WGS84 Polygon WKT.
    [GLOBAL-ARC-27] Silent fallbacks removed. Errors bubble up strictly.
    """
    if h3_int is None:
        return None
    h_str = hex(h3_int)[2:]
    boundary = h3.cell_to_boundary(h_str) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(h_str)
    coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
    if coords[0] != coords[-1]:
        coords.append(coords[0])
    return f"POLYGON(({', '.join(coords)}))"


def _concave_hull_wkb(geom_wkb: Optional[bytes], ratio: float) -> Optional[bytes]:
    """
    UDF for DuckDB: Calculates a Concave Hull wrapping H3 cells in metric EPSG:3812.
    """
    if geom_wkb is None:
        return None
    geom = shapely.wkb.loads(geom_wkb)
    if geom.is_empty:
        return None
    if hasattr(shapely, 'concave_hull'):
        hull = shapely.concave_hull(geom, ratio=ratio)
    else:
        hull = geom.convex_hull
    return shapely.wkb.dumps(hull)


def _simplify_wkb(geom_wkb: Optional[bytes], tolerance: float) -> Optional[bytes]:
    """
    UDF for DuckDB: Applies micro-buffer boundary smoothing and Douglas-Peucker simplification in metric EPSG:3812.
    """
    if geom_wkb is None:
        return None
    geom = shapely.wkb.loads(geom_wkb)
    if geom.is_empty:
        return None
    smoothed = geom.buffer(15.0).buffer(-15.0).simplify(tolerance, preserve_topology=True)
    return shapely.wkb.dumps(smoothed)


def _extract_sample_geojson(
    step4_dir: Path,
    sample_size_per_mode: int,
    config: Optional[Dict[str, Any]] = None,
    role_dirs: Optional[Dict[str, Path]] = None
) -> str:
    """
    [UI-PORTAL-01] Stratified extraction of Laboratory Multi-Geometry isochrones.
    [GLOBAL-ARC-34] Strict Parity: Variants are computed identically against geom_cells_3812.
    [GLOBAL-ARC-47] Dynamically joins Alias 25 (isochrone_raw), Alias 26 (coverage_matrix),
    and optional Alias 27 (isochrone_smoothing) if split across DAG directories.
    """
    active_config = config if config is not None else CONFIG

    parquet_files = sorted(step4_dir.glob("isochrones_*.parquet")) if step4_dir.exists() else []
    if not parquet_files:
        return "null"

    conn = duckdb.connect(':memory:')
    try:
        conn.execute("INSTALL spatial; LOAD spatial;")
        conn.create_function("h3_to_polygon_wkt", _h3_to_polygon_wkt, [int], str, null_handling="special")  # type: ignore
        conn.create_function("concave_hull_wkb", _concave_hull_wkb, [bytes, float], bytes, null_handling="special")  # type: ignore
        conn.create_function("simplify_wkb", _simplify_wkb, [bytes, float], bytes, null_handling="special")  # type: ignore

        union_paths = ", ".join([f"'{pq.as_posix()}'" for pq in parquet_files])
        cells_source = f"read_parquet([{union_paths}], union_by_name=true)"

        desc = conn.execute(f"DESCRIBE SELECT * FROM {cells_source}").fetchall()
        cols = [r[0] for r in desc]

        h3_exprs = []
        if "isochrone_h3_cell" in cols:
            h3_exprs.append("try_cast(p.isochrone_h3_cell AS BIGINT)")
        if "h3_cell_res10" in cols:
            h3_exprs.append("try_cast(p.h3_cell_res10 AS BIGINT)")
        if "h3_cell_res9" in cols:
            h3_exprs.append("try_cast(p.h3_cell_res9 AS BIGINT)")

        cell_id_expr = f"COALESCE({', '.join(h3_exprs)})" if h3_exprs else "NULL::BIGINT"

        optional_joins_list = []

        # Resolve Alias 25 (geom_valhalla)
        if "geom_valhalla" in cols:
            valhalla_geom_expr = "p.geom_valhalla"
        else:
            raw_dir = (
                role_dirs.get("isochrone_raw")
                if role_dirs and "isochrone_raw" in role_dirs
                else (step4_dir.parent / "alias_25__build_isochrones")
            )
            raw_files = sorted(raw_dir.glob("isochrones_*.parquet")) if raw_dir and raw_dir.exists() else []
            if raw_files:
                raw_union = ", ".join([f"'{pq.as_posix()}'" for pq in raw_files])
                optional_joins_list.append(
                    f"LEFT JOIN read_parquet([{raw_union}], union_by_name=true) raw_iso "
                    f"ON p.origin_h3_res10 = raw_iso.origin_h3_res10 "
                    f"AND p.costing = raw_iso.costing AND p.contour = raw_iso.contour"
                )
                valhalla_geom_expr = "raw_iso.geom_valhalla"
            else:
                valhalla_geom_expr = "NULL::GEOMETRY"

        # Resolve Alias 27 (geom_h3_hull)
        if "geom_h3_hull" in cols:
            hull_geom_expr = "p.geom_h3_hull"
        else:
            smooth_dir = (
                role_dirs.get("isochrone_smoothing")
                if role_dirs and "isochrone_smoothing" in role_dirs
                else (step4_dir.parent / "alias_27__smooth_isochrones")
            )
            smooth_files = sorted(smooth_dir.glob("isochrones_*.parquet")) if smooth_dir and smooth_dir.exists() else []
            if smooth_files:
                smooth_union = ", ".join([f"'{pq.as_posix()}'" for pq in smooth_files])
                optional_joins_list.append(
                    f"LEFT JOIN read_parquet([{smooth_union}], union_by_name=true) smooth_iso "
                    f"ON p.origin_h3_res10 = smooth_iso.origin_h3_res10 "
                    f"AND p.costing = smooth_iso.costing AND p.contour = smooth_iso.contour"
                )
                hull_geom_expr = "smooth_iso.geom_h3_hull"
            else:
                hull_geom_expr = "NULL::GEOMETRY"

        optional_joins = "\n    ".join(optional_joins_list)

        sql_template = Path("steps/sql/portal_geojson.sql").read_text(encoding="utf-8")
        query = sql_template.format(
            cells_source=cells_source,
            sample_size_per_mode=sample_size_per_mode,
            valhalla_geom_expr=valhalla_geom_expr,
            hull_geom_expr=hull_geom_expr,
            cell_id_expr=cell_id_expr,
            optional_joins=optional_joins
        )

        rows = conn.execute(query).fetchall()
        if not rows:
            return "null"

        features = []
        for (
            origin_h3_hex, costing, contour,
            val_json, official_json, concave_bal_json, concave_tight_json, concave_smooth_json, cells_json,
            a_val, a_off, a_cbal, a_ctight, a_csmooth
        ) in rows:
            profile = parse_hull_profile(active_config, costing, int(contour))
            method = str(profile["method"]).lower()

            ratio: Optional[float] = None
            try:
                r_val = profile["ratio"]
                ratio = float(r_val) if r_val is not None else None
            except KeyError:
                pass

            tolerance: Optional[float] = None
            try:
                t_val = profile["tolerance"]
                tolerance = float(t_val) if t_val is not None else None
            except KeyError:
                pass

            if method == "concave":
                if ratio == 0.15:
                    ini_desc = "Concave Équilibré (0.15)"
                    matched_variant = "concave_balanced"
                elif ratio == 0.05 and (tolerance is None or tolerance == 0):
                    ini_desc = "Concave Serré (0.05)"
                    matched_variant = "concave_tight"
                elif ratio == 0.05 and tolerance == 25.0:
                    ini_desc = "Concave Serré + Lissé (25m)"
                    matched_variant = "concave_smooth"
                else:
                    ini_desc = f"Concave (r={ratio}, tol={tolerance}m)"
                    matched_variant = "custom"
            else:
                ini_desc = "Convexe"
                matched_variant = "convex"

            base_meta: Dict[str, Any] = {
                "origin_h3": origin_h3_hex,
                "costing": costing,
                "contour": contour,
                "area_valhalla": a_val,
                "area_official_hull": a_off,
                "area_concave_balanced": a_cbal,
                "area_concave_tight": a_ctight,
                "area_concave_smooth": a_csmooth,
                "ini_hull_desc": ini_desc,
                "ini_matched_variant": matched_variant
            }

            if val_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "valhalla"},
                    "geometry": json.loads(val_json)
                })
            if official_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "official_hull"},
                    "geometry": json.loads(official_json)
                })
            if concave_bal_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "concave_balanced"},
                    "geometry": json.loads(concave_bal_json)
                })
            if concave_tight_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "concave_tight"},
                    "geometry": json.loads(concave_tight_json)
                })
            if concave_smooth_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "concave_smooth"},
                    "geometry": json.loads(concave_smooth_json)
                })
            if cells_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "cells"},
                    "geometry": json.loads(cells_json)
                })

        feature_collection = {"type": "FeatureCollection", "features": features}
        return json.dumps(feature_collection)

    except Exception as e:
        logger.error(f"❌ [GLOBAL-ARC-27] Critical failure during QA GeoJSON extraction: {e}")
        raise e
    finally:
        conn.close()