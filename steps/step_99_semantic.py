# steps/step_99_semantic.py
# VERSION ID: 11

import yaml
import logging
import ast
import configparser
from pathlib import Path
from typing import Dict, Any, List

from core.parquet_contracts import ParquetContractValidator
from steps.utils_semantic_render import (
    generate_step_html,
    generate_compare_html
)

logger = logging.getLogger(__name__)

def get_dynamic_filter_mappings() -> Dict[str, str]:
    """
    [REG-DL-01] Dynamically extracts 'filter_in' rules from the SSOT YAML.
    Replaces hardcoded logic for absolute Data-Driven QA rendering.
    """
    ssot_data = ParquetContractValidator._load_yaml()
    mappings: Dict[str, str] = {}
    for contract in ssot_data.get("contracts", []):
        if contract.get("step", "").startswith("Step 0"):
            theme = contract.get("theme")
            ctype = contract.get("type")
            filter_in = contract.get("filter_in")
            if theme and ctype and filter_in:
                theme_type_key = f"{theme}_{ctype}"
                mappings[theme_type_key] = filter_in.replace("misc.", "") if filter_in.startswith("misc.") else filter_in
    return mappings

def get_ini_filters(run_dir: Path) -> Dict[str, List[str]]:
    """
    Extracts explicit category filters used during the Run from the frozen settings.
    """
    filters: Dict[str, List[str]] = {}
    config_path = run_dir / "settings.ini"
    if not config_path.exists(): 
        return filters
        
    parser = configparser.ConfigParser()
    parser.read(config_path, encoding='utf-8')
    if parser.has_section('step_2'):
        for key, value in parser.items('step_2'):
            if key.endswith('_categories'):
                schema_key = key.replace('_categories', '')
                try:
                    parsed_list = ast.literal_eval(value)
                    if isinstance(parsed_list, list):
                        filters[schema_key] = [str(x).strip().strip("'").strip('"') for x in parsed_list]
                except Exception: 
                    pass
    return filters

def load_and_prune_semantic_audits(run_dir: Path, filter_mappings: Dict[str, str], step_dirs: Dict[str, Path]) -> Dict[str, Any]:
    """
    [UI-PORTAL-01] Loads the pre-computed YAML audits from encapsulated step directories and applies MVC Pruning.
    Completely decouples the QA rendering from DuckDB querying to eliminate memory bloat.
    """
    schemas_data: Dict[str, Any] = {}
    
    for step_id in ["0", "1", "2"]:
        step_key = f"step_{step_id}"
        if step_key not in step_dirs or not step_dirs[step_key].exists():
            continue
            
        yaml_path = step_dirs[step_key] / f"audit_step_{step_id}.yaml"
        if not yaml_path.exists():
            continue
            
        with open(yaml_path, 'r', encoding='utf-8') as f:
            step_data = yaml.safe_load(f)
            
        if not step_data:
            continue
            
        for schema_key, data in step_data.items():
            step = data.get("step")
            
            # [UI-PORTAL-01] MVC Pruning Logic (Restricted View for Step 2)
            if step == 'step_2':
                target_filter = filter_mappings.get(schema_key, "")
                
                ui_to_internal = {
                    "categories.primary": "cat_primary",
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
                    data["distributions"] = {k: v for k, v in data["distributions"].items() if k in ["theme", "type", internal_target]}

            # Re-inject the step prefix for the flat aggregated dictionary so schemas don't overwrite each other across steps
            aggregate_key = f"{step}_{schema_key}"
            schemas_data[aggregate_key] = data
            
    return schemas_data

def run_semantic_matrix_audit(run_name: str, base_dir: Path, step_dirs: Dict[str, Path]) -> None:
    """
    Primary execution endpoint for the Semantic Audit HTML generation [TOOL-AUDIT-02].
    Fully decoupled from DuckDB, acting as a pure MVC Controller reading YAMLs.
    """
    logger.info("   🎨 Rendering Semantic Matrix Dashboards (Data-Driven)...")
    
    run_dir = base_dir / "data" / "runs" / run_name
    html_out_dir = run_dir / "step_99"
    html_out_dir.mkdir(parents=True, exist_ok=True)
    
    ini_filters = get_ini_filters(run_dir)
    filter_mappings = get_dynamic_filter_mappings()
    
    schemas_data = load_and_prune_semantic_audits(run_dir, filter_mappings, step_dirs)
    
    if not schemas_data: 
        logger.warning("⚠ Warning: No valid Step 0/1/2 YAML audits found for the HTML Matrix.")
    else:
        for target_step in ['step_0', 'step_1', 'step_2']:
            out_path = html_out_dir / f"semantic_audit_{target_step}_{run_name}.html"
            generate_step_html(target_step, schemas_data, str(out_path), run_name, base_dir, filter_mappings)
            
        comp_path = html_out_dir / f"semantic_audit_compare_{run_name}.html"
        generate_compare_html(schemas_data, str(comp_path), run_name, ini_filters, base_dir, filter_mappings)