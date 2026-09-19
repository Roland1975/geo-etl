#!/usr/bin/env python3
# FILE: tools/audit_spatial_analytics.py
# VERSION ID: P4L9X

"""
Tool: Spatial Analytics & Routing Auditor
Path: tools/audit_spatial_analytics.py
Description: Natively queries engineered GeoParquet files (Steps 3 & 4) using DuckDB to generate:
             1. A txt spatial report.
             2. An HTML Dashboard focusing on Spatial Fragmentation (1-N) and Routing Yields.
             
Algorithm steps:
    [STEP 1] Setup & Initialization: Initialize DuckDB, load spatial extension.
    [STEP 2] Audit Step 3 (Spatial Clipping):
        - Compute the Fragmentation Rate (Explosion Factor) comparing unique IDs vs output rows.
        - Identify H3 Hotspots (cells containing the most fragments).
        - Validate strict topological contracts (MULTI* compliance) and micro-debris detection.
        - [GLOBAL-ARC-13] Dynamically hydrate BLOB geometries using ST_GeomFromWKB if needed.
    [STEP 3] Audit Step 4 (Valhalla Isochrones):
        - Calculate Routing Yield by comparing successfully routed POIs against the Step 2 baseline.
        - Generate a Coverage Matrix (Costing x Contour).
        - Compute the Spatial Reach stats (Min, Max, Avg, Median, Std in km²) to validate isochrone expansion logic.
        - Perform ST_IsValid checks on routing polygons.
        - [GLOBAL-ARC-13] Dynamically hydrate BLOB geometries using ST_GeomFromWKB if needed.
    [STEP 4] HTML Dashboard Generation: Assemble the Pico CSS report mapping all spatial metrics and methodology concepts.
    [STEP 5] Export: Save TXT and HTML to data/audit/<run_name>/.

Usage:
    docker exec -it geo-etl python tools/audit_spatial_analytics.py <run_name>
"""

import sys
import os
import duckdb
import pandas as pd
from pathlib import Path

pd.set_option('display.max_columns', None)
pd.set_option('display.width', 2000)

UI = {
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
    audit_dir = base_dir / "data" / "audit" / run_name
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
                summary_df = conn.sql(f"SUMMARIZE SELECT * FROM read_parquet('{filepath}');").df()
                f.write(summary_df[['column_name', 'column_type']].to_string(index=False) + "\n\n")
            except Exception as e:
                f.write(f"Error reading file: {str(e)}\n\n")

    return output_file

def audit_step_3(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> dict:
    results = {}
    step3_dir = base_dir / "data" / "runs" / run_name / "step_3"
    
    if not step3_dir.exists(): return results

    for filepath in step3_dir.glob("*.parquet"):
        str_path = str(filepath).replace('\\', '/')
        try:
            geom_expr = "clipped_geom"
            try: conn.execute(f"SELECT ST_GeometryType(clipped_geom) FROM read_parquet('{str_path}') LIMIT 1")
            except duckdb.Error: geom_expr = "ST_GeomFromWKB(clipped_geom)"

            counts = conn.execute(f"SELECT COUNT(*), COUNT(DISTINCT id) FROM read_parquet('{str_path}')").fetchone()
            total_fragments, unique_ids = counts[0], counts[1]
            explosion_factor = (total_fragments / unique_ids) if unique_ids > 0 else 0.0

            geom_types = conn.execute(f"SELECT DISTINCT ST_GeometryType({geom_expr}) FROM read_parquet('{str_path}')").fetchall()
            types_list = [t[0].upper() for t in geom_types if t[0]]
            is_multi_compliant = all(t.startswith('MULTI') for t in types_list) if types_list else True
            
            debris_count = 0
            if any('POLYGON' in t for t in types_list):
                debris_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}') WHERE ST_Area({geom_expr}) < 1.0").fetchone()[0]
            elif any('LINE' in t for t in types_list):
                debris_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}') WHERE ST_Length({geom_expr}) < 0.1").fetchone()[0]

            hotspots = conn.execute(f"SELECT CAST(h3_index AS VARCHAR) as h3_str, COUNT(*) as cnt FROM read_parquet('{str_path}') GROUP BY h3_str ORDER BY cnt DESC LIMIT 5").fetchall()

            results[filepath.name] = {
                "total_fragments": total_fragments, "unique_ids": unique_ids, "explosion_factor": explosion_factor,
                "geom_types": types_list, "multi_compliant": is_multi_compliant, "debris_count": debris_count, "hotspots": hotspots
            }
        except duckdb.Error as e:
            print(f"Error auditing Step 3 file {filepath.name}: {e}")
            
    return results

def audit_step_4(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> dict:
    results = {"global_yield": {"baseline_pois": 0, "routed_pois": 0, "success_rate": 0.0}, "matrix": []}
    run_dir = base_dir / "data" / "runs" / run_name
    step2_dir, step4_dir = run_dir / "step_2", run_dir / "step_4"
    
    if not step4_dir.exists(): return results

    try:
        baseline_file = list(step2_dir.glob("places_place_*.parquet"))
        if baseline_file:
            results["global_yield"]["baseline_pois"] = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str(baseline_file[0]).replace(chr(92), '/')}')").fetchone()[0]
            results["global_yield"]["routed_pois"] = conn.execute(f"SELECT COUNT(DISTINCT id) FROM read_parquet('{str(step4_dir).replace(chr(92), '/')}/*.parquet')").fetchone()[0]
            if results["global_yield"]["baseline_pois"] > 0:
                results["global_yield"]["success_rate"] = (results["global_yield"]["routed_pois"] / results["global_yield"]["baseline_pois"]) * 100.0
    except duckdb.Error: pass

    for filepath in step4_dir.glob("*.parquet"):
        str_path = str(filepath).replace('\\', '/')
        try:
            geom_expr = "isochrone_geom"
            try: conn.execute(f"SELECT ST_GeometryType(isochrone_geom) FROM read_parquet('{str_path}') LIMIT 1")
            except duckdb.Error: geom_expr = "ST_GeomFromWKB(isochrone_geom)"
                
            rows = conn.execute(f"SELECT costing, contour, COUNT(*) as iso_count, COUNT(DISTINCT id) as unique_origins, MIN(ST_Area({geom_expr}))/1000000.0 as min_reach, MAX(ST_Area({geom_expr}))/1000000.0 as max_reach, AVG(ST_Area({geom_expr}))/1000000.0 as avg_reach, APPROX_QUANTILE(ST_Area({geom_expr}), 0.5)/1000000.0 as med_reach, STDDEV(ST_Area({geom_expr}))/1000000.0 as std_reach, SUM(CASE WHEN ST_IsValid({geom_expr}) = false THEN 1 ELSE 0 END) as invalid_count FROM read_parquet('{str_path}') GROUP BY costing, contour ORDER BY costing, contour").fetchall()
            for r in rows:
                results["matrix"].append({
                    "costing": r[0], "contour": r[1], "iso_count": r[2], "unique_origins": r[3],
                    "min": r[4] or 0.0, "max": r[5] or 0.0, "avg": r[6] or 0.0, "med": r[7] or 0.0, "std": r[8] or 0.0, "invalid_count": r[9] or 0
                })
        except duckdb.Error as e: print(f"Error auditing Step 4 file {filepath.name}: {e}")

    return results

def generate_html_dashboard(step3_data: dict, step4_data: dict, output_path: str, run_name: str):
    
    concepts_html = f'''
    <section class="step-card" id="concepts">
        <h2 class="step-title">{UI["CONCEPTS_TITLE"]}</h2>
        <div class="grid">
            <div style="padding: 1rem; background: var(--pico-form-element-disabled-background-color); border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color);">
                <h5 style="color: #60a5fa; margin-bottom: 0.5rem;">{UI["CONCEPT_EXPLOSION"]}</h5>
                <p style="font-size: 0.9em; margin-bottom: 0;">{UI["CONCEPT_EXPLOSION_DEF"]}</p>
            </div>
            <div style="padding: 1rem; background: var(--pico-form-element-disabled-background-color); border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color);">
                <h5 style="color: #f87171; margin-bottom: 0.5rem;">{UI["CONCEPT_DEBRIS"]}</h5>
                <p style="font-size: 0.9em; margin-bottom: 0;">{UI["CONCEPT_DEBRIS_DEF"]}</p>
            </div>
            <div style="padding: 1rem; background: var(--pico-form-element-disabled-background-color); border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color);">
                <h5 style="color: #c084fc; margin-bottom: 0.5rem;">{UI["CONCEPT_HOTSPOTS"]}</h5>
                <p style="font-size: 0.9em; margin-bottom: 0;">{UI["CONCEPT_HOTSPOTS_DEF"]}</p>
            </div>
        </div>
    </section>
    '''

    step3_html = f'<p class="secondary"><i>{UI["NO_DATA_S3"]}</i></p>' if not step3_data else ""
    if step3_data:
        s3_rows = ""
        for filename, data in step3_data.items():
            frag_html = f'<div style="margin-bottom: 8px;"><strong>{UI["TOTAL_FRAGMENTS"]}:</strong> <span style="color: #60a5fa;">{data["total_fragments"]:,}</span><br><strong>{UI["UNIQUE_IDS"]}:</strong> <span style="color: #34d399;">{data["unique_ids"]:,}</span><br><div style="margin-top: 6px; padding: 4px 8px; background: rgba(59, 130, 246, 0.1); border-radius: 4px; border: 1px solid rgba(59, 130, 246, 0.3); display: inline-block;"><strong>{UI["EXPLOSION_FACTOR"]}:</strong> {data["explosion_factor"]:.2f} <i>{UI["FRAG_AVG"]}</i></div></div>'
            multi_badge = f'<span style="color: #34d399; font-weight: bold;">{UI["VALID_OK"]} ({" / ".join(data["geom_types"])})</span>' if data["multi_compliant"] else f'<span style="color: #f87171; font-weight: bold;">{UI["WARNING"]}! Non-Multi found</span>'
            debris_badge = f'<span style="color: #34d399;">0</span>' if data["debris_count"] == 0 else f'<span style="color: #f87171; font-weight: bold;">{data["debris_count"]:,} fragments</span>'
            topo_html = f'<div style="margin-bottom: 8px;"><strong>{UI["GEOM_CONTRACT"]}:</strong> {multi_badge}<br><div style="margin-top: 6px;"><strong>{UI["MICRO_DEBRIS"]}:</strong> {debris_badge}<br><span style="font-size: 0.8em; color: var(--pico-muted-color);">{UI["DEBRIS_DESC"]}</span></div></div>'
            hotspots_html = '<div style="font-size: 0.9em; display: flex; flex-direction: column; gap: 4px;">' + "".join([f'<div style="display: flex; justify-content: space-between; border-bottom: 1px dashed var(--pico-muted-border-color);"><code>{h}</code> <span style="color: #c084fc;">{c:,}</span></div>' for h, c in data["hotspots"]]) + '</div>'
            s3_rows += f'<tr><td style="font-family: monospace; font-size: 0.9em; vertical-align: middle;">{filename}</td><td style="vertical-align: top;">{frag_html}</td><td style="vertical-align: top;">{topo_html}</td><td style="vertical-align: top;">{hotspots_html}</td></tr>'
        step3_html = f'<div class="overflow-auto"><table class="striped"><thead><tr><th style="width: 25%;">{UI["FILE"]}</th><th style="width: 25%;">{UI["METRICS"]}</th><th style="width: 25%;">{UI["TOPOLOGY"]}</th><th style="width: 25%;">{UI["H3_HOTSPOTS"]}</th></tr></thead><tbody>{s3_rows}</tbody></table></div>'

    step4_html = f'<p class="secondary"><i>{UI["NO_DATA_S4"]}</i></p>' if not step4_data or not step4_data["matrix"] else ""
    if step4_data and step4_data["matrix"]:
        y = step4_data["global_yield"]
        yield_html = f'<div class="grid" style="margin-bottom: 2rem; gap: 1rem;"><div style="background-color: var(--pico-form-element-disabled-background-color); padding: 1.5rem; border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color); text-align: center;"><h5 style="color: var(--pico-muted-color); margin-bottom: 0.5rem;">{UI["POIS_BASELINE"]}</h5><strong style="font-size: 1.8rem; color: #60a5fa;">{y["baseline_pois"]:,}</strong></div><div style="background-color: var(--pico-form-element-disabled-background-color); padding: 1.5rem; border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color); text-align: center;"><h5 style="color: var(--pico-muted-color); margin-bottom: 0.5rem;">{UI["POIS_ROUTED"]}</h5><strong style="font-size: 1.8rem; color: #34d399;">{y["routed_pois"]:,}</strong></div><div style="background-color: var(--pico-form-element-disabled-background-color); padding: 1.5rem; border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color); text-align: center;"><h5 style="color: var(--pico-muted-color); margin-bottom: 0.5rem;">{UI["SUCCESS_RATE"]}</h5><strong style="font-size: 1.8rem; color: #f59e0b;">{y["success_rate"]:.1f}%</strong></div></div>'
        s4_rows = ""
        for r in step4_data["matrix"]:
            mc = "#3b82f6" if r["costing"] == "auto" else "#10b981" if r["costing"] == "bicycle" else "#a855f7"
            mb = f'<span style="background-color: {mc}; color: white; padding: 4px 10px; border-radius: 4px; font-weight: bold; text-transform: capitalize;">{r["costing"]}</span>'
            ib = f'<span style="color: #34d399;">0</span>' if r["invalid_count"] == 0 else f'<span style="color: #f87171; font-weight: bold;">{r["invalid_count"]:,}</span>'
            reach_html = f'<div style="font-size: 0.85em; text-align: left; font-family: monospace;"><span style="color: #fbbf24;">{UI["MIN"]}:</span> {r["min"]:.3f} | <span style="color: #fbbf24;">{UI["MAX"]}:</span> {r["max"]:.3f}<br><span style="color: #34d399;">{UI["AVG"]}:</span> {r["avg"]:.3f} | <span style="color: #34d399;">{UI["MED"]}:</span> {r["med"]:.3f}<br><span style="color: #a855f7;">{UI["STD"]}:</span> {r["std"]:.3f}</div>'
            s4_rows += f'<tr><td style="vertical-align: middle;">{mb}</td><td style="vertical-align: middle; font-weight: bold;">{r["contour"]} min</td><td style="vertical-align: middle; color: #93c5fd;">{r["iso_count"]:,}</td><td style="vertical-align: middle;">{reach_html}</td><td style="vertical-align: middle;">{ib}</td></tr>'
        step4_html = yield_html + f'<h4 style="color: var(--pico-primary); margin-top: 2rem;">{UI["MATRIX_TITLE"]}</h4><div class="overflow-auto"><table class="striped" style="text-align: center;"><thead><tr><th style="width: 15%;">{UI["COSTING"]}</th><th style="width: 15%;">{UI["CONTOUR"]}</th><th style="width: 15%;">{UI["ISO_COUNT"]}</th><th style="width: 40%; text-align: left;">{UI["REACH_STATS"]}</th><th style="width: 15%;">{UI["INVALID_GEOMS"]}</th></tr></thead><tbody>{s4_rows}</tbody></table></div>'

    html_content = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{UI["DASHBOARD_TITLE"]}</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        body {{ padding: 20px; font-size: 1.05rem; }}
        .step-card {{ background-color: var(--pico-form-element-disabled-background-color); border: 1px solid var(--pico-form-element-border-color); border-radius: var(--pico-border-radius); padding: 1.5rem 2rem; margin-bottom: 2rem; box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1); }}
        .step-title {{ color: var(--pico-primary); border-bottom: 2px solid var(--pico-primary-background); padding-bottom: 0.5rem; margin-bottom: 1.5rem; font-size: 1.5rem; }}
        table {{ font-size: 0.95rem; }}
        th, td {{ padding: 12px; }}
        ::-webkit-scrollbar {{ width: 8px; }}
        ::-webkit-scrollbar-track {{ background: var(--pico-form-element-disabled-background-color); border-radius: 4px; }}
        ::-webkit-scrollbar-thumb {{ background: #475569; border-radius: 4px; }}
        ::-webkit-scrollbar-thumb:hover {{ background: #64748b; }}
    </style>
</head>
<body class="container-fluid">
    <hgroup style="margin-bottom: 2rem;">
        <h1>{UI["DASHBOARD_TITLE"]}</h1>
        <p>{UI["RUN"]}: <code>{run_name}</code> - {UI["DASHBOARD_SUB"]}</p>
    </hgroup>
    
    <nav style="margin-bottom: 2rem; background: var(--pico-form-element-disabled-background-color); padding: 1rem; border-radius: var(--pico-border-radius); border: 1px solid var(--pico-muted-border-color);">
        <strong style="color: var(--pico-primary);">{UI["NAV_TOC"]}</strong>
        <ul style="display: flex; flex-wrap: wrap; gap: 10px; list-style: none; padding: 0; margin-top: 10px;">
            <li><a href="#concepts" style="background-color: var(--pico-primary-background); color: var(--pico-primary-inverse); padding: 4px 12px; border-radius: 4px; text-decoration: none; font-size: 0.9em; display: inline-block; font-weight: bold;">{UI["CONCEPTS_TITLE"]}</a></li>
            <li><a href="#step3" style="background-color: var(--pico-primary-background); color: var(--pico-primary-inverse); padding: 4px 12px; border-radius: 4px; text-decoration: none; font-size: 0.9em; display: inline-block; font-weight: bold;">{UI["STEP_3_TITLE"]}</a></li>
            <li><a href="#step4" style="background-color: var(--pico-primary-background); color: var(--pico-primary-inverse); padding: 4px 12px; border-radius: 4px; text-decoration: none; font-size: 0.9em; display: inline-block; font-weight: bold;">{UI["STEP_4_TITLE"]}</a></li>
        </ul>
    </nav>

    {concepts_html}

    <section class="step-card" id="step3">
        <h2 class="step-title">{UI["STEP_3_TITLE"]}</h2>
        {step3_html}
    </section>

    <section class="step-card" id="step4">
        <h2 class="step-title">{UI["STEP_4_TITLE"]}</h2>
        {step4_html}
    </section>
</body>
</html>
"""
    try:
        with open(output_path, 'w', encoding='utf-8') as f: f.write(html_content)
        print(f"✅ Generated Spatial Analytics Dashboard at: {output_path}")
    except IOError as e: print(f"❌ Error writing Spatial HTML output: {e}")

def run_spatial_analytics_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> None:
    """Entry point for automated execution via orchestrator"""
    audit_dir = base_dir / "data" / "audit" / run_name
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    txt_path = generate_txt_audit(run_name, base_dir, conn)
    print(f"✅ TXT Spatial Audit successfully generated at: {txt_path}")
    
    step3_data = audit_step_3(run_name, base_dir, conn)
    step4_data = audit_step_4(run_name, base_dir, conn)
    
    generate_html_dashboard(step3_data, step4_data, str(audit_dir / f"spatial_audit_analytics_{run_name}.html"), run_name)

def main():
    if len(sys.argv) < 2:
        print("❌ Error: Missing run_name parameter.")
        sys.exit(1)
        
    run_name = sys.argv[1]
    project_root = Path(__file__).resolve().parent.parent
    
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    
    try:
        run_spatial_analytics_audit(run_name, project_root, conn)
    finally: 
        conn.close()

if __name__ == "__main__":
    main()
