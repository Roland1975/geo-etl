# steps/step_99_spatial.py
# VERSION ID: SPA38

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

def generate_txt_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Path:
    run_dir = base_dir / "data" / "runs" / run_name
    audit_dir = run_dir / "step_99"
    output_file = audit_dir / f"{run_name}_spatial.txt"

    step3_files = sorted(run_dir.rglob("step_3/feature_store_*.parquet"))
    step4_files = sorted(run_dir.rglob("step_4/isochrones_*.parquet"))
    
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(f"=== GEO ETL SPATIAL ANALYTICS REPORT ===\n")
        f.write(f"RUN: {run_name}\n")
        f.write(f"FEATURE STORE FILES: {len(step3_files)}\n")
        f.write(f"COVERAGE MATRIX FILES: {len(step4_files)}\n\n")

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
    """
    [TOOL-AUDIT-05] Spatial Analytics execution referencing strictly REG-H3-SCH-02 (Node Schema).
    Computes Anti-Explosion deduplication metrics natively on vectorized arrays.
    """
    results: Dict[str, Any] = {}
    step3_dir = base_dir / "data" / "runs" / run_name / "step_3"
    
    if not step3_dir.exists(): return results

    for filepath in step3_dir.glob("feature_store_*.parquet"):
        str_path = filepath.as_posix()
        try:
            counts = conn.execute(f"SELECT COUNT(h3_index) FROM read_parquet('{str_path}')").fetchone()
            total_cells = counts[0] if counts else 0
            
            metrics = conn.execute(f"""
                SELECT 
                    (SELECT SUM(len(places_ids)) FROM read_parquet('{str_path}')) AS total_places_refs,
                    (SELECT COUNT(DISTINCT p) FROM (SELECT unnest(places_ids) AS p FROM read_parquet('{str_path}'))) AS unique_places,
                    (SELECT SUM(len(buildings_ids)) FROM read_parquet('{str_path}')) AS total_buildings_refs,
                    (SELECT COUNT(DISTINCT b) FROM (SELECT unnest(buildings_ids) AS b FROM read_parquet('{str_path}'))) AS unique_buildings
            """).fetchone()
            
            if not metrics: continue
            
            tot_p, uniq_p, tot_b, uniq_b = metrics[0] or 0, metrics[1] or 0, metrics[2] or 0, metrics[3] or 0
            
            explosion_factor_places = (tot_p / uniq_p) if uniq_p > 0 else 0.0
            explosion_factor_buildings = (tot_b / uniq_b) if uniq_b > 0 else 0.0

            # Dynamic identification of Hotspots utilizing the strictly defined h3_index_str
            hotspots = conn.execute(f"""
                SELECT h3_index_str, (len(places_ids) + len(buildings_ids) + len(transportation_segment_ids)) as cnt 
                FROM read_parquet('{str_path}')
                WHERE h3_index_str IS NOT NULL
                ORDER BY cnt DESC 
                LIMIT 5
            """).fetchall()

            results[filepath.name] = {
                "total_fragments": total_cells, 
                "unique_ids": uniq_p + uniq_b, 
                "explosion_factor": max(explosion_factor_places, explosion_factor_buildings),
                "geom_types": ["NODE_SCHEMA_ARRAYS"], 
                "multi_compliant": True, 
                "debris_count": 0, 
                "hotspots": hotspots
            }
        except duckdb.Error as e:
            logger.error(f"Error auditing Step 3 Feature Store {filepath.name}: {e}")
            raise e
            
    return results

def audit_step_4(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> Dict[str, Any]:
    """
    [TOOL-AUDIT-05] Spatial Analytics execution referencing strictly REG-H3-SCH-03 (Coverage Matrix).
    Restores true Spatial Reach (km²) calculations natively via ST_Area.
    """
    results: Dict[str, Any] = {"global_yield": {"baseline_pois": 0, "routed_pois": 0, "success_rate": 0.0}, "matrix": []}
    run_dir = base_dir / "data" / "runs" / run_name
    step4_dir = run_dir / "step_4"
    
    if not step4_dir.exists(): return results

    for filepath in step4_dir.glob("isochrones_*.parquet"):
        str_path = filepath.as_posix()
        try:
            # FIX: Restauration du calcul exact de la surface via isochrone_geom (EPSG:3812 = m²)
            rows = conn.execute(f"""
                SELECT 
                    costing, contour,
                    COUNT(*) as iso_count,
                    COUNT(DISTINCT origin_h3) as unique_origins,
                    MIN(ST_Area(isochrone_geom))/1000000.0 as min_reach,
                    MAX(ST_Area(isochrone_geom))/1000000.0 as max_reach,
                    AVG(ST_Area(isochrone_geom))/1000000.0 as avg_reach,
                    APPROX_QUANTILE(ST_Area(isochrone_geom), 0.5)/1000000.0 as med_reach,
                    STDDEV(ST_Area(isochrone_geom))/1000000.0 as std_reach,
                    SUM(CASE WHEN ST_IsValid(isochrone_geom) = false THEN 1 ELSE 0 END) as invalid_count
                FROM read_parquet('{str_path}')
                GROUP BY costing, contour
                ORDER BY costing, contour
            """).fetchall()
            
            for r in rows:
                results["matrix"].append({
                    "costing": str(r[0]), "contour": int(r[1]), "iso_count": int(r[2]), "unique_origins": int(r[3]),
                    "min": float(r[4] or 0), "max": float(r[5] or 0), "avg": float(r[6] or 0), 
                    "med": float(r[7] or 0.0), "std": float(r[8] or 0.0), "invalid_count": int(r[9] or 0)
                })
        except duckdb.Error as e: 
            logger.error(f"Error auditing Step 4 Matrix {filepath.name}: {e}")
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