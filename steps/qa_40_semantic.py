# steps/qa_40_semantic.py
# VERSION ID: 16

import re
import yaml
import logging
import ast
import configparser
from pathlib import Path
from typing import Dict, Any, List, Optional

from core.parquet_contracts import ParquetContractValidator
from steps.utils_semantic_render import (
    generate_step_html,
    generate_compare_html
)

logger = logging.getLogger(__name__)


def _resolve_role_audit_yaml(role_dir: Path) -> Optional[Path]:
    """
    Resolves audit_<alias>.yaml both in current run directories (<alias>)
    and in fallback directories (<alias>_stable).
    """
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


def get_dynamic_filter_mappings() -> Dict[str, str]:
    """
    [REG-DL-01] & [REG-FLT-SEM-01] Dynamically extracts 'filter_in' rules from the SSOT YAML.
    """
    ssot_data = ParquetContractValidator._load_yaml()
    mappings: Dict[str, str] = {}
    for contract in ssot_data.get("contracts", []):
        exec_name = contract.get("executor", contract.get("step", ""))
        if exec_name.startswith("exec_05_ingest_overture_transit") or exec_name.startswith("Step 0"):
            theme = contract.get("theme")
            ctype = contract.get("type")
            filter_in = contract.get("filter_in")
            if theme and ctype and filter_in:
                theme_type_key = f"{theme}_{ctype}"
                mappings[theme_type_key] = filter_in.replace("misc.", "") if filter_in.startswith("misc.") else filter_in
    return mappings


def get_ini_filters(run_dir: Path) -> Dict[str, List[str]]:
    """
    [REG-FLT-SEM-01] Extracts explicit filter_values (or legacy _categories) used during the Run
    from the frozen settings.ini Time Capsule.
    """
    filters: Dict[str, List[str]] = {}
    config_path = run_dir / "settings.ini"
    if not config_path.exists():
        return filters

    parser = configparser.ConfigParser()
    parser.read(config_path, encoding='utf-8')

    for section in parser.sections():
        for key, value in parser.items(section):
            if key.endswith('_filter_values') or key.endswith('_categories'):
                schema_key = re.sub(r'_(filter_values|categories)$', '', key)
                try:
                    parsed_list = ast.literal_eval(value)
                    if isinstance(parsed_list, list):
                        filters[schema_key] = [str(x).strip().strip("'").strip('"') for x in parsed_list]
                except Exception:
                    pass
    return filters


def load_and_prune_semantic_audits(
    run_dir: Path,
    filter_mappings: Dict[str, str],
    role_dirs: Dict[str, Path]
) -> Dict[str, Any]:
    """
    [UI-PORTAL-01] & [TOOL-AUDIT-02] Loads the pre-computed YAML audits mapped by 'qa_role' and applies MVC Pruning.
    """
    schemas_data: Dict[str, Any] = {}
    roles_to_scan = ["semantic_mapping", "spatial_indexing", "semantic_filtering"]

    for role in roles_to_scan:
        if role not in role_dirs or not role_dirs[role].exists():
            continue

        role_dir = role_dirs[role]
        yaml_path = _resolve_role_audit_yaml(role_dir)
        if yaml_path is None:
            continue

        with open(yaml_path, 'r', encoding='utf-8') as f:
            step_data = yaml.safe_load(f)

        if not step_data:
            continue

        for schema_key, data in step_data.items():
            step_role = data.get("step")

            if step_role == 'semantic_filtering':
                target_filter = filter_mappings.get(schema_key, "")

                ui_to_internal = {
                    "categories.primary": "cat_primary",
                    "category": "cat_primary",
                    "categories.alternate": "cat_alternate",
                    "sources[].confidence": "sources_confidence"
                }
                internal_target = ui_to_internal.get(target_filter, target_filter)

                if "root_columns" in data:
                    data["root_columns"] = {k: v for k, v in data["root_columns"].items() if k == target_filter}
                if "semantic" in data:
                    data["semantic"] = {k: v for k, v in data["semantic"].items() if k == internal_target}
                if "contextual" in data:
                    data["contextual"] = {k: v for k, v in data["contextual"].items() if k == target_filter}
                if "misc_all" in data:
                    data["misc_all"] = {k: v for k, v in data["misc_all"].items() if k == target_filter}
                if "distributions" in data:
                    data["distributions"] = {
                        k: v for k, v in data["distributions"].items()
                        if k in ["theme", "type", internal_target]
                    }

            aggregate_key = f"{step_role}_{schema_key}"
            schemas_data[aggregate_key] = data

    return schemas_data


def run_semantic_matrix_audit(
    run_name: str,
    base_dir: Path,
    role_dirs: Dict[str, Path],
    out_dir: Path
) -> None:
    """
    Primary execution endpoint for Semantic Audit HTML generation [TOOL-AUDIT-02].
    Fully decoupled from DuckDB, acting as a pure MVC Controller reading YAMLs.
    """
    logger.info("   🎨 Rendering Semantic Matrix Dashboards (Data-Driven)...")

    run_dir = base_dir / "data" / "runs" / run_name
    ini_filters = get_ini_filters(run_dir)
    filter_mappings = get_dynamic_filter_mappings()

    schemas_data = load_and_prune_semantic_audits(run_dir, filter_mappings, role_dirs)

    if not schemas_data:
        logger.warning("⚠ Warning: No valid Semantic YAML audits found for the HTML Matrix.")
    else:
        for target_role in ['semantic_mapping', 'spatial_indexing', 'semantic_filtering']:
            out_path = out_dir / f"semantic_audit_{target_role}_{run_name}.html"
            generate_step_html(target_role, schemas_data, str(out_path), run_name, base_dir, filter_mappings)

        comp_path = out_dir / f"semantic_audit_compare_{run_name}.html"
        generate_compare_html(schemas_data, str(comp_path), run_name, ini_filters, base_dir, filter_mappings)