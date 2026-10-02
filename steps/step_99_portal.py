# steps/step_99_portal.py
# VERSION ID: 14
import os
import datetime
import json
import duckdb
import h3
import shapely
import shapely.wkb
import shapely.geometry
from pathlib import Path
from typing import Dict, Any, List, Optional
import logging
from jinja2 import Environment, FileSystemLoader
from config.settings import CONFIG
from core.udfs_spatial import parse_hull_profile

logger = logging.getLogger(__name__)

def _h3_to_polygon_wkt(h3_int: int) -> Optional[str]:
    """
    UDF for DuckDB: Converts an H3 BIGINT index back into a WGS84 Polygon WKT.
    """
    if h3_int is None: return None
    try:
        h_str = hex(h3_int)[2:]
        boundary = h3.cell_to_boundary(h_str) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(h_str)
        coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
        if coords[0] != coords[-1]: coords.append(coords[0])
        return f"POLYGON(({', '.join(coords)}))"
    except Exception:
        return None

def _concave_hull_wkb(geom_wkb: Optional[bytes], ratio: float = 0.15) -> Optional[bytes]:
    """
    UDF for DuckDB: Calculates a Concave Hull wrapping H3 cells in metric EPSG:3812.
    """
    if geom_wkb is None: return None
    try:
        geom = shapely.wkb.loads(geom_wkb)
        if geom.is_empty: return None
        if hasattr(shapely, 'concave_hull'):
            hull = shapely.concave_hull(geom, ratio=ratio)
        else:
            hull = geom.convex_hull
        return shapely.wkb.dumps(hull)
    except Exception:
        return None

def _simplify_wkb(geom_wkb: Optional[bytes], tolerance: float = 25.0) -> Optional[bytes]:
    """
    UDF for DuckDB: Applies micro-buffer boundary smoothing and Douglas-Peucker simplification in metric EPSG:3812.
    """
    if geom_wkb is None: return None
    try:
        geom = shapely.wkb.loads(geom_wkb)
        if geom.is_empty: return None
        smoothed = geom.buffer(15.0).buffer(-15.0).simplify(tolerance, preserve_topology=True)
        return shapely.wkb.dumps(smoothed)
    except Exception:
        return None

def _extract_sample_geojson(
    step4_dir: Path, 
    sample_size_per_mode: int, 
    config: Optional[Dict[str, Any]] = None
) -> str:
    """
    [UI-PORTAL-01] Stratified extraction of Laboratory Multi-Geometry isochrones.
    Extracts Valhalla Trace, H3 Cells, Official INI Hull, Balanced Concave Hull (0.15),
    Tight Concave Hull (0.05), and Tight Concave Hull with boundary smoothing.
    Enriches features with INI profile descriptions for interactive widget labeling.
    """
    # [GLOBAL-ARC-25] Utilise la configuration injectée ou se rattache au SSOT CONFIG
    active_config = config if config is not None else CONFIG

    parquet_files = list(step4_dir.glob("isochrones_*.parquet"))
    if not parquet_files:
        return "null"

    conn = duckdb.connect(':memory:')
    try:
        conn.execute("INSTALL spatial; LOAD spatial;")
        conn.create_function("h3_to_polygon_wkt", _h3_to_polygon_wkt, [int], str, null_handling="special") # type: ignore
        conn.create_function("concave_hull_wkb", _concave_hull_wkb, [bytes, float], bytes, null_handling="special") # type: ignore
        conn.create_function("simplify_wkb", _simplify_wkb, [bytes, float], bytes, null_handling="special") # type: ignore
        
        union_paths = ", ".join([f"'{pq.as_posix()}'" for pq in parquet_files])
        
        desc = conn.execute(f"DESCRIBE SELECT * FROM read_parquet([{union_paths}], union_by_name=true)").fetchall()
        cols = [r[0] for r in desc]
        
        h3_exprs = []
        if "h3_cell_res9" in cols:
            h3_exprs.append("try_cast(p.h3_cell_res9 AS BIGINT)")
        if "h3_cell_res10" in cols:
            h3_exprs.append("try_cast(p.h3_cell_res10 AS BIGINT)")
            
        cell_id_expr = f"COALESCE({', '.join(h3_exprs)})" if h3_exprs else "NULL::BIGINT"
        
        query = f"""
            WITH unique_isochrones AS (
                SELECT DISTINCT origin_h3, costing, contour
                FROM read_parquet([{union_paths}], union_by_name=true)
            ),
            ranked_isochrones AS (
                SELECT origin_h3, costing, contour,
                       row_number() OVER (PARTITION BY costing ORDER BY random()) as rn
                FROM unique_isochrones
            ),
            sampled_isochrones AS (
                SELECT origin_h3, costing, contour
                FROM ranked_isochrones
                WHERE rn <= {sample_size_per_mode}
            ),
            full_data AS (
                SELECT 
                    p.origin_h3, p.costing, p.contour,
                    p.geom_valhalla, p.geom_h3_hull,
                    {cell_id_expr} as cell_id
                FROM read_parquet([{union_paths}], union_by_name=true) p
                INNER JOIN sampled_isochrones s 
                ON p.origin_h3 = s.origin_h3 AND p.costing = s.costing AND p.contour = s.contour
            ),
            aggregated AS (
                SELECT 
                    origin_h3, costing, contour,
                    FIRST(geom_valhalla) AS geom_valhalla,
                    FIRST(geom_h3_hull) AS geom_official_hull,
                    ST_Collect(list(ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(cell_id)), 'OGC:CRS84', 'EPSG:3812'))) AS geom_cells_3812,
                    ST_Collect(list(ST_GeomFromText(h3_to_polygon_wkt(cell_id)))) AS geom_cells_wgs84
                FROM full_data
                GROUP BY origin_h3, costing, contour
            ),
            morphed AS (
                SELECT 
                    origin_h3, costing, contour,
                    geom_valhalla,
                    geom_official_hull,
                    geom_cells_wgs84,
                    ST_GeomFromWKB(concave_hull_wkb(ST_AsWKB(geom_cells_3812), 0.15)) AS geom_concave_balanced,
                    ST_GeomFromWKB(concave_hull_wkb(ST_AsWKB(geom_cells_3812), 0.05)) AS geom_concave_tight,
                    ST_GeomFromWKB(simplify_wkb(concave_hull_wkb(ST_AsWKB(geom_cells_3812), 0.05), 25.0)) AS geom_concave_smooth
                FROM aggregated
            )
            SELECT 
                CAST(origin_h3 AS VARCHAR),
                costing,
                contour,
                ST_AsGeoJSON(ST_Transform(geom_valhalla, 'EPSG:3812', 'OGC:CRS84')),
                ST_AsGeoJSON(ST_Transform(geom_official_hull, 'EPSG:3812', 'OGC:CRS84')),
                ST_AsGeoJSON(ST_Transform(geom_concave_balanced, 'EPSG:3812', 'OGC:CRS84')),
                ST_AsGeoJSON(ST_Transform(geom_concave_tight, 'EPSG:3812', 'OGC:CRS84')),
                ST_AsGeoJSON(ST_Transform(geom_concave_smooth, 'EPSG:3812', 'OGC:CRS84')),
                ST_AsGeoJSON(geom_cells_wgs84),
                ROUND(ST_Area(geom_valhalla) / 1000000.0, 3),
                ROUND(ST_Area(geom_official_hull) / 1000000.0, 3),
                ROUND(ST_Area(geom_concave_balanced) / 1000000.0, 3),
                ROUND(ST_Area(geom_concave_tight) / 1000000.0, 3),
                ROUND(ST_Area(geom_concave_smooth) / 1000000.0, 3)
            FROM morphed
            ORDER BY costing, contour
        """
        rows = conn.execute(query).fetchall()
        if not rows:
            return "null"
            
        features = []
        for (origin_h3, costing, contour, 
             val_json, official_json, concave_bal_json, concave_tight_json, concave_smooth_json, cells_json, 
             a_val, a_off, a_cbal, a_ctight, a_csmooth) in rows:
            
            # [REG-VAL-06] Introspection fine du profil INI configuré
            profile = parse_hull_profile(active_config, costing, int(contour))
            method = str(profile.get("method", "convex")).lower()
            ratio = profile.get("ratio")
            tolerance = profile.get("tolerance")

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

            base_meta = {
                "origin_h3": origin_h3,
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
            
            # Layer 1: Trace Valhalla API
            if val_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "valhalla"},
                    "geometry": json.loads(val_json)
                })
            
            # Layer 2: Official INI Hull
            if official_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "official_hull"},
                    "geometry": json.loads(official_json)
                })
                
            # Layer 3: Concave Hull Balanced (0.15)
            if concave_bal_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "concave_balanced"},
                    "geometry": json.loads(concave_bal_json)
                })
                
            # Layer 4: Concave Hull Tight (0.05)
            if concave_tight_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "concave_tight"},
                    "geometry": json.loads(concave_tight_json)
                })

            # Layer 5: Concave Hull Tight + Smoothed (25m)
            if concave_smooth_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "concave_smooth"},
                    "geometry": json.loads(concave_smooth_json)
                })
                
            # Layer 6: H3 Individual Cells
            if cells_json:
                features.append({
                    "type": "Feature",
                    "properties": {**base_meta, "layer_type": "cells"},
                    "geometry": json.loads(cells_json)
                })
            
        feature_collection = {
            "type": "FeatureCollection",
            "features": features
        }
        return json.dumps(feature_collection)
        
    except Exception as e:
        logger.error(f"❌ [GLOBAL-ARC-27] Critical failure during QA GeoJSON extraction: {e}")
        raise e
    finally:
        conn.close()

def generate_qa_portal(config: Dict[str, Any], run_name: str, base_dir: Path) -> None:
    """
    [UI-PORTAL-01] Generates the static Jinja2 portal for the QA step.
    Scans the local step_99 directory of the run to aggregate dashboards.
    """
    run_dir = base_dir / "data" / "runs" / run_name
    step99_dir = run_dir / "step_99"
    step4_dir = run_dir / "step_4"
    step4_workspaces_dir = step4_dir / "workspaces"
    
    step99_dir.mkdir(parents=True, exist_ok=True)
    
    semantic_reports: List[Dict[str, str]] = []
    spatial_reports: List[Dict[str, str]] = []
    system_logs: List[Dict[str, str]] = []
    
    for filepath in step99_dir.iterdir():
        if not filepath.is_file():
            continue
            
        fname = filepath.name
        rel_path = fname 
        
        if fname.endswith(".html"):
            if "semantic_audit_" in fname:
                title = "Semantic Matrix"
                if "step_0" in fname: title = "Step 0 (WGS84) Semantic Matrix"
                elif "step_1" in fname: title = "Step 1 (H3) Semantic Matrix"
                elif "step_2" in fname: title = "Step 2 (Filtered) Semantic Matrix"
                elif "compare" in fname: title = "Global Comparison Dashboard"
                elif "exploration" in fname: title = "Data Exploration Results (SQL Snippets)"
                
                semantic_reports.append({
                    "title": title,
                    "description": f"Audit matrix detailing metadata presence for {fname}." if "exploration" not in fname else "Exploratory SQL queries focusing on primary categories and road capacities.",
                    "filename": rel_path
                })
            elif "spatial_audit_" in fname:
                spatial_reports.append({
                    "title": "Spatial & Accessibility Dashboard",
                    "description": "Fragmentation metrics, Valhalla routing yields, and Step 5 Multimodal Accessibility stats.",
                    "filename": rel_path
                })
        elif fname.endswith(".txt"):
            system_logs.append({
                "title": f"Raw Text Audit: {fname}",
                "description": "Quick CLI-friendly text summary generated natively via DuckDB.",
                "filename": rel_path
            })
            
    semantic_reports.sort(key=lambda x: x["title"])
    
    qgis_count = 0
    if step4_workspaces_dir.exists():
        qgis_count = len(list(step4_workspaces_dir.glob("*.qgs")))
        
    sample_size_per_mode = int(config["ui_portal.sample_size"])
    sample_geojson = _extract_sample_geojson(step4_dir, sample_size_per_mode, config=config)
        
    context = {
        "run_id": run_name,
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "semantic_reports": semantic_reports,
        "spatial_reports": spatial_reports,
        "qgis_workspaces": {"count": qgis_count},
        "system_logs": system_logs,
        "sample_geojson": sample_geojson,
        "sample_size": sample_size_per_mode
    }
    
    templates_dir = base_dir / "steps" / "templates"
    env = Environment(loader=FileSystemLoader(str(templates_dir)))
    template = env.get_template("portal_index.html.j2")
    
    output_html = template.render(context)
    
    output_path = step99_dir / "index.html"
    try:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(output_html)
        logger.info(f"   🌐 [UI-PORTAL-01] QA Portal generated successfully at: {output_path.as_posix()}")
    except Exception as e:
        logger.error(f"Failed to generate QA Portal HTML: {e}")
        raise e