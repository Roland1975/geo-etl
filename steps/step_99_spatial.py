# steps/step_99_spatial.py
# VERSION ID: SP932

import sys
import logging
import duckdb
import pandas as pd
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)

pd.set_option('display.max_columns', None)
pd.set_option('display.width', 2000)

UI: Dict[str, str] = {
    "DASHBOARD_TITLE": "Spatial Analytics & Routing Audit",
    "DASHBOARD_SUB": "Visualizing Spatial Fragmentation (Step 3) and Isochrone Yields (Step 4)",
    "RUN": "Run",
    "NAV_TOC": "Quick Navigation (Table of Contents):",
    "CONCEPTS_TITLE": "Concepts & Methodologies",
    "CONCEPT_EXPLOSION": "Explosion Factor (Fragmentation Rate)",
    "CONCEPT_EXPLOSION_DEF": "Ratio of generated fragments to original unique entities (Total Fragments / Unique Entities). Example: A road segment crossing 3 distinct H3 cells is split into 3 pieces. Its Explosion Factor is 3.00.",
    "CONCEPT_DEBRIS": "Micro-Debris Detection",
    "CONCEPT_DEBRIS_DEF": "Topological artifacts (slivers) created during spatial intersection (ST_Intersection). Defined here as polygons < 1 m² or lines < 0.1 m. Example: A building barely touching a hex boundary creates a useless 0.05 m² fragment.",
    "CONCEPT_HOTSPOTS": "H3 Hotspots (Fragment Density)",
    "CONCEPT_HOTSPOTS_DEF": "Identifies the hexagonal cells concentrating the highest volume of geometry fragments. Highly useful for spotting dense urban cores or complex network intersections.",
    "STEP_3_TITLE": "Step 3: Spatial Clipping (1-N Fragmentation)",
    "STEP_4_TITLE": "Step 4: Valhalla Routing (Isochrones)",
    "NO_DATA_S3": "No Step 3 (Clipped) data found in this run.",
    "NO_DATA_S4": "No Step 4 (Isochrones) data found in this run.",
    "TOTAL_FRAGMENTS": "Total Fragments",
    "UNIQUE_IDS": "Unique Entities",
    "EXPLOSION_FACTOR": "Explosion Factor",
    "GEOM_CONTRACT": "MULTI* Compliance",
    "MICRO_DEBRIS": "Micro-Debris Detected",
    "H3_HOTSPOTS": "Top 5 H3 Hotspots (Fragment Density)",
    "FILE": "File",
    "METRICS": "Fragmentation Metrics",
    "TOPOLOGY": "Topological Integrity",
    "ROUTING_YIELD": "Global Routing Yield",
    "POIS_BASELINE": "Target POIs (Step 2 Baseline)",
    "POIS_ROUTED": "Successfully Routed POIs",
    "SUCCESS_RATE": "Success Rate",
    "COSTING": "Transport Mode",
    "CONTOUR": "Time Contour (min)",
    "ISO_COUNT": "Isochrones Generated",
    "REACH_STATS": "Spatial Reach Stats (km²)",
    "INVALID_GEOMS": "Invalid Geometries",
    "MATRIX_TITLE": "Coverage Matrix & Spatial Reach",
    "DEBRIS_DESC": "< 1m² (Polygons) or < 0.1m (Lines)",
    "FRAG_AVG": "fragments / entity",
    "VALID_OK": "100% Valid",
    "WARNING": "Warning",
    "MIN": "Min",
    "MAX": "Max",
    "AVG": "Avg",
    "MED": "Med",
    "STD": "σ"
}

def generate_txt_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Path:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    output_file = audit_dir / f"{run_name}_spatial.txt"

    step3_files = sorted(run_dir.rglob("step_3/*.parquet"))
    step4_files = sorted(run_dir.rglob("step_4/*.parquet"))
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL SPATIAL ANALYTICS REPORT ===\n")
        f.write(f"RUN: {run_name}\n")
        f.write(f"STEP 3 FILES: {len(step3_files)}\n")
        f.write(f"STEP 4 FILES: {len(step4_files)}\n\n")

        for filepath in step3_files + step4_files:
            f.write("=" * 80 + "\n" + f"📁 FILE: {filepath.relative_to(base_dir)}\n" + "=" * 80 + "\n")
            try:
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath.as_posix()}');").df()
                f.write(summary_df[['column_name', 'column_type']].to_string(index=False) + "\n\n")
            except Exception as e:
                logger.error(f"Error reading file {filepath.name} for TXT audit: {e}")
                raise e

    return output_file

def audit_step_3(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
    results: Dict[str, Any] = {}
    step3_dir = base_dir / "data" / "runs" / run_name / "step_3"
    
    if not step3_dir.exists(): return results

    for filepath in step3_dir.glob("*.parquet"):
        str_path = filepath.as_posix()
        try:
            geom_expr = "geometry"
            try: 
                conn.execute(f"SELECT ST_GeometryType(geometry) FROM read_parquet('{str_path}') LIMIT 1")
            except duckdb.Error: 
                geom_expr = "ST_GeomFromWKB(geometry)"

            counts = conn.execute(f"SELECT COUNT(*), COUNT(DISTINCT id) FROM read_parquet('{str_path}')").fetchone()
            if not counts: continue
            total_fragments, unique_ids = counts[0], counts[1]
            explosion_factor = (total_fragments / unique_ids) if unique_ids > 0 else 0.0

            geom_types = conn.execute(f"SELECT DISTINCT ST_GeometryType({geom_expr}) FROM read_parquet('{str_path}')").fetchall()
            types_list = [str(t[0]).upper() for t in geom_types if t[0]]
            is_multi_compliant = all(t.startswith('MULTI') for t in types_list) if types_list else True
            
            debris_count = 0
            if any('POLYGON' in t for t in types_list):
                res = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}') WHERE ST_Area({geom_expr}) < 1.0").fetchone()
                debris_count = res[0] if res else 0
            elif any('LINE' in t for t in types_list):
                res = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}') WHERE ST_Length({geom_expr}) < 0.1").fetchone()
                debris_count = res[0] if res else 0

            # Dynamic identification of the macro H3 column (usually h3_res8)
            desc_cols = [r[0] for r in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()]
            h3_macro_col = next((c for c in ["h3_res8", "h3_res9", "h3_res10"] if c in desc_cols), None)
            
            hotspots = []
            if h3_macro_col:
                hotspots = conn.execute(f"""
                    SELECT CAST(h3_val AS VARCHAR) as h3_str, COUNT(*) as cnt 
                    FROM (SELECT unnest({h3_macro_col}) as h3_val FROM read_parquet('{str_path}'))
                    GROUP BY h3_str 
                    ORDER BY cnt DESC 
                    LIMIT 5
                """).fetchall()

            results[filepath.name] = {
                "total_fragments": total_fragments, "unique_ids": unique_ids, "explosion_factor": explosion_factor,
                "geom_types": types_list, "multi_compliant": is_multi_compliant, "debris_count": debris_count, "hotspots": hotspots
            }
        except duckdb.Error as e:
            logger.error(f"Error auditing Step 3 file {filepath.name}: {e}")
            raise e
            
    return results

def audit_step_4(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
    results: Dict[str, Any] = {"global_yield": {"baseline_pois": 0, "routed_pois": 0, "success_rate": 0.0}, "matrix": []}
    run_dir = base_dir / "data" / "runs" / run_name
    step2_dir, step4_dir = run_dir / "step_2", run_dir / "step_4"
    
    if not step4_dir.exists(): return results

    try:
        baseline_file = list(step2_dir.glob("places_place_*.parquet"))
        if baseline_file:
            res_base = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{baseline_file[0].as_posix()}')").fetchone()
            results["global_yield"]["baseline_pois"] = res_base[0] if res_base else 0
            res_routed = conn.execute(f"SELECT COUNT(DISTINCT id) FROM read_parquet('{step4_dir.as_posix()}/*.parquet')").fetchone()
            results["global_yield"]["routed_pois"] = res_routed[0] if res_routed else 0
            if results["global_yield"]["baseline_pois"] > 0:
                results["global_yield"]["success_rate"] = (results["global_yield"]["routed_pois"] / results["global_yield"]["baseline_pois"]) * 100.0
    except duckdb.Error as e: 
        logger.warning(f"Could not calculate global routing yield baseline: {e}")

    for filepath in step4_dir.glob("*.parquet"):
        str_path = filepath.as_posix()
        try:
            geom_expr = "isochrone_geom"
            try: 
                conn.execute(f"SELECT ST_GeometryType(isochrone_geom) FROM read_parquet('{str_path}') LIMIT 1")
            except duckdb.Error: 
                geom_expr = "ST_GeomFromWKB(isochrone_geom)"
                
            rows = conn.execute(f"SELECT costing, contour, COUNT(*) as iso_count, COUNT(DISTINCT id) as unique_origins, MIN(ST_Area({geom_expr}))/1000000.0 as min_reach, MAX(ST_Area({geom_expr}))/1000000.0 as max_reach, AVG(ST_Area({geom_expr}))/1000000.0 as avg_reach, APPROX_QUANTILE(ST_Area({geom_expr}), 0.5)/1000000.0 as med_reach, STDDEV(ST_Area({geom_expr}))/1000000.0 as std_reach, SUM(CASE WHEN ST_IsValid({geom_expr}) = false THEN 1 ELSE 0 END) as invalid_count FROM read_parquet('{str_path}') GROUP BY costing, contour ORDER BY costing, contour").fetchall()
            for r in rows:
                results["matrix"].append({
                    "costing": str(r[0]), "contour": int(r[1]), "iso_count": int(r[2]), "unique_origins": int(r[3]),
                    "min": float(r[4] or 0.0), "max": float(r[5] or 0.0), "avg": float(r[6] or 0.0), "med": float(r[7] or 0.0), "std": float(r[8] or 0.0), "invalid_count": int(r[9] or 0)
                })
        except duckdb.Error as e: 
            logger.error(f"Error auditing Step 4 file {filepath.name}: {e}")
            raise e

    return results

def generate_html_dashboard(step3_data: Dict[str, Any], step4_data: Dict[str, Any], output_path: str, run_name: str, base_dir: Path) -> None:
    from jinja2 import Environment, FileSystemLoader
    
    env = Environment(loader=FileSystemLoader(str(base_dir / "templates")))
    template = env.get_template("spatial_dashboard.html.j2")
    
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(template.render(
                UI=UI,
                run_name=run_name,
                step3_data=step3_data,
                step4_data=step4_data
            ))
        logger.info(f"✅ Generated Spatial Analytics Dashboard at: {output_path}")
    except IOError as e:
        logger.error(f"❌ Error writing Spatial HTML output: {e}")
        raise e

def run_spatial_analytics_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> None:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    txt_path = generate_txt_audit(run_name, base_dir, conn)
    logger.info(f"✅ TXT Spatial Audit successfully generated at: {txt_path}")
    
    step3_data = audit_step_3(run_name, base_dir, conn)
    step4_data = audit_step_4(run_name, base_dir, conn)
    
    generate_html_dashboard(step3_data, step4_data, str(audit_dir / f"spatial_audit_analytics_{run_name}.html"), run_name, base_dir)