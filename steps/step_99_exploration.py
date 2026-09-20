# steps/step_99_exploration.py
# VERSION ID: EXP31
import duckdb
import pandas as pd
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

def run_exploration_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection) -> None:
    """
    [TOOL-AUDIT-06] Runs targeted data exploration SQL queries dynamically
    based on the filtered Step 2 GeoParquet datasets.
    """
    logger.info("   🚀 Running Data Exploration (SQL Results) [TOOL-AUDIT-06]...")
    
    run_dir = base_dir / "data" / "runs" / run_name
    step2_dir = run_dir / "step_2"
    audit_dir = run_dir / "step_99"
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    out_html_path = audit_dir / f"semantic_audit_exploration_{run_name}.html"
    
    # Query 1: POI Business Directory
    poi_html = "<p>No places data found in Step 2.</p>"
    poi_files = list(step2_dir.glob("places_place_*.parquet"))
    if poi_files:
        try:
            query_poi = f"""
                SELECT 
                    id, 
                    misc.categories."primary" AS primary_category,
                    try_cast(misc.confidence AS FLOAT) AS confidence,
                    misc."names"."primary" AS name,
                    misc.phones[1] AS phone,
                    misc.websites[1] AS website
                FROM read_parquet('{poi_files[0].as_posix()}')
                WHERE misc.categories."primary" IS NOT NULL
                ORDER BY confidence DESC
                LIMIT 100
            """
            df_poi = conn.execute(query_poi).df()
            poi_html = df_poi.to_html(classes="striped", index=False, na_rep="N/A")
        except Exception as e:
            # [GLOBAL-ARC-27] Strict Exception Bubbling
            logger.error(f"Error executing POI exploration query: {e}")
            raise e

    # Query 2: Network Capacity
    net_html = "<p>No transportation segment data found in Step 2.</p>"
    net_files = list(step2_dir.glob("transportation_segment_*.parquet"))
    if net_files:
        try:
            query_net = f"""
                SELECT 
                    id, 
                    misc."class" AS road_class,
                    misc."names"."primary" AS name,
                    misc.speed_limits[1].max_speed."value" AS max_speed_limit,
                    misc.road_surface[1]."value" AS surface
                FROM read_parquet('{net_files[0].as_posix()}')
                WHERE misc."class" IS NOT NULL
                LIMIT 100
            """
            df_net = conn.execute(query_net).df()
            net_html = df_net.to_html(classes="striped", index=False, na_rep="N/A")
        except Exception as e:
            # [GLOBAL-ARC-27] Strict Exception Bubbling
            logger.error(f"Error executing Network exploration query: {e}")
            raise e

    # Build Standalone HTML compatible with the portal's PicoCSS framework
    html_content = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Data Exploration Results</title>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
    <style>
        body {{ padding: 20px; font-size: 0.95rem; }}
        h1, h2 {{ color: var(--pico-primary); }}
        .sql-snippet {{ background-color: var(--pico-form-element-disabled-background-color); padding: 1rem; border-radius: 8px; font-family: monospace; font-size: 0.85em; white-space: pre-wrap; margin-bottom: 1rem; border: 1px solid var(--pico-muted-border-color);}}
        table {{ font-size: 0.85em; width: 100%; }}
        th, td {{ padding: 8px 12px; }}
    </style>
</head>
<body class="container-fluid">
    <hgroup style="margin-bottom: 2rem;">
        <h1>Data Exploration & SQL Snippets</h1>
        <p>Run: <code>{run_name}</code> - Real-time querying of Step 2 GeoParquet structures.</p>
    </hgroup>
    
    <section style="margin-bottom: 3rem;">
        <h2>1. POI Business Directory (places.place)</h2>
        <p>Extracting core business information focusing strictly on <code>categories.primary</code> (ignoring alternates) and ordering by confidence.</p>
        <div class="sql-snippet">SELECT 
    id, 
    misc.categories."primary" AS primary_category, 
    try_cast(misc.confidence AS FLOAT) AS confidence, 
    misc."names"."primary" AS name, 
    misc.phones[1] AS phone, 
    misc.websites[1] AS website 
FROM read_parquet('step_2/places_place_*.parquet')
WHERE misc.categories."primary" IS NOT NULL
ORDER BY confidence DESC 
LIMIT 100;</div>
        <div class="overflow-auto" style="border: 1px solid var(--pico-muted-border-color); border-radius: 8px;">
            {poi_html}
        </div>
    </section>

    <section style="margin-bottom: 3rem;">
        <h2>2. Network Capacity (transportation.segment)</h2>
        <p>Extracting segment topology focusing on <code>class</code>, maximum speed limits, and dominant surface materials.</p>
        <div class="sql-snippet">SELECT 
    id, 
    misc."class" AS road_class, 
    misc."names"."primary" AS name, 
    misc.speed_limits[1].max_speed."value" AS max_speed_limit, 
    misc.road_surface[1]."value" AS surface 
FROM read_parquet('step_2/transportation_segment_*.parquet')
WHERE misc."class" IS NOT NULL
LIMIT 100;</div>
        <div class="overflow-auto" style="border: 1px solid var(--pico-muted-border-color); border-radius: 8px;">
            {net_html}
        </div>
    </section>
</body>
</html>
"""
    
    with open(out_html_path, "w", encoding="utf-8") as f:
        f.write(html_content)
        
    logger.info(f"✅ Generated SQL Exploration Dashboard HTML at: {out_html_path}")