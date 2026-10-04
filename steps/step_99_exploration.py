# steps/step_99_exploration.py
# VERSION ID: 04
import duckdb
import pandas as pd
from pathlib import Path
import logging
from jinja2 import Environment, FileSystemLoader
from typing import Dict

logger = logging.getLogger(__name__)

def run_exploration_audit(run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> None:
    """
    [TOOL-AUDIT-06] Runs targeted data exploration SQL queries dynamically
    based on the filtered Step 2 GeoParquet datasets.
    """
    logger.info("   🚀 Running Data Exploration (SQL Results) [TOOL-AUDIT-06]...")
    
    run_dir = base_dir / "data" / "runs" / run_name
    step2_dir = step_dirs['step_2']
    audit_dir = run_dir / "step_99"
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    out_html_path = audit_dir / f"semantic_audit_exploration_{run_name}.html"
    
    # Query 1: POI Business Directory
    poi_html = "<p>No places data found in Step 2.</p>"
    poi_file_name = "places_place_*.parquet"
    poi_files = list(step2_dir.glob("places_place_*.parquet")) if step2_dir.exists() else []
    
    if poi_files:
        poi_file_name = poi_files[0].name
        try:
            sql_template_poi = Path("steps/sql/step99_exploration_poi.sql").read_text(encoding="utf-8")
            query_poi = sql_template_poi.format(poi_file_path=poi_files[0].as_posix())
            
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
    net_file_name = "transportation_segment_*.parquet"
    net_files = list(step2_dir.glob("transportation_segment_*.parquet")) if step2_dir.exists() else []
    
    if net_files:
        net_file_name = net_files[0].name
        try:
            sql_template_net = Path("steps/sql/step99_exploration_net.sql").read_text(encoding="utf-8")
            query_net = sql_template_net.format(net_file_path=net_files[0].as_posix())
            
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
            net_html=net_html,
            poi_file_name=poi_file_name,
            net_file_name=net_file_name
        )
        
        with open(out_html_path, "w", encoding="utf-8") as f:
            f.write(html_content)
            
        logger.info(f"✅ Generated SQL Exploration Dashboard HTML at: {out_html_path}")
    except Exception as e:
        logger.error(f"[GLOBAL-ARC-27] Error generating exploration HTML: {e}")
        raise e