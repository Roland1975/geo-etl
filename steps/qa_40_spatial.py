# steps/qa_40_spatial.py
# VERSION ID: 15

import logging
import yaml
from pathlib import Path
from typing import Dict, Any, Tuple, Optional

from config.ui_labels import UI_SPATIAL as UI

logger = logging.getLogger(__name__)


def _resolve_role_audit_yaml(role_dir: Path) -> Optional[Path]:
    alias_name = role_dir.name
    candidates = [role_dir / f"audit_{alias_name}.yaml"]
    if alias_name.endswith("_stable"):
        base_alias = alias_name[:-7]
        candidates.append(role_dir / f"audit_{base_alias}.yaml")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    yaml_matches = sorted(role_dir.glob("audit_*.yaml"))
    return yaml_matches[0] if yaml_matches else None


def _read_role_yaml(role_dirs: Dict[str, Path], role: str) -> Dict[str, Any]:
    if role not in role_dirs or not role_dirs[role].exists():
        return {}
    role_dir = role_dirs[role]
    yaml_path = _resolve_role_audit_yaml(role_dir)
    if yaml_path is None:
        return {}
    with open(yaml_path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    return data if isinstance(data, dict) else {}


def load_spatial_audit_yaml(role_dirs: Dict[str, Path], role: str) -> Dict[str, Any]:
    """
    [UI-PORTAL-01] Loads the pre-computed YAML audits from role-mapped directories.
    Completely decouples the QA rendering from DuckDB querying to eliminate memory bloat.
    [GLOBAL-ARC-47] Consolidates decoupled Isochrone metrics (Alias 25 Raw, Alias 26 Flat H3, Alias 27 Smooth Hull)
    when loading the 'coverage_matrix' role.
    """
    data = _read_role_yaml(role_dirs, role)
    if not data:
        return {}

    if role == "coverage_matrix" and "matrix" in data and isinstance(data["matrix"], list):
        raw_data = _read_role_yaml(role_dirs, "isochrone_raw")
        smooth_data = _read_role_yaml(role_dirs, "isochrone_smoothing")

        raw_map: Dict[Tuple[str, int], Dict[str, Any]] = {}
        if "matrix" in raw_data and isinstance(raw_data["matrix"], list):
            for item in raw_data["matrix"]:
                if isinstance(item, dict) and "costing" in item and "contour" in item:
                    raw_map[(str(item["costing"]), int(item["contour"]))] = item

        smooth_map: Dict[Tuple[str, int], Dict[str, Any]] = {}
        if "matrix" in smooth_data and isinstance(smooth_data["matrix"], list):
            for item in smooth_data["matrix"]:
                if isinstance(item, dict) and "costing" in item and "contour" in item:
                    smooth_map[(str(item["costing"]), int(item["contour"]))] = item

        max_origins = 0
        for entry in data["matrix"]:
            if not isinstance(entry, dict) or "costing" not in entry or "contour" not in entry:
                continue
            key = (str(entry["costing"]), int(entry["contour"]))
            u_orig = int(entry.get("unique_origins", entry.get("iso_count", 0)) or 0)
            if u_orig > max_origins:
                max_origins = u_orig

            if key in raw_map:
                r_item = raw_map[key]
                entry["island_count"] = int(r_item.get("island_count", entry.get("island_count", 0)) or 0)
                entry["invalid_count"] = int(r_item.get("invalid_count", entry.get("invalid_count", 0)) or 0)

            if key in smooth_map:
                s_item = smooth_map[key]
                for stat_key in ("min", "max", "avg", "med", "std"):
                    if stat_key in s_item:
                        entry[stat_key] = float(s_item[stat_key] or 0.0)
                entry["invalid_count"] = int(s_item.get("invalid_count", entry.get("invalid_count", 0)) or 0)

        gy = data.get("global_yield")
        if isinstance(gy, dict) and int(gy.get("routed_pois", 0) or 0) == 0 and max_origins > 0:
            gy["baseline_pois"] = max_origins
            gy["routed_pois"] = max_origins
            gy["success_rate"] = 100.0

    return data


def generate_html_dashboard(
    step3_data: Dict[str, Any],
    step4_data: Dict[str, Any],
    step5_data: Dict[str, Any],
    output_path: str,
    run_name: str,
    base_dir: Path
) -> None:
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


def run_spatial_analytics_audit(
    run_name: str,
    base_dir: Path,
    role_dirs: Dict[str, Path],
    out_dir: Path
) -> None:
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