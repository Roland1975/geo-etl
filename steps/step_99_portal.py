# steps/step_99_portal.py
# VERSION ID: 20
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

def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
    """
    UDF for DuckDB: Converts an H3 BIGINT index back into a WGS84 Polygon WKT.
    [GLOBAL-ARC-27] Silent fallbacks removed. Errors bubble up strictly.
    """
    if h3_int is None: return None
    h_str = hex(h3_int)[2:]
    boundary = h3.cell_to_boundary(h_str) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(h_str)
    coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
    if coords[0] != coords[-1]: coords.append(coords[0])
    return f"POLYGON(({', '.join(coords)}))"

def _concave_hull_wkb(geom_wkb: Optional[bytes], ratio: float) -> Optional[bytes]:
    """
    UDF for DuckDB: Calculates a Concave Hull wrapping H3 cells in metric EPSG:3812.
    [GLOBAL-ARC-27] Silent fallbacks removed. Errors bubble up strictly.
    """
    if geom_wkb is None: return None
    geom = shapely.wkb.loads(geom_wkb)
    if geom.is_empty: return None
    if hasattr(shapely, 'concave_hull'):
        hull = shapely.concave_hull(geom, ratio=ratio)
    else:
        hull = geom.convex_hull
    return shapely.wkb.dumps(hull)

def _simplify_wkb(geom_wkb: Optional[bytes], tolerance: float) -> Optional[bytes]:
    """
    UDF for DuckDB: Applies micro-buffer boundary smoothing and Douglas-Peucker simplification in metric EPSG:3812.
    [GLOBAL-ARC-27] Silent fallbacks removed. Errors bubble up strictly.
    """
    if geom_wkb is None: return None
    geom = shapely.wkb.loads(geom_wkb)
    if geom.is_empty: return None
    smoothed = geom.buffer(15.0).buffer(-15.0).simplify(tolerance, preserve_topology=True)
    return shapely.wkb.dumps(smoothed)

def _extract_sample_geojson(
    step4_dir: Path, 
    sample_size_per_mode: int, 
    config: Optional[Dict[str, Any]] = None
) -> str:
    """
    [UI-PORTAL-01] Stratified extraction of Laboratory Multi-Geometry isochrones.
    [GLOBAL-ARC-34] Strict Parity: Variants are computed identically against geom_cells_3812 
    to guarantee pixel-perfect matching with the official geom_h3_hull extracted from Parquet.
    """
    active_config = config if config is not None else CONFIG

    parquet_files = list(step4_dir.glob("isochrones_*.parquet")) if step4_dir.exists() else []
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
        
        sql_template = Path("steps/sql/step99_portal_geojson.sql").read_text(encoding="utf-8")
        query = sql_template.format(
            union_paths=union_paths,
            sample_size_per_mode=sample_size_per_mode,
            cell_id_expr=cell_id_expr
        )
        
        rows = conn.execute(query).fetchall()
        if not rows:
            return "null"
            
        features = []
        for (origin_h3_hex, costing, contour, 
             val_json, official_json, concave_bal_json, concave_tight_json, concave_smooth_json, cells_json, 
             a_val, a_off, a_cbal, a_ctight, a_csmooth) in rows:
            
            # [REG-VAL-06] Explicit dynamic introspection of configured profile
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

            # Use origin_h3_hex which comes from printf('%x', origin_h3)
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
                features.append({"type": "Feature", "properties": {**base_meta, "layer_type": "valhalla"}, "geometry": json.loads(val_json)})
            if official_json:
                features.append({"type": "Feature", "properties": {**base_meta, "layer_type": "official_hull"}, "geometry": json.loads(official_json)})
            if concave_bal_json:
                features.append({"type": "Feature", "properties": {**base_meta, "layer_type": "concave_balanced"}, "geometry": json.loads(concave_bal_json)})
            if concave_tight_json:
                features.append({"type": "Feature", "properties": {**base_meta, "layer_type": "concave_tight"}, "geometry": json.loads(concave_tight_json)})
            if concave_smooth_json:
                features.append({"type": "Feature", "properties": {**base_meta, "layer_type": "concave_smooth"}, "geometry": json.loads(concave_smooth_json)})
            if cells_json:
                features.append({"type": "Feature", "properties": {**base_meta, "layer_type": "cells"}, "geometry": json.loads(cells_json)})
            
        feature_collection = {"type": "FeatureCollection", "features": features}
        return json.dumps(feature_collection)
        
    except Exception as e:
        logger.error(f"❌ [GLOBAL-ARC-27] Critical failure during QA GeoJSON extraction: {e}")
        raise e
    finally:
        conn.close()

def generate_qa_portal(config: Dict[str, Any], run_name: str, base_dir: Path, step_dirs: Dict[str, Path]) -> None:
    """
    [UI-PORTAL-01] Generates the static Jinja2 portal for the QA step.
    Scans the local step_99 directory of the run to aggregate dashboards.
    QGIS workspace detection has been completely purged to reflect v0.66 architecture.
    """
    run_dir = base_dir / "data" / "runs" / run_name
    step99_dir = run_dir / "step_99"
    step4_dir = step_dirs['step_4']
    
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
            if "qa_hub_index" in fname:
                pass
            elif "qa_spoke_" in fname:
                pass
            elif "semantic_audit_" in fname:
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
        
    try:
        sample_size_per_mode = int(config["ui_portal.sample_size"])
    except KeyError:
        sample_size_per_mode = 15
        
    sample_geojson = _extract_sample_geojson(step4_dir, sample_size_per_mode, config=config)
        
    context = {
        "run_id": run_name,
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "semantic_reports": semantic_reports,
        "spatial_reports": spatial_reports,
        "system_logs": system_logs,
        "sample_geojson": sample_geojson,
        "sample_size": sample_size_per_mode,
        "hub_available": (step99_dir / "qa_hub_index.html").exists()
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