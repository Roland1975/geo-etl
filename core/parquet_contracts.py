# core/parquet_contracts.py
# VERSION ID: 28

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
        raw_targets = cfg["build_context_store_res10.accessibility_targets"]
        raw_profiles = cfg["global.routing_profiles"]
        if not isinstance(raw_targets, list) or not isinstance(raw_profiles, list):
            raise TypeError("[GLOBAL-ARC-25] 'accessibility_targets' and 'routing_profiles' must be lists.")
        targets = [str(t) for t in raw_targets]
        cols = [
            f"is_{t}_{int(p['contour'])}_{str(p['mode'])}"
            for t in targets
            for p in raw_profiles
            if isinstance(p, dict) and "mode" in p and "contour" in p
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
            is_empty = (res_count is not None and res_count[0] == 0)
            actual_cols = {r[0]: r[1] for r in conn.execute(f"DESCRIBE SELECT * FROM read_parquet('{str_path}')").fetchall()}
            is_flat_h3, is_wide_res11 = ("isochrone_h3_cell" in expected_contract), ("h3_res11" in expected_contract)
            if is_flat_h3 or is_wide_res11:
                for act_col, act_type in actual_cols.items():
                    if "[" in act_type or any(t in act_type.upper() for t in ("LIST", "ARRAY", "STRUCT", "MAP")):
                        _raise_contract_error(f"[GLOBAL-ARC-45] Flat Schema Violation in {file_path.name}: Nested column '{act_col}' ({act_type}) is strictly forbidden.")

            for col_name, exp_type in expected_contract.items():
                if col_name not in actual_cols:
                    _raise_contract_error(f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}", ValueError)
                act_type = actual_cols[col_name]
                n_exp, n_act = exp_type.replace('"', "").replace("'", "").replace(" ", "").lower(), act_type.replace('"', "").replace("'", "").replace(" ", "").lower()
                if exp_type.startswith("GEOMETRY"):
                    if not act_type.startswith("GEOMETRY"):
                        if is_empty and act_type == "BLOB":
                            continue
                        _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected GEOMETRY, got {act_type}")
                    if exp_type != "GEOMETRY" and n_exp != n_act:
                        _raise_contract_error(f"{rule_tag} CRS/Geometry mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
                elif exp_type.startswith("BIGINT[") and not act_type.startswith("BIGINT["):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected array of BIGINT, got {act_type}")
                elif exp_type.startswith("VARCHAR[") and not act_type.startswith("VARCHAR["):
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected array of VARCHAR, got {act_type}")
                elif exp_type.startswith(("MAP", "STRUCT")):
                    pfx = "MAP" if exp_type.startswith("MAP") else "STRUCT"
                    if not act_type.startswith(pfx) or (exp_type != pfx and n_exp != n_act):
                        _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")
                elif n_exp != n_act:
                    _raise_contract_error(f"{rule_tag} Type mismatch for '{col_name}'. Expected {exp_type}, got {act_type}")

            if require_misc and ("misc" not in actual_cols or not actual_cols["misc"].startswith("STRUCT")):
                _raise_contract_error(f"{rule_tag} Contract Violation: 'misc' column missing or not a STRUCT in {file_path.name}")
            if is_flat_h3 and not is_empty:
                unsorted = conn.execute(f"SELECT COUNT(*) FROM (SELECT origin_h3_cell, isochrone_h3_cell, LAG(origin_h3_cell) OVER () AS po, LAG(isochrone_h3_cell) OVER () AS pc FROM read_parquet('{str_path}')) WHERE po > origin_h3_cell OR (po = origin_h3_cell AND pc > isochrone_h3_cell)").fetchone()
                if unsorted and unsorted[0] > 0:
                    _raise_contract_error(f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {file_path.name}: Rows are not strictly ordered by (origin_h3_cell, isochrone_h3_cell).", ValueError)
            if is_wide_res11 and not is_empty:
                unsorted_11 = conn.execute(f"SELECT COUNT(*) FROM (SELECT h3_res11, LAG(h3_res11) OVER () AS p11 FROM read_parquet('{str_path}')) WHERE p11 > h3_res11").fetchone()
                if unsorted_11 and unsorted_11[0] > 0:
                    _raise_contract_error(f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {file_path.name}: Rows are not strictly ordered by h3_res11.", ValueError)
            return True
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
            raise e