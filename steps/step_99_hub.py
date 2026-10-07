# steps/step_99_hub.py
# VERSION ID: 05
import logging
import duckdb
import json
from pathlib import Path
from typing import Dict, Any
from jinja2 import Environment, FileSystemLoader

from core.logic_step_99_hub import QAHubExtractor

logger = logging.getLogger(__name__)

def run_qa_hub(config: Dict[str, Any], run_name: str, base_dir: Path, conn: duckdb.DuckDBPyConnection, step_dirs: Dict[str, Path]) -> None:
    """
    [UI-PORTAL-02] Orchestrates the extraction and Jinja2 rendering of the QA Hub & Spoke.
    Strictly restricted to a Limit-5 sample on the 'pedestrian' 15m profile for this initial iteration.
    [GLOBAL-ARC-27] Enforces strict Fail-Fast if the required Parquet files are missing.
    """
    logger.info("   🎯 Triggering Accessibility QA Hub & Spoke [UI-PORTAL-02]...")
    
    run_dir = base_dir / "data" / "runs" / run_name
    try:
        toi_name = str(config["global.toi_name"])
    except KeyError:
        toi_name = "default"
    
    # [UI-PORTAL-02] Hardcoded constraints acting as the MVP validation scope
    costing = "pedestrian"
    contour = 15
    limit = 5
    
    try:
        extractor = QAHubExtractor(conn)
        context = extractor.extract_hub_context(run_dir, step_dirs, toi_name, costing=costing, contour=contour, limit=limit)
        
        # [GLOBAL-ARC-27] Strict Fail-Fast Enforcement
        if "error" in context:
            error_msg = f"[GLOBAL-ARC-27] QA Hub generation aborted: {context['error']} (Required {costing}_{contour}m profile missing)."
            logger.error(f"   ❌ {error_msg}")
            raise FileNotFoundError(error_msg)
            
        out_dir = run_dir / "step_99"
        out_dir.mkdir(parents=True, exist_ok=True)
        
        env = Environment(loader=FileSystemLoader(str(base_dir / "steps" / "templates")))
        
        # 1. Render Central Hub Dashboard
        hub_tpl = env.get_template("qa_hub_index.html.j2")
        hub_html = hub_tpl.render(**context)
        with open(out_dir / "qa_hub_index.html", "w", encoding="utf-8") as f:
            f.write(hub_html)
            
        # 2. Render Individual Spoke Details
        spoke_tpl = env.get_template("qa_spoke_detail.html.j2")
        for origin in context["origins"]:
            spoke_html = spoke_tpl.render(
                run_id=context["run_id"],
                costing=context["costing"],
                contour=context["contour"],
                origin=origin
            )
            spoke_filename = f"qa_spoke_{origin['origin_h3_str']}.html"
            with open(out_dir / spoke_filename, "w", encoding="utf-8") as f:
                f.write(spoke_html)
                
        logger.info(f"   ✅ QA Hub generated successfully with \033[1;92m{len(context['origins'])}\033[0m individual Spoke details.")
        
    except Exception as e:
        logger.error(f"Critical failure during QA Hub generation: {str(e)}")
        # [GLOBAL-ARC-27] Strict Exception Bubbling
        raise e