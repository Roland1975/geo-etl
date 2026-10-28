# core/parquet_contracts.py
# VERSION ID: 34

import re
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
import duckdb
import yaml

from core.utils_contract_validator import _raise_contract_error, validate_parquet_file_contract

logger = logging.getLogger(__name__)

__all__ = ["ParquetContractValidator", "_raise_contract_error"]


class ParquetContractValidator:
    """
    [REG-H3-SCH-01] Validates GeoParquet schemas against strict architectural contracts.
    [GLOBAL-ARC-31] Supports fractal contract directories via recursive rglob('*.yaml').
    Enforces Fail-Fast [GLOBAL-ARC-27], Flat Relational Schema [GLOBAL-ARC-45], and Z-Order [GLOBAL-ARC-50].
    """
    _yaml_cache: Dict[str, Any] = {}

    @staticmethod
    def _normalize_executor_id(exec_name: str) -> str:
        norm = re.sub(r"^exec_\d+_", "exec_", exec_name.strip())
        return "exec_compute_metrics" if norm in ("exec_consolidate_metrics", "exec_assemble_metrics") else norm

    @classmethod
    def _load_yaml(cls) -> Dict[str, Any]:
        if not cls._yaml_cache:
            contracts_dir = Path("config/contracts")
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
            cls._yaml_cache = consolidated
        return cls._yaml_cache

    @classmethod
    def _get_contract(cls, executor_name: str, theme: Optional[str] = None, feature_type: Optional[str] = None) -> Dict[str, str]:
        data = cls._load_yaml()

        def _find(exec_name: str, t: Optional[str] = None, ft: Optional[str] = None) -> Optional[Dict[str, Any]]:
            target_exec = cls._normalize_executor_id(exec_name)
            for c in data.get("contracts", []):
                c_exec = cls._normalize_executor_id(str(c.get("executor", "")))
                if (c_exec.startswith(target_exec) or c.get("contract_id", "") == exec_name) and (
                    not t or c.get("theme") in [t, "ALL_ACTIVE_THEMES", None]
                ) and (not ft or c.get("type") in [ft, None]):
                    return c
            return None

        contract = _find(executor_name, theme, feature_type)
        if not contract:
            raise ValueError(f"[GLOBAL-ARC-30] Missing SSOT contract for executor '{executor_name}' (Theme: {theme}, Type: {feature_type})")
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

    @classmethod
    def _expand_h3_contract(cls, base_contract: Dict[str, str], resolutions: List[int]) -> Dict[str, str]:
        contract: Dict[str, str] = {}
        for col_name, col_type in base_contract.items():
            if col_name == "h3_resX":
                for res in resolutions:
                    contract[f"h3_res{res}"] = col_type
            elif col_name != "qgis_misc_str" and not col_name.endswith("_str"):
                contract[col_name] = col_type
        return contract

    @classmethod
    def get_clipped_schema_contract(cls, resolutions: List[int]) -> Dict[str, str]:
        return cls._expand_h3_contract(cls._get_contract("exec_build_entity_clipped_store"), resolutions)

    @classmethod
    def get_master_schema_contract(cls, resolutions: List[int], include_siblings: bool = False) -> Dict[str, str]:
        base = cls._get_contract("exec_filter_entity_store" if include_siblings else "exec_build_entity_store")
        contract = cls._expand_h3_contract(base, resolutions)
        if not include_siblings:
            for k in ("siblings_ids", "entity_id", "h3_cell"):
                contract.pop(k, None)
        return contract

    @classmethod
    def get_division_contour_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_division_store", feature_type="contour")

    @classmethod
    def get_division_bridge_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_division_store", feature_type="bridge")

    @classmethod
    def get_node_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_feature_store")

    @classmethod
    def get_raw_isochrone_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_isochrones")

    @classmethod
    def get_flat_h3_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_polyfill_isochrones")

    @classmethod
    def get_smooth_hull_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_smooth_isochrones")

    @classmethod
    def get_coverage_schema_contract(cls, target_res: int = 9) -> Dict[str, str]:
        return cls._get_contract("exec_polyfill_isochrones")

    @classmethod
    def get_metrics_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_compute_metrics")

    @classmethod
    def get_context_store_res10_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_context_store_res10")

    @classmethod
    def get_res8_cube_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_map_res8_cube")

    @classmethod
    def get_reduced_reports_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_reduce_res8_reports")

    @classmethod
    def get_accessibility_flag_columns(cls, config: Optional[Dict[str, Any]] = None) -> List[str]:
        from config.settings import CONFIG
        cfg = config if config is not None else CONFIG
        raw_targets, raw_profiles = cfg["build_context_store_res10.accessibility_targets"], cfg["global.routing_profiles"]
        if not isinstance(raw_targets, list) or not isinstance(raw_profiles, list):
            raise TypeError("[GLOBAL-ARC-25] 'accessibility_targets' and 'routing_profiles' must be lists.")
        cols = [
            f"is_{str(t)}_{int(p['contour'])}_{str(p['mode'])}"
            for t in raw_targets for p in raw_profiles if isinstance(p, dict) and "mode" in p and "contour" in p
        ]
        return list(dict.fromkeys(cols))

    @classmethod
    def get_wide_feature_table_res11_contract(cls, config: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
        base_contract = cls._get_contract("exec_build_wide_feature_table_res11")
        contract: Dict[str, str] = {}
        for col_name, col_type in base_contract.items():
            if col_name == "is_target_contour_mode":
                for flag_col in cls.get_accessibility_flag_columns(config):
                    contract[flag_col] = col_type
            else:
                contract[col_name] = col_type
        return contract

    @classmethod
    def get_semantic_filter_mappings(cls) -> Dict[str, str]:
        mappings: Dict[str, str] = {}
        for c in cls._load_yaml().get("contracts", []):
            if cls._normalize_executor_id(str(c.get("executor", ""))).startswith("exec_ingest_overture_transit"):
                if c.get("theme") and c.get("type") and c.get("filter_in"):
                    mappings[f"{c['theme']}_{c['type']}"] = str(c["filter_in"]).strip().removeprefix("misc.")
        return mappings

    @classmethod
    def validate_file(
        cls,
        conn: duckdb.DuckDBPyConnection,
        file_path: Path,
        expected_contract: Dict[str, str],
        require_misc: bool = True,
        rule_tag: str = "[GLOBAL-ARC-36]"
    ) -> bool:
        return validate_parquet_file_contract(conn, file_path, expected_contract, require_misc=require_misc, rule_tag=rule_tag)

    @classmethod
    def get_super_entities_atomic_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_super_entity_store", feature_type="atomic")

    @classmethod
    def get_super_sites_consolidated_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_super_entity_store", feature_type="sites")