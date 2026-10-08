# steps/step_99_spatial.py
# VERSION ID: 12

import logging
import yaml
from pathlib import Path
from typing import Dict, Any

from config.ui_labels import UI_SPATIAL as UI

logger = logging.getLogger(__name__)

def load_spatial_audit_yaml(role_dirs: Dict[str, Path], role: str) -> Dict[str, Any]:
    """
    [UI-PORTAL-01] Loads the pre-computed YAML audits from role-mapped directories.
    Completely decouples the QA rendering from DuckDB querying to eliminate memory bloat.
    """
    if role not in role_dirs or not role_dirs[role].exists():
        return {}
        
    role_dir = role_dirs[role]
    alias_name = role_dir.name
    yaml_path = role_dir / f"audit_{alias_name}.yaml"
    
    if not yaml_path.exists():
        return {}
        
    with open(yaml_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
        
    return data if data else {}

def generate_html_dashboard(step3_data: Dict[str, Any], step4_data: Dict[str, Any], step5_data: Dict[str, Any], output_path: str, run_name: str, base_dir: Path) -> None:
    from jinja2 import Environment, FileSystemLoader
    
    env = Environment(loader=FileSystemLoader(str(base_dir / "steps" / "templates")))
    template = env.get_template("spatial_dashboard.html.j2")
    
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(template.render(
                UI=UI,
                run_name=run_name,
                step3_data=step3_data,
                step4_data=step4_data,
                step5_data=step5_data
            ))
        logger.info(f"   ✅ Generated Spatial & Accessibility Dashboard at: {output_path}")
    except IOError as e:
        logger.error(f"❌ Error writing Spatial HTML output: {e}")
        raise e

def run_spatial_analytics_audit(run_name: str, base_dir: Path, role_dirs: Dict[str, Path], out_dir: Path) -> None:
    """
    Primary execution endpoint for Spatial Audit HTML generation [TOOL-AUDIT-05].
    Fully decoupled from DuckDB, acting as a pure MVC Controller reading YAMLs.
    """
    logger.info("   🗺️  Rendering Spatial Analytics Dashboard (Data-Driven)...")
    
    step3_data = load_spatial_audit_yaml(role_dirs, "spatial_feature_store")
    step4_data = load_spatial_audit_yaml(role_dirs, "coverage_matrix")
    step5_data = load_spatial_audit_yaml(role_dirs, "accessibility_metrics")
    
    if not step3_data and not step4_data and not step5_data:
        logger.warning("⚠ Warning: No valid Spatial YAML audits found for the HTML Dashboard.")
    else:
        out_path = out_dir / f"spatial_audit_analytics_{run_name}.html"
        generate_html_dashboard(step3_data, step4_data, step5_data, str(out_path), run_name, base_dir)