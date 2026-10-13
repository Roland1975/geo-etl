# steps/qa_40_portal.py
# VERSION ID: 25

import datetime
import logging
from pathlib import Path
from typing import Dict, Any, List
from jinja2 import Environment, FileSystemLoader

from steps.utils_portal_geojson import _extract_sample_geojson

logger = logging.getLogger(__name__)


def generate_qa_portal(
    config: Dict[str, Any],
    run_name: str,
    base_dir: Path,
    role_dirs: Dict[str, Path],
    out_dir: Path
) -> None:
    """
    [UI-PORTAL-01] Generates the static Jinja2 portal for the QA step.
    Scans the local out_dir for HTML dashboards, and scans the role_dirs deduplicated paths for raw TXT audits.
    [GLOBAL-ARC-47] Passes role_dirs to _extract_sample_geojson to resolve decoupled Alias 25/26/27 directories.
    """
    matrix_dir = role_dirs.get('coverage_matrix', out_dir)

    semantic_reports: List[Dict[str, str]] = []
    spatial_reports: List[Dict[str, str]] = []
    system_logs: List[Dict[str, str]] = []

    # 1. Scan generated HTML Dashboards
    for filepath in out_dir.iterdir():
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
                if "semantic_mapping" in fname:
                    title = "Semantic Mapping (WGS84) Matrix"
                elif "spatial_indexing" in fname:
                    title = "Spatial Indexing (H3) Matrix"
                elif "semantic_filtering" in fname:
                    title = "Semantic Filtering Matrix"
                elif "compare" in fname:
                    title = "Global Comparison Dashboard"
                elif "exploration" in fname:
                    title = "Data Exploration Results (SQL Snippets)"

                semantic_reports.append({
                    "title": title,
                    "description": (
                        f"Audit matrix detailing metadata presence for {fname}."
                        if "exploration" not in fname
                        else "Exploratory SQL queries focusing on primary categories and road capacities."
                    ),
                    "filename": rel_path
                })
            elif "spatial_audit_" in fname:
                spatial_reports.append({
                    "title": "Spatial & Accessibility Dashboard",
                    "description": "Fragmentation metrics, Valhalla routing yields, and Multimodal Accessibility stats.",
                    "filename": rel_path
                })

    # 2. Scan TXT Audits encapsulated in their dynamic alias directories
    seen_dirs = set()
    for role_key, role_dir in role_dirs.items():
        if not role_dir.exists() or role_dir in seen_dirs:
            continue

        seen_dirs.add(role_dir)
        for filepath in role_dir.glob("audit_*.txt"):
            fname = filepath.name
            rel_path = f"../{role_dir.name}/{fname}"
            system_logs.append({
                "title": f"Raw Text Audit: {fname}",
                "description": f"Quick CLI-friendly text summary generated natively via DuckDB ({role_dir.name}).",
                "filename": rel_path
            })

    semantic_reports.sort(key=lambda x: x["title"])
    system_logs.sort(key=lambda x: x["title"])

    try:
        sample_size_per_mode = int(config["ui_portal.sample_size"])
    except Exception:
        sample_size_per_mode = 15

    sample_geojson = _extract_sample_geojson(
        matrix_dir,
        sample_size_per_mode,
        config=config,
        role_dirs=role_dirs
    )

    context = {
        "run_id": run_name,
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "semantic_reports": semantic_reports,
        "spatial_reports": spatial_reports,
        "system_logs": system_logs,
        "sample_geojson": sample_geojson,
        "sample_size": sample_size_per_mode,
        "hub_available": (out_dir / "qa_hub_index.html").exists()
    }

    templates_dir = base_dir / "steps" / "templates"
    env = Environment(loader=FileSystemLoader(str(templates_dir)))
    template = env.get_template("portal_index.html.j2")

    output_html = template.render(context)

    output_path = out_dir / "index.html"
    try:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(output_html)
        logger.info(f"   🌐 [UI-PORTAL-01] QA Portal generated successfully at: {output_path.as_posix()}")
    except Exception as e:
        logger.error(f"Failed to generate QA Portal HTML: {e}")
        raise e