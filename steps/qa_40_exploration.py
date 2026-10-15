# steps/qa_40_exploration.py
# VERSION ID: 07

import duckdb
from pathlib import Path
import logging
from jinja2 import Environment
from typing import Dict

from steps.base_qa_controller import BaseQAController

logger = logging.getLogger(__name__)


def run_exploration_audit(
    run_name: str,
    base_dir: Path,
    conn: duckdb.DuckDBPyConnection,
    role_dirs: Dict[str, Path],
    out_dir: Path
) -> None:
    """
    [TOOL-AUDIT-06] & [GLOBAL-ARC-31] Runs targeted data exploration SQL queries dynamically
    based on the filtered GeoParquet datasets (resolved via 'semantic_filtering' role)
    and renders the dashboard via BaseQAController.
    """
    logger.info("   🚀 Running Data Exploration (SQL Results) [TOOL-AUDIT-06]...")

    filtered_dir = role_dirs.get("semantic_filtering")
    out_html_path = out_dir / f"semantic_audit_exploration_{run_name}.html"

    # Query 1: POI Business Directory
    poi_html = "<p>No places data found in semantic filter dependency.</p>"
    poi_file_name = "places_place_*.parquet"

    if filtered_dir and filtered_dir.exists():
        poi_files = list(filtered_dir.glob("places_place_*.parquet"))
        if poi_files:
            poi_file_name = poi_files[0].name
            try:
                sql_template_poi = Path("steps/sql/exploration_poi.sql").read_text(encoding="utf-8")
                query_poi = sql_template_poi.format(poi_file_path=poi_files[0].as_posix())

                df_poi = conn.execute(query_poi).df()
                poi_html = df_poi.to_html(classes="striped", index=False, na_rep="N/A")
            except duckdb.BinderException as e:
                # [GLOBAL-ARC-15] Safe Semantic Introspection
                logger.warning(f"   [GLOBAL-ARC-15] Sparse POI struct lacks queried keys: {e}")
                poi_html = (
                    "<p><em>Sparse 'misc' struct in current run lacks expected POI keys "
                    "(categories, etc.). Exploration bypassed.</em></p>"
                )
            except Exception as e:
                # [GLOBAL-ARC-27] Strict Exception Bubbling
                logger.error(f"Error executing POI exploration query: {e}")
                raise e

    # Query 2: Network Capacity
    net_html = "<p>No transportation segment data found in semantic filter dependency.</p>"
    net_file_name = "transportation_segment_*.parquet"

    if filtered_dir and filtered_dir.exists():
        net_files = list(filtered_dir.glob("transportation_segment_*.parquet"))
        if net_files:
            net_file_name = net_files[0].name
            try:
                sql_template_net = Path("steps/sql/exploration_net.sql").read_text(encoding="utf-8")
                query_net = sql_template_net.format(net_file_path=net_files[0].as_posix())

                df_net = conn.execute(query_net).df()
                net_html = df_net.to_html(classes="striped", index=False, na_rep="N/A")
            except duckdb.BinderException as e:
                # [GLOBAL-ARC-15] Safe Semantic Introspection
                logger.warning(f"   [GLOBAL-ARC-15] Sparse Network struct lacks queried keys: {e}")
                net_html = (
                    "<p><em>Sparse 'misc' struct in current run lacks expected Network keys "
                    "(speed_limits, road_surface, etc.). Exploration bypassed.</em></p>"
                )
            except Exception as e:
                # [GLOBAL-ARC-27] Strict Exception Bubbling
                logger.error(f"Error executing Network exploration query: {e}")
                raise e

    controller = BaseQAController(
        run_name=run_name,
        base_dir=base_dir,
        role_dirs=role_dirs,
        out_dir=out_dir,
        env_cls=Environment
    )
    controller.render_to_file(
        "exploration.html.j2",
        out_html_path,
        run_name=run_name,
        poi_html=poi_html,
        net_html=net_html,
        poi_file_name=poi_file_name,
        net_file_name=net_file_name
    )
    logger.info(f"✅ Generated SQL Exploration Dashboard HTML at: {out_html_path}")