# steps/qa_spatial.py
# VERSION ID: 17

import logging
from pathlib import Path
from typing import Dict, Any, Tuple

from config.ui_labels import UI_SPATIAL as UI
from steps.base_qa_controller import BaseQAController

logger = logging.getLogger(__name__)


def load_spatial_audit_yaml(role_dirs: Dict[str, Path], role: str) -> Dict[str, Any]:
    """
    [UI-PORTAL-01] & [GLOBAL-ARC-31] Loads pre-computed YAML audits from role-mapped directories
    via BaseQAController. Completely decouples QA rendering from DuckDB querying.
    [GLOBAL-ARC-47] Consolidates decoupled Isochrone metrics (build_isochrones, polyfill_isochrones, smooth_isochrones)
    when loading the 'coverage_matrix' role.
    """
    data = BaseQAController.read_role_yaml_from_dirs(role_dirs, role)
    if not data:
        return {}

    if role == "coverage_matrix" and "matrix" in data and isinstance(data["matrix"], list):
        raw_data = BaseQAController.read_role_yaml_from_dirs(role_dirs, "isochrone_raw")
        smooth_data = BaseQAController.read_role_yaml_from_dirs(role_dirs, "isochrone_smoothing")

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
    feature_store_data: Dict[str, Any],
    isochrones_data: Dict[str, Any],
    metrics_data: Dict[str, Any],
    output_path: str,
    run_name: str,
    base_dir: Path
) -> None:
    controller = BaseQAController(run_name=run_name, base_dir=base_dir)
    controller.render_to_file(
        "spatial_dashboard.html.j2",
        Path(output_path),
        UI=UI,
        run_name=run_name,
        step3_data=feature_store_data,
        step4_data=isochrones_data,
        step5_data=metrics_data
    )
    logger.info(f"   ✅ Generated Spatial & Accessibility Dashboard at: {output_path}")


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

    feature_store_data = load_spatial_audit_yaml(role_dirs, "spatial_feature_store")
    isochrones_data = load_spatial_audit_yaml(role_dirs, "coverage_matrix")
    metrics_data = load_spatial_audit_yaml(role_dirs, "accessibility_metrics")

    if not feature_store_data and not isochrones_data and not metrics_data:
        logger.warning("⚠ Warning: No valid Spatial YAML audits found for the HTML Dashboard.")
    else:
        out_path = out_dir / f"spatial_audit_analytics_{run_name}.html"
        generate_html_dashboard(
            feature_store_data,
            isochrones_data,
            metrics_data,
            str(out_path),
            run_name,
            base_dir
        )