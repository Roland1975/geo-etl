# core/parquet_contracts.py
# VERSION ID: 37

from pathlib import Path
from typing import Any, Dict, List, Optional
import duckdb

from core.audit.utils_contract_validator import _raise_contract_error, validate_parquet_file_contract
from core.audit.utils_parquet_contracts import (
    expand_h3_contract_columns,
    load_ssot_contracts_yaml,
    normalize_executor_id,
    resolve_accessibility_flag_columns,
    resolve_contract_columns,
)

__all__ = ["ParquetContractValidator", "_raise_contract_error"]


class ParquetContractValidator:
    """
    [REG-H3-SCH-01] & [GLOBAL-ARC-31] Validates GeoParquet schemas against strict SSOT contracts.
    Enforces Fail-Fast [GLOBAL-ARC-27], Flat Relational Schema [GLOBAL-ARC-45], and Z-Order [GLOBAL-ARC-50].
    """
    _yaml_cache: Dict[str, Any] = {}

    @staticmethod
    def _normalize_executor_id(exec_name: str) -> str:
        return normalize_executor_id(exec_name)

    @classmethod
    def _load_yaml(cls) -> Dict[str, Any]:
        if not cls._yaml_cache:
            cls._yaml_cache = load_ssot_contracts_yaml()
        return cls._yaml_cache

    @classmethod
    def _get_contract(
        cls, executor_name: str, theme: Optional[str] = None, feature_type: Optional[str] = None
    ) -> Dict[str, str]:
        return resolve_contract_columns(cls._load_yaml(), executor_name, theme=theme, feature_type=feature_type)

    @classmethod
    def _expand_h3_contract(cls, base_contract: Dict[str, str], resolutions: List[int]) -> Dict[str, str]:
        return expand_h3_contract_columns(base_contract, resolutions)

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
        return resolve_accessibility_flag_columns(config)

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
        cls, conn: duckdb.DuckDBPyConnection, file_path: Path, expected_contract: Dict[str, str],
        require_misc: bool = True, rule_tag: str = "[GLOBAL-ARC-36]"
    ) -> bool:
        return validate_parquet_file_contract(conn, file_path, expected_contract, require_misc=require_misc, rule_tag=rule_tag)

    @classmethod
    def get_super_entities_atomic_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_super_entity_store", feature_type="atomic")

    @classmethod
    def get_super_sites_consolidated_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_super_entity_store", feature_type="sites")