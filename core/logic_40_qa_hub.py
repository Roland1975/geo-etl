# core/logic_40_qa_hub.py
# VERSION ID: 24

import duckdb
import logging
import json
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
            if hasattr(h3, 'cell_to_boundary')
            else getattr(h3, 'h3_to_geo_boundary')(h_str)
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


class QAHubExtractor:
    """
    [UI-PORTAL-02] QA Hub & Spoke MVC Extractor.
    [GLOBAL-ARC-45] Strict Flat Relational Schema compliance (Zero LIST/ARRAY, Zero UNNEST).
    [GLOBAL-ARC-47] Supports decoupled Isochrone stages:
      - Alias 25 (isochrone_raw): geom_valhalla
      - Alias 26 (coverage_matrix): flat isochrone_h3_cell
      - Alias 27 (isochrone_smoothing): optional geom_h3_hull (gracefully bypassed if disabled [GLOBAL-ARC-14]).
    [REG-FLT-DEDUP-01] Reconciles master entities and siblings_ids for POIs and Transit Stops.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("LOAD spatial;")

        try:
            self.conn.create_function("h3_to_polygon_wkt", _h3_to_polygon_wkt, [int], str, null_handling="special")  # type: ignore
        except duckdb.NotImplementedException:
            pass

    def extract_hub_context(
        self,
        run_dir: Path,
        role_dirs: Dict[str, Path],
        toi_name: str,
        costing: str = 'pedestrian',
        contour: int = 15,
        limit: int = 5
    ) -> Dict[str, Any]:
        metrics_dir = role_dirs.get('accessibility_metrics')
        matrix_dir = role_dirs.get('coverage_matrix')
        raw_iso_dir = role_dirs.get('isochrone_raw')
        smooth_iso_dir = role_dirs.get('isochrone_smoothing')
        filtered_dir = role_dirs.get('semantic_filtering')
        fs_dir = role_dirs.get('spatial_feature_store')
        topo_dir = role_dirs.get('topology')

        if not metrics_dir or not matrix_dir or not fs_dir:
            logger.warning("[UI-PORTAL-02] Missing core directories in DAG dependency. QA Hub bypassed.")
            return {"error": "Missing QA role directories", "origins": []}

        iso_filename = f"isochrones_{costing}_{contour}m_{toi_name}.parquet"
        metrics_file = metrics_dir / f"metrics_{costing}_{contour}m_{toi_name}.parquet"
        matrix_file = matrix_dir / iso_filename
        fs_file = fs_dir / f"feature_store_res10_{toi_name}.parquet"

        raw_iso_file = (raw_iso_dir / iso_filename) if raw_iso_dir else (run_dir / "alias_25__build_isochrones" / iso_filename)
        smooth_iso_file = (smooth_iso_dir / iso_filename) if smooth_iso_dir else (run_dir / "alias_27__smooth_isochrones" / iso_filename)

        filtered_places = filtered_dir / f"places_place_{toi_name}.parquet" if filtered_dir else None
        filtered_transit = filtered_dir / f"transit_stop_{toi_name}.parquet" if filtered_dir else None
        filtered_buildings = filtered_dir / f"buildings_building_{toi_name}.parquet" if filtered_dir else None

        if not metrics_file.exists() or not matrix_file.exists() or not fs_file.exists():
            logger.warning("[UI-PORTAL-02] Missing metrics, fs or isochrones. QA Hub bypassed.")
            return {"error": "Missing Parquet files", "origins": []}

        try:
            matrix_desc = self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{matrix_file.as_posix()}')").fetchall()
            matrix_cols = [str(r[0]) for r in matrix_desc]
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect coverage matrix: {e}")
            raise e

        cell_col = "isochrone_h3_cell" if "isochrone_h3_cell" in matrix_cols else "h3_cell_res10"

        origins_query = f"""
            SELECT
                origin_h3_res10,
                printf('%x', origin_h3_res10) AS origin_h3_str,
                accessible_places_count,
                accessible_transit_stops_count,
                accessible_buildings_count
            FROM read_parquet('{metrics_file.as_posix()}')
            WHERE costing = '{costing}' AND contour = {contour}
            ORDER BY origin_h3_res10 ASC
            LIMIT {limit}
        """
        try:
            origins_rows = self.conn.execute(origins_query).fetchall()
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to query metrics for QA Hub: {e}")
            raise e

        origins_data = []
        for row in origins_rows:
            origin_h3 = row[0]
            origin_h3_str = row[1]
            p_cnt = row[2]
            t_cnt = row[3]
            b_cnt = row[4]

            geojson_valhalla = None
            geojson_hull = None
            geojson_cells = None

            # 1. Extract Flat H3 Grid Cells directly (Zero UNNEST [GLOBAL-ARC-45])
            try:
                cells_row = self.conn.execute(f"""
                    SELECT ST_AsGeoJSON(ST_Collect(list(ST_GeomFromText(h3_to_polygon_wkt({cell_col})))))
                    FROM read_parquet('{matrix_file.as_posix()}')
                    WHERE origin_h3_res10 = {origin_h3} AND {cell_col} IS NOT NULL
                """).fetchone()
                if cells_row and cells_row[0]:
                    geojson_cells = json.loads(cells_row[0])
            except duckdb.Error:
                geojson_cells = None

            # 2. Extract Raw Valhalla Geometry (Alias 25 or embedded column)
            val_source_file: Optional[Path] = None
            if "geom_valhalla" in matrix_cols:
                val_source_file = matrix_file
            elif raw_iso_file and raw_iso_file.exists():
                val_source_file = raw_iso_file

            if val_source_file is not None:
                try:
                    val_row = self.conn.execute(f"""
                        SELECT ST_AsGeoJSON(ST_Transform(FIRST(geom_valhalla), 'EPSG:3812', 'OGC:CRS84'))
                        FROM read_parquet('{val_source_file.as_posix()}')
                        WHERE origin_h3_res10 = {origin_h3}
                    """).fetchone()
                    if val_row and val_row[0]:
                        geojson_valhalla = json.loads(val_row[0])
                except duckdb.Error:
                    geojson_valhalla = None

            # 3. Extract Smoothed H3 Hull Geometry (Alias 27 optional toggle [GLOBAL-ARC-14])
            hull_source_file: Optional[Path] = None
            if "geom_h3_hull" in matrix_cols:
                hull_source_file = matrix_file
            elif smooth_iso_file and smooth_iso_file.exists():
                hull_source_file = smooth_iso_file

            if hull_source_file is not None:
                try:
                    hull_row = self.conn.execute(f"""
                        SELECT ST_AsGeoJSON(ST_Transform(FIRST(geom_h3_hull), 'EPSG:3812', 'OGC:CRS84'))
                        FROM read_parquet('{hull_source_file.as_posix()}')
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

            feature_collection = {"type": "FeatureCollection", "features": features}

            def fetch_entities(target_table_path: Optional[Path], theme: str) -> List[Any]:
                if p_cnt == 0 and theme == "places":
                    return []
                if t_cnt == 0 and theme == "transit":
                    return []
                if b_cnt == 0 and theme == "buildings":
                    return []
                if not target_table_path or not target_table_path.exists():
                    return []

                try:
                    tbl_desc = self.conn.execute(
                        f"DESCRIBE SELECT * FROM read_parquet('{target_table_path.as_posix()}')"
                    ).fetchall()
                    tbl_cols = [str(r[0]) for r in tbl_desc]
                except duckdb.Error:
                    tbl_cols = []

                join_cond = (
                    "t.id = a.entity_id OR list_contains(COALESCE(t.siblings_ids, []::VARCHAR[]), a.entity_id)"
                    if "siblings_ids" in tbl_cols
                    else "t.id = a.entity_id"
                )

                query = f"""
                    WITH accessible_ids AS (
                        SELECT DISTINCT fs.entity_id
                        FROM read_parquet('{matrix_file.as_posix()}') m
                        JOIN read_parquet('{fs_file.as_posix()}') fs ON m.{cell_col} = fs.h3_index
                        WHERE m.origin_h3_res10 = {origin_h3} AND fs.theme = '{theme}'
                    ),
                    grouped_entities AS (
                        SELECT
                            t.id,
                            CAST(to_json(FIRST(t.misc)) AS VARCHAR) AS misc_json,
                            ST_X(ST_Centroid(ST_Transform(FIRST(t.geometry), 'EPSG:3812', 'OGC:CRS84'))) AS lon,
                            ST_Y(ST_Centroid(ST_Transform(FIRST(t.geometry), 'EPSG:3812', 'OGC:CRS84'))) AS lat,
                            COUNT(DISTINCT a.entity_id) AS represented_count
                        FROM read_parquet('{target_table_path.as_posix()}') t
                        JOIN accessible_ids a ON {join_cond}
                        GROUP BY t.id
                    )
                    SELECT
                        id,
                        misc_json,
                        lon,
                        lat,
                        represented_count,
                        json_extract_string(misc_json, '$.name') AS sql_name,
                        json_extract_string(misc_json, '$.basic_category') AS sql_basic_category,
                        json_extract_string(misc_json, '$.category') AS sql_category,
                        json_extract_string(misc_json, '$.operator') AS sql_operator
                    FROM grouped_entities
                """
                try:
                    return self.conn.execute(query).fetchall()
                except duckdb.Error as e:
                    logger.warning(f"[UI-PORTAL-02] Failed to query semantics natively for {theme}: {e}")
                    return []

            pois = []
            poi_rows = fetch_entities(filtered_places, "places")
            for pr in poi_rows:
                misc_json_str = pr[1]
                misc_dict = json.loads(misc_json_str) if misc_json_str else {}
                sem = _extract_poi_semantics(misc_dict, pr[5], pr[6], pr[7])
                pois.append({
                    "id": pr[0],
                    "category": sem["category"],
                    "basic_category": sem["basic_category"],
                    "micro_category": sem["micro_category"],
                    "name": sem["name"],
                    "lon": pr[2],
                    "lat": pr[3],
                    "represented_count": int(pr[4] or 1)
                })

            stops = []
            stop_rows = fetch_entities(filtered_transit, "transit")
            for sr in stop_rows:
                misc_json_str = sr[1]
                misc_dict = json.loads(misc_json_str) if misc_json_str else {}
                stop_cat = sr[8] or misc_dict.get("operator") or "Unknown"
                stop_name = sr[5] or misc_dict.get("name") or "Unnamed"
                stops.append({
                    "id": sr[0],
                    "category": str(stop_cat),
                    "name": str(stop_name),
                    "lon": sr[2],
                    "lat": sr[3],
                    "represented_count": int(sr[4] or 1)
                })

            buildings = []
            if b_cnt > 0 and filtered_buildings and filtered_buildings.exists():
                f2f_join = ""
                select_f2f = "0 AS found, '[]'::VARCHAR AS facing_segments_json"
                if topo_dir:
                    topo_store = topo_dir / f"face_to_face_store_{toi_name}.parquet"
                    if topo_store.exists():
                        f2f_join = f"LEFT JOIN read_parquet('{topo_store.as_posix()}') f2f ON b.id = f2f.building_id"
                        select_f2f = (
                            "CASE WHEN len(f2f.facing_segments) > 0 THEN 1 ELSE 0 END AS found, "
                            "CAST(to_json(f2f.facing_segments) AS VARCHAR) AS facing_segments_json"
                        )

                bld_query = f"""
                    WITH raw_buildings AS (
                        SELECT
                            b.id,
                            CAST(to_json(b.misc) AS VARCHAR) AS misc_json,
                            ST_X(ST_Centroid(ST_Transform(b.geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lon,
                            ST_Y(ST_Centroid(ST_Transform(b.geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lat,
                            {select_f2f}
                        FROM read_parquet('{filtered_buildings.as_posix()}') b
                        {f2f_join}
                        WHERE b.id IN (
                            SELECT DISTINCT fs.entity_id
                            FROM read_parquet('{matrix_file.as_posix()}') m
                            JOIN read_parquet('{fs_file.as_posix()}') fs ON m.{cell_col} = fs.h3_index
                            WHERE m.origin_h3_res10 = {origin_h3} AND fs.theme = 'buildings'
                        )
                    )
                    SELECT
                        id,
                        misc_json,
                        lon,
                        lat,
                        found,
                        facing_segments_json,
                        json_extract_string(misc_json, '$.subtype') AS sql_subtype,
                        json_extract_string(misc_json, '$.class') AS sql_class
                    FROM raw_buildings
                """
                try:
                    bld_rows = self.conn.execute(bld_query).fetchall()
                    for br in bld_rows:
                        misc_json_str = br[1]
                        misc_dict = json.loads(misc_json_str) if misc_json_str else {}
                        b_sem = _extract_building_semantics(br[0], misc_dict, br[6], br[7])
                        found = br[4]
                        facing_segments_json_str = br[5]
                        facing_segments = json.loads(facing_segments_json_str) if facing_segments_json_str else []
                        buildings.append({
                            "id": br[0],
                            "category": b_sem["category"],
                            "subtype": b_sem["subtype"],
                            "class": b_sem["class"],
                            "name": b_sem["name"],
                            "lon": br[2],
                            "lat": br[3],
                            "found": found,
                            "facing_segments": facing_segments,
                            "represented_count": 1
                        })
                except duckdb.Error as e:
                    logger.warning(f"[UI-PORTAL-02] Failed to query Buildings semantics natively: {e}")

            origins_data.append({
                "origin_h3": origin_h3,
                "origin_h3_str": origin_h3_str,
                "metrics": {"places_count": p_cnt, "transit_count": t_cnt, "buildings_count": b_cnt},
                "geojson": feature_collection,
                "pois": sorted(pois, key=lambda x: str(x.get("category", ""))),
                "stops": sorted(stops, key=lambda x: str(x.get("category", ""))),
                "buildings": sorted(buildings, key=lambda x: str(x.get("category", "")))
            })

        return {
            "run_id": run_dir.name,
            "costing": costing,
            "contour": contour,
            "limit": limit,
            "origins": origins_data
        }