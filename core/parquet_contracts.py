# core/parquet_contracts.py
# VERSION ID: 26

import re
import duckdb
import logging
import yaml
from typing import List, Dict, Any, Optional, Type
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_ACCESSIBILITY_TARGETS: List[str] = [
    "park",
    "college_university",
    "school",
    "hospital",
    "pharmacy",
    "supermarket",
    "restaurant",
    "stop_tram",
    "stop_metro",
    "stop_rail",
    "stop_bus"
]


def _raise_contract_error(msg: str, exc_cls: Type[Exception] = TypeError) -> None:
    logger.error(msg)
    raise exc_cls(msg)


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
        if norm == "exec_consolidate_metrics":
            return "exec_compute_metrics"
        return norm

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
                if c_exec.startswith(target_exec) or c.get("contract_id", "") == exec_name:
                    if t and c.get("theme") not in [t, "ALL_ACTIVE_THEMES", None]:
                        continue
                    if ft and c.get("type") not in [ft, None]:
                        continue
                    return c
            return None

        contract = _find(executor_name, theme, feature_type)
        if not contract:
            raise ValueError(f"[GLOBAL-ARC-30] Missing SSOT contract for executor '{executor_name}' (Theme: {theme}, Type: {feature_type})")

        columns = {col["name"]: col["type"] for col in contract.get("columns", []) if "name" in col and "type" in col}
        parent_exec = contract.get("inherits_from")
        if parent_exec:
            parent_contract = _find(str(parent_exec), theme, feature_type)
            if parent_contract:
                for col in parent_contract.get("columns", []):
                    if "name" in col and "type" in col and col["name"] not in columns:
                        columns[col["name"]] = col["type"]
            for col in contract.get("added_columns", []):
                if "name" in col and "type" in col:
                    columns[col["name"]] = col["type"]
        return columns

    @classmethod
    def get_clipped_schema_contract(cls, resolutions: List[int]) -> Dict[str, str]:
        base_contract = cls._get_contract("exec_build_entity_clipped_store")
        contract: Dict[str, str] = {}
        for col_name, col_type in base_contract.items():
            if col_name == "h3_resX":
                for res in resolutions:
                    contract[f"h3_res{res}"] = col_type
            elif col_name != "qgis_misc_str" and not col_name.endswith("_str"):
                contract[col_name] = col_type
        return contract

    @classmethod
    def get_master_schema_contract(cls, resolutions: List[int], include_siblings: bool = False) -> Dict[str, str]:
        base_contract = cls._get_contract("exec_filter_entity_store" if include_siblings else "exec_build_entity_store")
        contract: Dict[str, str] = {}
        for col_name, col_type in base_contract.items():
            if col_name == "h3_resX":
                for res in resolutions:
                    contract[f"h3_res{res}"] = col_type
            elif col_name != "qgis_misc_str" and not col_name.endswith("_str"):
                contract[col_name] = col_type
        if not include_siblings:
            contract.pop("siblings_ids", None)
            contract.pop("entity_id", None)
            contract.pop("h3_cell", None)
        return contract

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
        return cls._get_contract("exec_assemble_metrics")

    @classmethod
    def get_context_store_res10_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_build_context_store_res10")

    @classmethod
    def get_accessibility_flag_columns(cls, config: Optional[Dict[str, Any]] = None) -> List[str]:
        from config.settings import CONFIG
        cfg = config if config is not None else CONFIG
        targets = (
            [str(t) for t in cfg["build_context_store_res10.accessibility_targets"]]
            if "build_context_store_res10.accessibility_targets" in cfg
            else list(DEFAULT_ACCESSIBILITY_TARGETS)
        )
        profiles = cfg["global.routing_profiles"] if "global.routing_profiles" in cfg else []
        cols = [f"is_{t}_{int(p['contour'])}_{str(p['mode'])}" for t in targets for p in profiles if isinstance(p, dict) and "mode" in p and "contour" in p]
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
        ssot_data = cls._load_yaml()
        mappings: Dict[str, str] = {}
        for contract in ssot_data.get("contracts", []):
            exec_name = cls._normalize_executor_id(str(contract.get("executor", "")))
            if exec_name.startswith("exec_ingest_overture_transit"):
                theme = contract.get("theme")
                ctype = contract.get("type")
                filter_in = contract.get("filter_in")
                if theme and ctype and filter_in:
                    clean_attr = str(filter_in).strip()
                    if clean_attr.startswith("misc."):
                        clean_attr = clean_attr[5:]
                    mappings[f"{theme}_{ctype}"] = clean_attr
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
        try:
            str_path = file_path.as_posix()
            res_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{str_path}')").fetchone()
            is_empty_file = (res_count is not None and res_count[0] == 0)
            actual_columns = {row[0]: row[1] for row in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()}
            is_flat_h3 = ("isochrone_h3_cell" in expected_contract)
            if is_flat_h3:
                for act_col, act_type in actual_columns.items():
                    if "[" in act_type or "LIST" in act_type.upper() or "ARRAY" in act_type.upper():
                        _raise_contract_error(f"[GLOBAL-ARC-45] Flat Schema Violation in {file_path.name}: Nested ARRAY/LIST column '{act_col}' ({act_type}) is strictly forbidden.")

            for col_name, expected_type in expected_contract.items():
                if col_name not in actual_columns:
                    _raise_contract_error(f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}", ValueError)
                actual_type = actual_columns[col_name]
                norm_exp = expected_type.replace('"', "").replace("'", "").replace(" ", "").lower()
                norm_act = actual_type.replace('"', "").replace("'", "").replace(" ", "").lower()
                if expected_type.startswith("GEOMETRY"):
                    if not actual_type.startswith("GEOMETRY"):
                        if is_empty_file and actual_type == "BLOB":
                            logger.info(f"   [GLOBAL-ARC-38] Bypassing GEOMETRY->BLOB type erosion on physically empty Parquet file '{file_path.name}'.")
                            continue
                        _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected GEOMETRY, got {actual_type}")
                    if expected_type != "GEOMETRY" and norm_exp != norm_act:
                        _raise_contract_error(f"{rule_tag} CRS/Geometry mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}")
                elif expected_type.startswith("BIGINT[") and not actual_type.startswith("BIGINT["):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected array of BIGINT, got {actual_type}")
                elif expected_type.startswith("VARCHAR[") and not actual_type.startswith("VARCHAR["):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected array of VARCHAR, got {actual_type}")
                elif expected_type.startswith(("MAP", "STRUCT")):
                    prefix = "MAP" if expected_type.startswith("MAP") else "STRUCT"
                    if not actual_type.startswith(prefix) or (expected_type != prefix and norm_exp != norm_act):
                        _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}")
                elif norm_exp != norm_act:
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}")

            if require_misc and ("misc" not in actual_columns or not actual_columns["misc"].startswith("STRUCT")):
                _raise_contract_error(f"{rule_tag} Contract Violation: 'misc' column missing or not a STRUCT in {file_path.name}")
            if is_flat_h3 and not is_empty_file:
                unsorted = conn.execute(f"SELECT COUNT(*) FROM (SELECT origin_h3_cell, isochrone_h3_cell, LAG(origin_h3_cell) OVER () AS prev_orig, LAG(isochrone_h3_cell) OVER () AS prev_cell FROM read_parquet('{str_path}')) WHERE prev_orig > origin_h3_cell OR (prev_orig = origin_h3_cell AND prev_cell > isochrone_h3_cell)").fetchone()
                if unsorted and unsorted[0] > 0:
                    _raise_contract_error(f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {file_path.name}: Rows are not strictly ordered by (origin_h3_cell, isochrone_h3_cell).", ValueError)
            return True
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
            raise e