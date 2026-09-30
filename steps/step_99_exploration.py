# steps/step_99_exploration.py
# VERSION ID: EXP48
import duckdb
import pandas as pd
from pathlib import Path
import logging
from jinja2 import Environment, FileSystemLoader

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
        except duckdb.BinderException as e:
            # [GLOBAL-ARC-15] Safe Semantic Introspection
            logger.warning(f"   [GLOBAL-ARC-15] Sparse POI struct lacks queried keys: {e}")
            poi_html = "<p><em>Sparse 'misc' struct in current run lacks expected POI keys (categories, etc.). Exploration bypassed.</em></p>"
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
        except duckdb.BinderException as e:
            # [GLOBAL-ARC-15] Safe Semantic Introspection
            logger.warning(f"   [GLOBAL-ARC-15] Sparse Network struct lacks queried keys: {e}")
            net_html = "<p><em>Sparse 'misc' struct in current run lacks expected Network keys (speed_limits, road_surface, etc.). Exploration bypassed.</em></p>"
        except Exception as e:
            # [GLOBAL-ARC-27] Strict Exception Bubbling
            logger.error(f"Error executing Network exploration query: {e}")
            raise e

    # Template Rendering (Cohésion Spatiale)
    try:
        env = Environment(loader=FileSystemLoader(str(base_dir / "steps" / "templates")))
        template = env.get_template("exploration.html.j2")
        html_content = template.render(
            run_name=run_name,
            poi_html=poi_html,
            net_html=net_html
        )
        
        with open(out_html_path, "w", encoding="utf-8") as f:
            f.write(html_content)
            
        logger.info(f"✅ Generated SQL Exploration Dashboard HTML at: {out_html_path}")
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error generating exploration HTML: {e}")
        raise e