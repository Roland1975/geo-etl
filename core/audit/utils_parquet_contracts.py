# core/audit/utils_parquet_contracts.py
# VERSION ID: 02

import re
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml


def normalize_executor_id(exec_name: str) -> str:
    return re.sub(r"^exec_\d+_", "exec_", exec_name.strip())


def load_ssot_contracts_yaml(contracts_dir: Path = Path("config/contracts")) -> Dict[str, Any]:
    """
    [GLOBAL-ARC-30], [GLOBAL-ARC-31] & [TOOL-STATS-01] Loads and consolidates all fractal YAML
    contract definitions and indexes declarative olap_contract blocks by stage_id.
    """
    if not contracts_dir.exists():
        raise FileNotFoundError(f"[GLOBAL-ARC-30] SSOT Contracts directory missing: {contracts_dir}")
    yaml_files = sorted(contracts_dir.rglob("*.yaml"))
    if not yaml_files:
        raise FileNotFoundError(f"[GLOBAL-ARC-30] No SSOT Contract YAMLs found in: {contracts_dir}")

    consolidated: Dict[str, Any] = {"contracts": [], "olap_contracts": {}}
    for yf in yaml_files:
        with open(yf, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not data:
            continue
        if "document" in data and "document" not in consolidated:
            consolidated["document"] = data["document"].copy()
            consolidated["document"]["title"] = "GeoParquet Data Contracts (SSOT)"
        if "contracts" in data and isinstance(data["contracts"], list):
            consolidated["contracts"].extend(data["contracts"])
            for c in data["contracts"]:
                if isinstance(c, dict) and isinstance(c.get("olap_contract"), dict):
                    oc = c["olap_contract"]
                    stg_id = str(oc.get("stage_id", "")).strip()
                    if stg_id and stg_id not in consolidated["olap_contracts"]:
                        consolidated["olap_contracts"][stg_id] = {
                            "file_pattern": c.get("file_pattern", f"*{stg_id}/*.parquet"),
                            "olap_contract": oc,
                        }
    return consolidated

def resolve_contract_columns(
    data: Dict[str, Any],
    executor_name: str,
    theme: Optional[str] = None,
    feature_type: Optional[str] = None
) -> Dict[str, str]:
    def _find(exec_name: str, t: Optional[str] = None, ft: Optional[str] = None) -> Optional[Dict[str, Any]]:
        target_exec = normalize_executor_id(exec_name)
        for c in data.get("contracts", []):
            c_exec = normalize_executor_id(str(c.get("executor", "")))
            if (c_exec.startswith(target_exec) or c.get("contract_id", "") == exec_name) and (
                not t or c.get("theme") in [t, "ALL_ACTIVE_THEMES", None]
            ) and (not ft or c.get("type") in [ft, None]):
                return c
        return None

    contract = _find(executor_name, theme, feature_type)
    if not contract:
        raise ValueError(
            f"[GLOBAL-ARC-30] Missing SSOT contract for executor '{executor_name}' (Theme: {theme}, Type: {feature_type})"
        )
    columns = {col["name"]: col["type"] for col in contract.get("columns", []) if "name" in col and "type" in col}
    parent_exec = contract.get("inherits_from")
    if parent_exec:
        parent_contract = _find(str(parent_exec), theme, feature_type)
        for col in (parent_contract.get("columns", []) if parent_contract else []):
            if "name" in col and "type" in col and col["name"] not in columns:
                columns[col["name"]] = col["type"]
        for col in contract.get("added_columns", []):
            if "name" in col and "type" in col:
                columns[col["name"]] = col["type"]
    return columns


def expand_h3_contract_columns(base_contract: Dict[str, str], resolutions: List[int]) -> Dict[str, str]:
    contract: Dict[str, str] = {}
    for col_name, col_type in base_contract.items():
        if col_name == "h3_resX":
            for res in resolutions:
                contract[f"h3_res{res}"] = col_type
        elif not col_name.endswith("_str"):
            contract[col_name] = col_type
    return contract


def resolve_accessibility_flag_columns(config: Optional[Dict[str, Any]] = None) -> List[str]:
    from config.settings import CONFIG
    cfg = config if config is not None else CONFIG
    raw_targets = cfg["build_context_store_res10.accessibility_targets"]
    raw_profiles = cfg["global.routing_profiles"]
    if not isinstance(raw_targets, list) or not isinstance(raw_profiles, list):
        raise TypeError("[GLOBAL-ARC-25] 'accessibility_targets' and 'routing_profiles' must be lists.")
    cols = [
        f"is_{str(t)}_{int(p['contour'])}_{str(p['mode'])}"
        for t in raw_targets for p in raw_profiles if isinstance(p, dict) and "mode" in p and "contour" in p
    ]
    return list(dict.fromkeys(cols))