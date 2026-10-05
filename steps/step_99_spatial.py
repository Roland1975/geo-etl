# steps/step_99_spatial.py
# VERSION ID: 08

import sys
import logging
import duckdb
import pandas as pd
from pathlib import Path
from typing import Dict, Any

from config.ui_labels import UI_SPATIAL as UI

logger = logging.getLogger(__name__)

pd.set_option('display.max_columns', None)
pd.set_option('display.width', 2000)

def generate_txt_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> Path:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    output_file = audit_dir / f"{run_name}_spatial.txt"

    step3_files = sorted(step_dirs["step_3"].glob("feature_store_*.parquet")) if step_dirs["step_3"].exists() else []
    step4_files = sorted(step_dirs["step_4"].glob("isochrones_*.parquet")) if step_dirs["step_4"].exists() else []
    step5_files = sorted(step_dirs["step_5"].glob("metrics_*.parquet")) if step_dirs["step_5"].exists() else []
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL SPATIAL ANALYTICS REPORT ===\n")
        f.write(f"RUN: {run_name}\n")
        f.write(f"FEATURE STORE FILES: {len(step3_files)}\n")
        f.write(f"COVERAGE MATRIX FILES: {len(step4_files)}\n")
        f.write(f"METRICS FILES: {len(step5_files)}\n\n")

        for filepath in step3_files + step4_files + step5_files:
            f.write("=" * 80 + "\n" + f"📁 FILE: {filepath.relative_to(base_dir)}\n" + "=" * 80 + "\n")
            try:
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath.as_posix()}');").df()
                f.write(summary_df[['column_name', 'column_type']].to_string(index=False) + "\n\n")
            except Exception as e:
                logger.error(f"Error reading file {filepath.name} for TXT audit: {e}")
                raise e

    return output_file

def audit_step_3(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] Spatial Analytics execution referencing strictly REG-H3-SCH-02 (Node Schema).
    Computes Anti-Explosion deduplication metrics natively on vectorized arrays.
    """
    results: Dict[str, Any] = {}
    step3_dir = step_dirs["step_3"]
    
    if not step3_dir.exists(): return results

    for filepath in step3_dir.glob("feature_store_*.parquet"):
        str_path = filepath.as_posix()
        try:
            counts = conn.execute(f"SELECT COUNT(h3_index) FROM read_parquet('{str_path}')").fetchone()
            total_cells = counts[0] if counts else 0
            
            # Massive Vectorized Aggregation across all 9 Feature Store arrays (v0.51: Transit Included)
            metrics = conn.execute(f"""
                SELECT 
                    (SELECT SUM(len(places_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(places_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(buildings_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(buildings_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transportation_segment_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transportation_segment_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transportation_connector_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transportation_connector_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(addresses_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(addresses_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(infrastructure_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(infrastructure_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(water_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(water_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transit_stops_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transit_stops_ids) AS e FROM read_parquet('{str_path}'))),
                    (SELECT SUM(len(transit_routes_ids)) FROM read_parquet('{str_path}')),
                    (SELECT COUNT(DISTINCT e) FROM (SELECT unnest(transit_routes_ids) AS e FROM read_parquet('{str_path}')))
            """).fetchone()
            
            if not metrics: continue
            
            # Safely unpack the tuple (Replacing Nones with 0s)
            vals = [m or 0 for m in metrics]
            t_p, u_p, t_b, u_b, t_s, u_s, t_c, u_c, t_a, u_a, t_i, u_i, t_w, u_w, t_ts, u_ts, t_tr, u_tr = vals
            
            # Calculate explosion factors for each theme safely
            factors = [
                (t_p / u_p) if u_p > 0 else 0.0,
                (t_b / u_b) if u_b > 0 else 0.0,
                (t_s / u_s) if u_s > 0 else 0.0,
                (t_c / u_c) if u_c > 0 else 0.0,
                (t_a / u_a) if u_a > 0 else 0.0,
                (t_i / u_i) if u_i > 0 else 0.0,
                (t_w / u_w) if u_w > 0 else 0.0,
                (t_ts / u_ts) if u_ts > 0 else 0.0,
                (t_tr / u_tr) if u_tr > 0 else 0.0
            ]
            global_explosion = max(factors) if factors else 0.0
            total_uniques = sum([u_p, u_b, u_s, u_c, u_a, u_i, u_w, u_ts, u_tr])

            # Prepare breakdown payload for Jinja2 Badges
            breakdown = [
                {"label": "Addresses", "count": u_a, "color": "#fbbf24"},
                {"label": "Places", "count": u_p, "color": "#60a5fa"},
                {"label": "Buildings", "count": u_b, "color": "#f472b6"},
                {"label": "Roads", "count": u_s, "color": "#9ca3af"},
                {"label": "Connectors", "count": u_c, "color": "#34d399"},
                {"label": "Infra", "count": u_i, "color": "#a855f7"},
                {"label": "Water", "count": u_w, "color": "#38bdf8"},
                {"label": "Transit Stops", "count": u_ts, "color": "#facc15"},
                {"label": "Transit Routes", "count": u_tr, "color": "#818cf8"}
            ]

            # Dynamic identification of Hotspots computing directly on native BIGINT formatting to hex string
            hotspots = conn.execute(f"""
                SELECT printf('%x', h3_index) AS h3_index_hex, 
                       (len(places_ids) + len(buildings_ids) + len(transportation_segment_ids) + 
                        len(transportation_connector_ids) + len(addresses_ids) + len(infrastructure_ids) + len(water_ids) +
                        len(transit_stops_ids) + len(transit_routes_ids)) as cnt 
                FROM read_parquet('{str_path}')
                WHERE h3_index IS NOT NULL
                ORDER BY cnt DESC 
                LIMIT 5
            """).fetchall()

            results[filepath.name] = {
                "total_fragments": total_cells, 
                "unique_ids": total_uniques,
                "breakdown": breakdown,
                "explosion_factor": global_explosion,
                "geom_types": ["NODE_SCHEMA_ARRAYS"], 
                "multi_compliant": True, 
                "debris_count": 0, 
                "hotspots": hotspots
            }
        except duckdb.Error as e:
            logger.error(f"Error auditing Step 3 Feature Store {filepath.name}: {e}")
            raise e
            
    return results

def audit_step_4(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] Spatial Analytics execution referencing strictly REG-H3-SCH-03 (Coverage Matrix).
    Restores true Spatial Reach (km²) calculations natively via ST_Area evaluated on geom_h3_hull (Isochrone 'Vernis').
    Aggregates first via a DISTINCT CTE to prevent artificially multiplying metrics by the flattened H3 Macro/Micro cells.
    Includes [REG-VAL-07] Topological Island Detection tracking.
    """
    results: Dict[str, Any] = {"global_yield": {"baseline_pois": 0, "routed_pois": 0, "success_rate": 0.0}, "matrix": []}
    step4_dir = step_dirs["step_4"]
    
    if not step4_dir.exists(): return results

    for filepath in step4_dir.glob("isochrones_*.parquet"):
        str_path = filepath.as_posix()
        try:
            # Dynamic introspection to prevent QA crash on legacy Parquet files missing 'is_island'
            desc_info = conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()
            columns = [str(row[0]) for row in desc_info]
            is_island_expr = "is_island" if "is_island" in columns else "FALSE AS is_island"

            rows = conn.execute(f"""
                WITH unique_origins AS (
                    SELECT DISTINCT origin_h3, costing, contour, geom_h3_hull, {is_island_expr}
                    FROM read_parquet('{str_path}')
                )
                SELECT 
                    costing, contour,
                    COUNT(*) as iso_count,
                    COUNT(DISTINCT origin_h3) as unique_origins,
                    MIN(ST_Area(geom_h3_hull))/1000000.0 as min_reach,
                    MAX(ST_Area(geom_h3_hull))/1000000.0 as max_reach,
                    AVG(ST_Area(geom_h3_hull))/1000000.0 as avg_reach,
                    APPROX_QUANTILE(ST_Area(geom_h3_hull), 0.5)/1000000.0 as med_reach,
                    STDDEV(ST_Area(geom_h3_hull))/1000000.0 as std_reach,
                    SUM(CASE WHEN ST_IsValid(geom_h3_hull) = false THEN 1 ELSE 0 END) as invalid_count,
                    SUM(CASE WHEN is_island = TRUE THEN 1 ELSE 0 END) as island_count
                FROM unique_origins
                GROUP BY costing, contour
                ORDER BY costing, contour
            """).fetchall()
            
            for r in rows:
                results["matrix"].append({
                    "costing": str(r[0]), "contour": int(r[1]), "iso_count": int(r[2]), "unique_origins": int(r[3]),
                    "min": float(r[4] or 0), "max": float(r[5] or 0), "avg": float(r[6] or 0), 
                    "med": float(r[7] or 0.0), "std": float(r[8] or 0.0), "invalid_count": int(r[9] or 0),
                    "island_count": int(r[10] or 0)
                })
        except duckdb.Error as e: 
            logger.error(f"Error auditing Step 4 Matrix {filepath.name}: {e}")
            raise e

    return results

def audit_step_5(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] Spatial Analytics for Accessibility Metrics [REG-METRICS-01].
    Evaluates Multimodal routing yields (Places + Transit).
    """
    results: Dict[str, Any] = {"metrics": []}
    step5_dir = step_dirs["step_5"]
    
    if not step5_dir.exists(): return results

    for filepath in step5_dir.glob("metrics_*.parquet"):
        str_path = filepath.as_posix()
        try:
            rows = conn.execute(f"""
                SELECT 
                    costing, contour,
                    COUNT(origin_h3) as total_origins,
                    AVG(accessible_places_count) as avg_places,
                    MAX(accessible_places_count) as max_places,
                    AVG(accessible_transit_stops_count) as avg_transit,
                    MAX(accessible_transit_stops_count) as max_transit,
                    SUM(CASE WHEN accessible_places_count = 0 AND accessible_transit_stops_count = 0 THEN 1 ELSE 0 END) as zero_access
                FROM read_parquet('{str_path}')
                GROUP BY costing, contour
            """).fetchall()
            
            for r in rows:
                results["metrics"].append({
                    "file": filepath.name,
                    "costing": str(r[0]), "contour": int(r[1]),
                    "total_origins": int(r[2]),
                    "avg_places": float(r[3] or 0), "max_places": int(r[4] or 0),
                    "avg_transit": float(r[5] or 0), "max_transit": int(r[6] or 0),
                    "zero_access": int(r[7] or 0)
                })
        except duckdb.Error as e: 
            logger.error(f"Error auditing Step 5 Metrics {filepath.name}: {e}")
            raise e

    results["metrics"] = sorted(results["metrics"], key=lambda x: (x["costing"], x["contour"]))
    return results

def generate_html_dashboard(step3_data: Dict[str, Any], step4_data: Dict[str, Any], step5_data: Dict[str, Any], output_path: str, run_name: str, base_dir: Path) -> None:
    from jinja2 import Environment, FileSystemLoader
    
    env = Environment(loader=FileSystemLoader(str(base_dir / "steps" / "templates")))
    template = env.get_template("spatial_dashboard.html.j2")
    
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(template.render(
                UI=UI,
                run_name=run_name,
                step3_data=step3_data,
                step4_data=step4_data,
                step5_data=step5_data
            ))
        logger.info(f"✅ Generated Spatial & Accessibility Dashboard at: {output_path}")
    except IOError as e:
        logger.error(f"❌ Error writing Spatial HTML output: {e}")
        raise e

def run_spatial_analytics_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> None:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    txt_path = generate_txt_audit(run_name, base_dir, conn, step_dirs)
    logger.info(f"✅ TXT Spatial Audit successfully generated at: {txt_path}")
    
    step3_data = audit_step_3(run_name, base_dir, conn, step_dirs)
    step4_data = audit_step_4(run_name, base_dir, conn, step_dirs)
    step5_data = audit_step_5(run_name, base_dir, conn, step_dirs)
    
    generate_html_dashboard(step3_data, step4_data, step5_data, str(audit_dir / f"spatial_audit_analytics_{run_name}.html"), run_name, base_dir)