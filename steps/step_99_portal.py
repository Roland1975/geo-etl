# steps/step_99_portal.py
# VERSION ID: 22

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
    Scans the local step_99 directory of the run to aggregate dashboards, 
    and scans the encapsulated step_* directories for the raw TXT audits.
    """
    run_dir = base_dir / "data" / "runs" / run_name
    step99_dir = run_dir / "step_99"
    step4_dir = step_dirs.get('step_4', run_dir / "step_4")
    
    step99_dir.mkdir(parents=True, exist_ok=True)
    
    semantic_reports: List[Dict[str, str]] = []
    spatial_reports: List[Dict[str, str]] = []
    system_logs: List[Dict[str, str]] = []
    
    # 1. Scanner les Dashboards HTML générés dans l'Étape 99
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

    # 2. Scanner les Audits TXT encapsulés dans leurs répertoires step_X respectifs (incluant le Fallback)
    for step_key, step_dir in step_dirs.items():
        if not step_dir.exists():
            continue
            
        for filepath in step_dir.glob("audit_step_*.txt"):
            fname = filepath.name
            rel_path = f"../{step_dir.name}/{fname}"
            system_logs.append({
                "title": f"Raw Text Audit: {fname}",
                "description": f"Quick CLI-friendly text summary generated natively via DuckDB ({step_key}).",
                "filename": rel_path
            })
            
    semantic_reports.sort(key=lambda x: x["title"])
    # Tri des logs pour que l'audit 0 apparaisse avant le 1, etc.
    system_logs.sort(key=lambda x: x["title"])
        
    try:
        sample_size_per_mode = int(config.get("ui_portal.sample_size", 15))
    except Exception:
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