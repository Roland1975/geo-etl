# core/audit/utils_parquet_contracts.py

from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Set
import yaml

from core.utils.utils_geometry import ALLOWED_METRIC_CRS

__all__ = [
    "ALLOWED_METRIC_CRS",
    "DYNAMIC_TUPLE_PLACEHOLDERS",
    "expand_h3_contract_columns",
    "load_ssot_contracts_yaml",
    "normalize_executor_id",
    "resolve_contract_columns",
    "resolve_contract_target_crs",
    "validate_dynamic_wide_res12_columns",
    "validate_metric_crs",
]

DYNAMIC_TUPLE_PLACEHOLDERS: Set[str] = {
    "has_tuple_slug",
    "is_tuple_slug_contour_mode",
    "tuple_slug_local_count",
    "tuple_slug_contour_mode_count",
}
_DYN_BOOL_RE = re.compile(r"^(?:has_[a-z0-9_]+|is_[a-z0-9_]+_[0-9]+m_[a-z]+)$")
_DYN_COUNT_RE = re.compile(r"^[a-z0-9_]+(?:_local_count|_[0-9]+m_[a-z]+_count)$")


def normalize_executor_id(exec_name: str) -> str:
    return re.sub(r"^exec_\d+_", "exec_", exec_name.strip())


def load_ssot_contracts_yaml(contracts_dir: Path = Path("config/contracts")) -> Dict[str, Any]:
    """[GLOBAL-ARC-30] & [GLOBAL-ARC-31] Loads and consolidates all fractal YAML contract definitions."""
    if not contracts_dir.exists():
        raise FileNotFoundError(f"[GLOBAL-ARC-30] SSOT Contracts directory missing: {contracts_dir}")
    yaml_files = sorted(contracts_dir.rglob("*.yaml"))
    if not yaml_files:
        raise FileNotFoundError(f"[GLOBAL-ARC-30] No SSOT Contract YAMLs found in: {contracts_dir}")

    consolidated: Dict[str, Any] = {"contracts": []}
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
    return consolidated


def validate_metric_crs(metric_crs: str) -> str:
    """[GLOBAL-ARC-10] Validates metric_crs against the SSOT whitelist."""
    crs = str(metric_crs).strip()
    if crs not in ALLOWED_METRIC_CRS:
        raise ValueError(
            f"[GLOBAL-ARC-10] Unsupported metric_crs '{crs}'. Allowed: {sorted(ALLOWED_METRIC_CRS)}."
        )
    return crs


def resolve_contract_target_crs(contract: Dict[str, Any], metric_crs: str = "EPSG:3812") -> Optional[str]:
    """[GLOBAL-ARC-10] Resolves {metric_crs} placeholder in contract metadata.target_crs."""
    crs = validate_metric_crs(metric_crs)
    meta = contract.get("metadata")
    if not isinstance(meta, dict) or not meta.get("target_crs"):
        return None
    return str(meta["target_crs"]).replace("{metric_crs}", crs)


def resolve_contract_columns(
    data: Dict[str, Any],
    executor_name: str,
    theme: Optional[str] = None,
    feature_type: Optional[str] = None,
    metric_crs: str = "EPSG:3812",
) -> Dict[str, str]:
    crs = validate_metric_crs(metric_crs)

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
    columns = {
        col["name"]: str(col["type"]).replace("{metric_crs}", crs)
        for col in contract.get("columns", [])
        if "name" in col and "type" in col
    }
    parent_exec = contract.get("inherits_from")
    if parent_exec:
        parent_contract = _find(str(parent_exec), theme, feature_type)
        for col in (parent_contract.get("columns", []) if parent_contract else []):
            if "name" in col and "type" in col and col["name"] not in columns:
                columns[col["name"]] = str(col["type"]).replace("{metric_crs}", crs)
        for col in contract.get("added_columns", []):
            if "name" in col and "type" in col:
                columns[col["name"]] = str(col["type"]).replace("{metric_crs}", crs)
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


def validate_dynamic_wide_res12_columns(
    actual_cols: Dict[str, str],
    expected_contract: Dict[str, str],
    fname: str,
    rule_tag: str,
    raise_fn: Callable[..., None],
) -> None:
    """[GLOBAL-ARC-36] & [REG-WIDE-01] Validates dynamic tuple_slug columns on Wide Res 12 tables."""
    static_keys = set(expected_contract.keys()) - DYNAMIC_TUPLE_PLACEHOLDERS
    is_bool_mode = "has_tuple_slug" in expected_contract
    pat = _DYN_BOOL_RE if is_bool_mode else _DYN_COUNT_RE
    exp_type = "BOOLEAN" if is_bool_mode else "INTEGER"
    for col_name, act_type in actual_cols.items():
        if col_name in static_keys:
            continue
        if col_name not in DYNAMIC_TUPLE_PLACEHOLDERS and not pat.match(col_name):
            raise_fn(
                f"{rule_tag} Contract Violation: Invalid dynamic column name '{col_name}' in {fname}",
                ValueError,
            )
        if act_type.strip().upper() != exp_type:
            raise_fn(
                f"{rule_tag} Type mismatch for dynamic column '{col_name}' in {fname}. Expected {exp_type}, got {act_type}"
            )
