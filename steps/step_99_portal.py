# steps/step_99_portal.py
# VERSION ID: 21

import datetime
import logging
from pathlib import Path
from typing import Dict, Any, List
from jinja2 import Environment, FileSystemLoader

from steps.utils_portal_geojson import _extract_sample_geojson

logger = logging.getLogger(__name__)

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