# core/utils_qa_hub.py
# VERSION ID: 01

import json
import logging
import duckdb
import h3
from pathlib import Path
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)


def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
    if h3_int is None:
        return None
    try:
        h_str = hex(h3_int)[2:]
        boundary = (
            h3.cell_to_boundary(h_str)
            if hasattr(h3, "cell_to_boundary")
            else getattr(h3, "h3_to_geo_boundary")(h_str)
        )
        coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        return f"POLYGON(({', '.join(coords)}))"
    except Exception as e:
        logger.error(f"UDF Error in H3 grid generation: {e}")
        return None


def _extract_poi_semantics(
    misc_dict: Dict[str, Any],
    sql_name: Optional[str],
    sql_basic_cat: Optional[str],
    sql_cat: Optional[str]
) -> Dict[str, str]:
    """
    [UI-PORTAL-02] & [REG-FLT-SEM-01] Resolves bi-level POI semantics (basic_category / category)
    and name from SQL JSON extraction with fallback to nested legacy structures.
    """
    raw_names = misc_dict.get("names")
    nested_name = raw_names.get("primary") if isinstance(raw_names, dict) else None
    name_val = sql_name or misc_dict.get("name") or nested_name or "Unnamed"

    raw_cats = misc_dict.get("categories")
    nested_cat = raw_cats.get("primary") if isinstance(raw_cats, dict) else None

    basic_cat = sql_basic_cat or misc_dict.get("basic_category")
    micro_cat = sql_cat or misc_dict.get("category") or misc_dict.get("primary") or nested_cat

    if basic_cat and micro_cat:
        cat_display = f"{basic_cat} / {micro_cat}"
    elif micro_cat:
        cat_display = str(micro_cat)
    elif basic_cat:
        cat_display = str(basic_cat)
    else:
        cat_display = "Unknown"

    return {
        "name": str(name_val),
        "category": cat_display,
        "basic_category": str(basic_cat) if basic_cat else "",
        "micro_category": str(micro_cat) if micro_cat else ""
    }


def _extract_building_semantics(
    b_id: Any,
    misc_dict: Dict[str, Any],
    sql_subtype: Optional[str],
    sql_class: Optional[str]
) -> Dict[str, str]:
    """
    [UI-PORTAL-02] & [REG-FLT-SEM-01] Resolves bi-level Building semantics (subtype / class).
    """
    b_subtype = sql_subtype or misc_dict.get("subtype")
    b_class = sql_class or misc_dict.get("class")

    if b_subtype and b_class:
        cat_display = f"{b_subtype} / {b_class}"
    elif b_subtype:
        cat_display = str(b_subtype)
    elif b_class:
        cat_display = str(b_class)
    else:
        cat_display = "unclassified"

    raw_name = misc_dict.get("name")
    short_id = str(b_id)[:8]
    b_name = f"{raw_name} ({short_id})" if raw_name else f"Bâtiment {short_id}"

    return {
        "name": b_name,
        "category": cat_display,
        "subtype": str(b_subtype) if b_subtype else "",
        "class": str(b_class) if b_class else ""
    }


def extract_origin_triple_geojson(
    conn: duckdb.DuckDBPyConnection,
    origin_h3: int,
    matrix_file: Path,
    matrix_cols: List[str],
    cell_col: str,
    raw_iso_file: Optional[Path],
    smooth_iso_file: Optional[Path]
) -> Dict[str, Any]:
    """
    [UI-PORTAL-02], [GLOBAL-ARC-14], [GLOBAL-ARC-45] & [GLOBAL-ARC-47]
    Reconstructs the Triple Geometry FeatureCollection (Valhalla, Hull, H3 Cells) for a single origin.
    """
    geojson_valhalla = None
    geojson_hull = None
    geojson_cells = None

    try:
        cells_row = conn.execute(f"""
            SELECT ST_AsGeoJSON(ST_Collect(list(ST_GeomFromText(h3_to_polygon_wkt({cell_col})))))
            FROM read_parquet('{matrix_file.as_posix()}')
            WHERE origin_h3_res10 = {origin_h3} AND {cell_col} IS NOT NULL
        """).fetchone()
        if cells_row and cells_row[0]:
            geojson_cells = json.loads(cells_row[0])
    except duckdb.Error:
        geojson_cells = None

    val_source: Optional[Path] = matrix_file if "geom_valhalla" in matrix_cols else (
        raw_iso_file if raw_iso_file and raw_iso_file.exists() else None
    )
    if val_source is not None:
        try:
            val_row = conn.execute(f"""
                SELECT ST_AsGeoJSON(ST_Transform(FIRST(geom_valhalla), 'EPSG:3812', 'OGC:CRS84'))
                FROM read_parquet('{val_source.as_posix()}')
                WHERE origin_h3_res10 = {origin_h3}
            """).fetchone()
            if val_row and val_row[0]:
                geojson_valhalla = json.loads(val_row[0])
        except duckdb.Error:
            geojson_valhalla = None

    hull_source: Optional[Path] = matrix_file if "geom_h3_hull" in matrix_cols else (
        smooth_iso_file if smooth_iso_file and smooth_iso_file.exists() else None
    )
    if hull_source is not None:
        try:
            hull_row = conn.execute(f"""
                SELECT ST_AsGeoJSON(ST_Transform(FIRST(geom_h3_hull), 'EPSG:3812', 'OGC:CRS84'))
                FROM read_parquet('{hull_source.as_posix()}')
                WHERE origin_h3_res10 = {origin_h3}
            """).fetchone()
            if hull_row and hull_row[0]:
                geojson_hull = json.loads(hull_row[0])
        except duckdb.Error:
            geojson_hull = None

    features = []
    if geojson_valhalla:
        features.append({
            "type": "Feature",
            "properties": {"layer_type": "valhalla", "color": "#f87171", "label": "Valhalla API Trace"},
            "geometry": geojson_valhalla
        })
    if geojson_hull:
        features.append({
            "type": "Feature",
            "properties": {"layer_type": "hull", "color": "#3b82f6", "label": "Mathematical H3 Vernis"},
            "geometry": geojson_hull
        })
    if geojson_cells:
        features.append({
            "type": "Feature",
            "properties": {"layer_type": "cells", "color": "#60a5fa", "label": "H3 Grid Cells"},
            "geometry": geojson_cells
        })

    return {"type": "FeatureCollection", "features": features}