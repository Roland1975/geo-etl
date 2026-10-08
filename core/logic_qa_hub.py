# core/logic_qa_hub.py
# VERSION ID: 16

import duckdb
import logging
import json
import h3
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
    """
    UDF for DuckDB: Converts an H3 BIGINT index back into a WGS84 Polygon WKT.
    """
    if h3_int is None: return None
    try:
        h_str = hex(h3_int)[2:]
        boundary = h3.cell_to_boundary(h_str) if hasattr(h3, 'cell_to_boundary') else getattr(h3, 'h3_to_geo_boundary')(h_str)
        coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
        if coords[0] != coords[-1]: coords.append(coords[0])
        return f"POLYGON(({', '.join(coords)}))"
    except Exception as e:
        logger.error(f"UDF Error in H3 grid generation: {e}")
        return None

class QAHubExtractor:
    """
    [UI-PORTAL-02] QA Hub & Spoke MVC Extractor.
    Strict separation of concerns: computes math, joins, and GeoJSON structures natively in DuckDB.
    [DAG-ARCHITECTURE] Fully agnostic. Reads files dynamically using upstream role_dirs mapping.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")
        
        try:
            self.conn.create_function("h3_to_polygon_wkt", _h3_to_polygon_wkt, [int], str, null_handling="special") # type: ignore
        except duckdb.NotImplementedException:
            pass # Idempotence safeguard

    def extract_hub_context(self, run_dir: Path, role_dirs: Dict[str, Path], toi_name: str, costing: str = 'pedestrian', contour: int = 15, limit: int = 5) -> Dict[str, Any]:
        """
        Extracts a deterministic sample of routing origins and unifies their data 
        across the generated matrices using semantic QA roles.
        """
        metrics_dir = role_dirs.get('accessibility_metrics')
        matrix_dir = role_dirs.get('coverage_matrix')
        filtered_dir = role_dirs.get('semantic_filtering')
        topo_dir = role_dirs.get('topology')

        if not metrics_dir or not matrix_dir:
            logger.warning(f"[UI-PORTAL-02] Missing metrics or matrix directories in DAG dependency. QA Hub bypassed.")
            return {"error": "Missing QA role directories", "origins": []}

        metrics_file = metrics_dir / f"metrics_{costing}_{contour}m_{toi_name}.parquet"
        matrix_file = matrix_dir / f"isochrones_{costing}_{contour}m_{toi_name}.parquet"
        
        filtered_places = filtered_dir / f"places_place_{toi_name}.parquet" if filtered_dir else None
        filtered_transit = filtered_dir / f"transit_stop_{toi_name}.parquet" if filtered_dir else None
        filtered_buildings = filtered_dir / f"buildings_building_{toi_name}.parquet" if filtered_dir else None

        if not metrics_file.exists() or not matrix_file.exists():
            logger.warning(f"[UI-PORTAL-02] Missing metrics or isochrones for {costing}_{contour}m. QA Hub bypassed.")
            return {"error": "Missing Parquet files", "origins": []}

        # 1. Extract the top X origins from Metrics, converting BIGINT to hex string natively
        origins_query = f"""
            SELECT
                origin_h3,
                printf('%x', origin_h3) AS origin_h3_str,
                accessible_places_count,
                accessible_transit_stops_count,
                accessible_buildings_count,
                accessible_places_ids,
                accessible_transit_stops_ids,
                accessible_buildings_ids
            FROM read_parquet('{metrics_file.as_posix()}')
            WHERE costing = '{costing}' AND contour = {contour}
            LIMIT {limit}
        """
        try:
            origins_rows = self.conn.execute(origins_query).fetchall()
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to query metrics for QA Hub: {e}")
            raise e

        try:
            desc = self.conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{matrix_file.as_posix()}')").fetchall()
            cols = [r[0] for r in desc]
            h3_cell_expr = "h3_cell_res9" if "h3_cell_res9" in cols else ("h3_cell_res10" if "h3_cell_res10" in cols else "NULL::BIGINT")
        except duckdb.Error:
            h3_cell_expr = "NULL::BIGINT"

        origins_data = []
        for row in origins_rows:
            origin_h3 = row[0]
            origin_h3_str = row[1]
            p_cnt = row[2]
            t_cnt = row[3]
            b_cnt = row[4]
            p_ids = row[5] or []
            t_ids = row[6] or []
            b_ids = row[7] or []

            # 2. Extract and reproject TRIPLE Geometries from Coverage Matrix
            geom_query = f"""
                WITH origin_data AS (
                    SELECT 
                        FIRST(geom_valhalla) AS g_val,
                        FIRST(geom_h3_hull) AS g_hull,
                        list({h3_cell_expr}) FILTER (WHERE {h3_cell_expr} IS NOT NULL) AS cells_list
                    FROM read_parquet('{matrix_file.as_posix()}')
                    WHERE origin_h3 = {origin_h3}
                )
                SELECT
                    ST_AsGeoJSON(ST_Transform(g_val, 'EPSG:3812', 'OGC:CRS84')) AS valhalla_json,
                    ST_AsGeoJSON(ST_Transform(g_hull, 'EPSG:3812', 'OGC:CRS84')) AS hull_json,
                    ST_AsGeoJSON(ST_Collect(list(ST_GeomFromText(h3_to_polygon_wkt(unnest))))) AS cells_json
                FROM (
                    SELECT g_val, g_hull, unnest(cells_list) as unnest FROM origin_data
                )
                GROUP BY g_val, g_hull
            """
            try:
                geom_row = self.conn.execute(geom_query).fetchone()
            except duckdb.Error:
                geom_row = None

            features = []
            if geom_row:
                geojson_valhalla = json.loads(geom_row[0]) if geom_row[0] else None
                geojson_hull = json.loads(geom_row[1]) if geom_row[1] else None
                geojson_cells = json.loads(geom_row[2]) if geom_row[2] else None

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

            feature_collection = {
                "type": "FeatureCollection",
                "features": features
            }

            # 3. Robust JSON Extraction: Semantic details for POIs
            pois = []
            if p_ids and filtered_places and filtered_places.exists():
                ids_str = ", ".join([f"'{uid}'" for uid in p_ids])
                if ids_str:
                    poi_query = f"""
                        SELECT
                            id,
                            CAST(to_json(misc) AS VARCHAR) AS misc_json,
                            ST_X(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lon,
                            ST_Y(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lat
                        FROM read_parquet('{filtered_places.as_posix()}')
                        WHERE id IN ({ids_str})
                    """
                    try:
                        poi_rows = self.conn.execute(poi_query).fetchall()
                        for pr in poi_rows:
                            misc_json_str = pr[1]
                            misc_dict = json.loads(misc_json_str) if misc_json_str else {}
                            
                            categories = misc_dict.get("categories") or {}
                            cat = categories.get("primary") or "Unknown" if isinstance(categories, dict) else misc_dict.get("primary") or "Unknown"
                            names = misc_dict.get("names") or {}
                            name = names.get("primary") or "Unnamed" if isinstance(names, dict) else misc_dict.get("name") or "Unnamed"

                            pois.append({
                                "id": pr[0],
                                "category": cat,
                                "name": name,
                                "lon": pr[2],
                                "lat": pr[3]
                            })
                    except duckdb.Error as e:
                        logger.warning(f"[UI-PORTAL-02] Failed to query POIs semantics natively: {e}")

            # 4. Robust JSON Extraction: Semantic details for Transit Stops
            stops = []
            if t_ids and filtered_transit and filtered_transit.exists():
                ids_str = ", ".join([f"'{uid}'" for uid in t_ids])
                if ids_str:
                    stop_query = f"""
                        SELECT
                            id,
                            CAST(to_json(misc) AS VARCHAR) AS misc_json,
                            ST_X(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lon,
                            ST_Y(ST_Centroid(ST_Transform(geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lat
                        FROM read_parquet('{filtered_transit.as_posix()}')
                        WHERE id IN ({ids_str})
                    """
                    try:
                        stop_rows = self.conn.execute(stop_query).fetchall()
                        for sr in stop_rows:
                            misc_json_str = sr[1]
                            misc_dict = json.loads(misc_json_str) if misc_json_str else {}
                            
                            stop_cat = misc_dict.get("operator") or "Unknown"
                            stop_name = misc_dict.get("name") or "Unnamed"
                            
                            stops.append({
                                "id": sr[0],
                                "category": stop_cat,
                                "name": stop_name,
                                "lon": sr[2],
                                "lat": sr[3]
                            })
                    except duckdb.Error as e:
                        logger.warning(f"[UI-PORTAL-02] Failed to query Transit Stops semantics natively: {e}")

            # 5. Extraction for Buildings + Topology
            buildings = []
            if b_ids and filtered_buildings and filtered_buildings.exists():
                ids_str = ", ".join([f"'{uid}'" for uid in b_ids])
                if ids_str:
                    f2f_join = ""
                    select_f2f = "0 AS found, '[]'::VARCHAR AS facing_segments_json"
                    
                    if topo_dir:
                        topo_store = topo_dir / f"face_to_face_store_{toi_name}.parquet"
                        if topo_store.exists():
                            f2f_join = f"LEFT JOIN read_parquet('{topo_store.as_posix()}') f2f ON b.id = f2f.building_id"
                            select_f2f = "CASE WHEN len(f2f.facing_segments) > 0 THEN 1 ELSE 0 END AS found, CAST(to_json(f2f.facing_segments) AS VARCHAR) AS facing_segments_json"
                        
                    bld_query = f"""
                        SELECT
                            b.id,
                            CAST(to_json(b.misc) AS VARCHAR) AS misc_json,
                            ST_X(ST_Centroid(ST_Transform(b.geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lon,
                            ST_Y(ST_Centroid(ST_Transform(b.geometry, 'EPSG:3812', 'OGC:CRS84'))) AS lat,
                            {select_f2f}
                        FROM read_parquet('{filtered_buildings.as_posix()}') b
                        {f2f_join}
                        WHERE b.id IN ({ids_str})
                    """
                    try:
                        bld_rows = self.conn.execute(bld_query).fetchall()
                        for br in bld_rows:
                            misc_json_str = br[1]
                            misc_dict = json.loads(misc_json_str) if misc_json_str else {}
                            b_class = misc_dict.get("class") or "building"
                            
                            found = br[4]
                            facing_segments_json_str = br[5]
                            facing_segments = json.loads(facing_segments_json_str) if facing_segments_json_str else []
                            
                            buildings.append({
                                "id": br[0],
                                "category": b_class,
                                "name": f"Bâtiment {str(br[0])[:8]}",
                                "lon": br[2],
                                "lat": br[3],
                                "found": found,
                                "facing_segments": facing_segments
                            })
                    except duckdb.Error as e:
                        logger.warning(f"[UI-PORTAL-02] Failed to query Buildings semantics natively: {e}")

            origins_data.append({
                "origin_h3": origin_h3,
                "origin_h3_str": origin_h3_str,
                "metrics": {
                    "places_count": p_cnt,
                    "transit_count": t_cnt,
                    "buildings_count": b_cnt
                },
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