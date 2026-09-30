# steps/step_99_portal.py
# VERSION ID: PO951
import os
import datetime
from pathlib import Path
from typing import Dict, Any, List
import logging
from jinja2 import Environment, FileSystemLoader

logger = logging.getLogger(__name__)

def generate_qa_portal(run_name: str, base_dir: Path) -> None:
    """
    [UI-PORTAL-01] Generates the static Jinja2 portal for the QA step.
    Scans the local step_99 directory of the run to aggregate dashboards.
    """
    run_dir = base_dir / "data" / "runs" / run_name
    step99_dir = run_dir / "step_99"
    step4_workspaces_dir = run_dir / "step_4" / "workspaces"
    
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
            if "semantic_audit_" in fname:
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
    
    qgis_count = 0
    if step4_workspaces_dir.exists():
        qgis_count = len(list(step4_workspaces_dir.glob("*.qgs")))
        
    context = {
        "run_id": run_name,
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "semantic_reports": semantic_reports,
        "spatial_reports": spatial_reports,
        "qgis_workspaces": {"count": qgis_count},
        "system_logs": system_logs
    }
    
    # Template Rendering (Cohésion Spatiale)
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
        # [GLOBAL-ARC-27] Strict Exception Bubbling
        logger.error(f"Failed to generate QA Portal HTML: {e}")
        raise e