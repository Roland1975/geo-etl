# core/parquet_contracts.py
# VERSION ID: 18
import duckdb
import logging
import yaml
from typing import List, Dict, Any, Optional
from pathlib import Path

logger = logging.getLogger(__name__)


class ParquetContractValidator:
    """
    [REG-H3-SCH-01] Validates GeoParquet schemas against strict architectural contracts.
    [DAG-ARCHITECTURE] Fully agnostic. Resolves schema by executor name or contract_id directly.
    [GLOBAL-ARC-31] Supports fractal contract directories via recursive rglob('*.yaml').
    Enforces Fail-Fast [GLOBAL-ARC-27], Flat Relational Schema [GLOBAL-ARC-45], and Z-Order [GLOBAL-ARC-50].
    """
    _yaml_cache: Dict[str, Any] = {}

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
                with open(yf, 'r', encoding='utf-8') as f:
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
    def _get_contract(
        cls,
        executor_name: str,
        theme: Optional[str] = None,
        feature_type: Optional[str] = None
    ) -> Dict[str, str]:
        data = cls._load_yaml()

        def _find_contract(exec_name: str, t: Optional[str] = None, ft: Optional[str] = None) -> Optional[Dict[str, Any]]:
            contracts_list = data.get("contracts", [])
            for c in contracts_list:
                c_exec = c.get("executor", "")
                c_id = c.get("contract_id", "")

                if c_exec.startswith(exec_name) or c_id == exec_name:
                    c_theme = c.get("theme")
                    c_type = c.get("type")

                    if t and c_theme not in [t, 'ALL_ACTIVE_THEMES', None]:
                        continue
                    if ft and c_type not in [ft, None]:
                        continue
                    return c
            return None

        contract = _find_contract(executor_name, theme, feature_type)
        if not contract:
            raise ValueError(
                f"[GLOBAL-ARC-30] Missing SSOT contract for executor '{executor_name}' (Theme: {theme}, Type: {feature_type})"
            )

        columns = {}
        for col in contract.get("columns", []):
            if "name" in col and "type" in col:
                columns[col["name"]] = col["type"]

        parent_exec = contract.get("inherits_from")
        if parent_exec:
            parent_contract = _find_contract(parent_exec, theme, feature_type)
            if parent_contract:
                for col in parent_contract.get("columns", []):
                    if "name" in col and "type" in col:
                        col_name = col["name"]
                        if col_name not in columns:
                            columns[col_name] = col["type"]

            for col in contract.get("added_columns", []):
                if "name" in col and "type" in col:
                    columns[col["name"]] = col["type"]

        return columns

    @classmethod
    def get_master_schema_contract(cls, resolutions: List[int], include_siblings: bool = False) -> Dict[str, str]:
        executor_name = "exec_15_filter_entity_store" if include_siblings else "exec_10_build_entity_store"
        base_contract = cls._get_contract(executor_name)
        contract = {}

        for col_name, col_type in base_contract.items():
            if col_name == 'h3_resX':
                for res in resolutions:
                    contract[f'h3_res{res}'] = col_type
            else:
                contract[col_name] = col_type

        if not include_siblings and 'siblings_ids' in contract:
            del contract['siblings_ids']

        legacy_keys = [k for k in contract.keys() if k == 'qgis_misc_str' or k.endswith('_str')]
        for k in legacy_keys:
            del contract[k]

        return contract

    @classmethod
    def get_node_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_20_build_feature_store")

    @classmethod
    def get_raw_isochrone_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_25_build_isochrones")

    @classmethod
    def get_flat_h3_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_26_polyfill_isochrones")

    @classmethod
    def get_smooth_hull_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_27_smooth_isochrones")

    @classmethod
    def get_coverage_schema_contract(cls, target_res: int = 10) -> Dict[str, str]:
        return cls._get_contract("exec_26_polyfill_isochrones")

    @classmethod
    def get_metrics_schema_contract(cls) -> Dict[str, str]:
        return cls._get_contract("exec_32_assemble_metrics")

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
            res_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path.as_posix()}')").fetchone()
            is_empty_file = (res_count is not None and res_count[0] == 0)

            query = f"DESCRIBE SELECT * FROM read_parquet('{file_path.as_posix()}')"
            actual_columns = {row[0]: row[1] for row in conn.execute(query).fetchall()}

            is_flat_h3_contract = ("isochrone_h3_cell" in expected_contract)
            if is_flat_h3_contract:
                for act_col, act_type in actual_columns.items():
                    if "[" in act_type or "LIST" in act_type.upper() or "ARRAY" in act_type.upper():
                        msg = (
                            f"[GLOBAL-ARC-45] Flat Schema Violation in {file_path.name}: "
                            f"Nested ARRAY/LIST column '{act_col}' ({act_type}) is strictly forbidden."
                        )
                        logger.error(msg)
                        raise TypeError(msg)

            for col_name, expected_type in expected_contract.items():
                if col_name not in actual_columns:
                    msg = f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}"
                    logger.error(msg)
                    raise ValueError(msg)

                actual_type = actual_columns[col_name]

                norm_exp = expected_type.replace('"', '').replace("'", '').replace(' ', '').lower()
                norm_act = actual_type.replace('"', '').replace("'", '').replace(' ', '').lower()

                if expected_type.startswith('GEOMETRY'):
                    if not actual_type.startswith('GEOMETRY'):
                        if is_empty_file and actual_type == 'BLOB':
                            logger.info(
                                f"   [GLOBAL-ARC-38] Bypassing GEOMETRY->BLOB type erosion on physically empty Parquet file '{file_path.name}'."
                            )
                            continue
                        msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected GEOMETRY, got {actual_type}"
                        logger.error(msg)
                        raise TypeError(msg)
                elif expected_type.startswith('BIGINT['):
                    if not actual_type.startswith('BIGINT['):
                        msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected array of BIGINT, got {actual_type}"
                        logger.error(msg)
                        raise TypeError(msg)
                elif expected_type.startswith('VARCHAR['):
                    if not actual_type.startswith('VARCHAR['):
                        msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected array of VARCHAR, got {actual_type}"
                        logger.error(msg)
                        raise TypeError(msg)
                elif expected_type.startswith('STRUCT'):
                    if not actual_type.startswith('STRUCT'):
                        msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected STRUCT, got {actual_type}"
                        logger.error(msg)
                        raise TypeError(msg)

                    if expected_type != 'STRUCT' and norm_exp != norm_act:
                        msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}"
                        logger.error(msg)
                        raise TypeError(msg)
                else:
                    if norm_exp != norm_act:
                        msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}"
                        logger.error(msg)
                        raise TypeError(msg)

            if require_misc:
                if 'misc' not in actual_columns or not actual_columns['misc'].startswith('STRUCT'):
                    msg = f"{rule_tag} Contract Violation: 'misc' column missing or not a STRUCT in {file_path.name}"
                    logger.error(msg)
                    raise TypeError(msg)

            if is_flat_h3_contract and not is_empty_file:
                unsorted_res = conn.execute(f"""
                    SELECT COUNT(*) FROM (
                        SELECT
                            origin_h3_res10,
                            isochrone_h3_cell,
                            LAG(origin_h3_res10) OVER () AS prev_orig,
                            LAG(isochrone_h3_cell) OVER () AS prev_cell
                        FROM read_parquet('{file_path.as_posix()}')
                    )
                    WHERE prev_orig > origin_h3_res10
                       OR (prev_orig = origin_h3_res10 AND prev_cell > isochrone_h3_cell)
                """).fetchone()
                if unsorted_res and unsorted_res[0] > 0:
                    msg = (
                        f"[GLOBAL-ARC-50] Z-Order Sorting Violation in {file_path.name}: "
                        f"Rows are not strictly ordered by (origin_h3_res10, isochrone_h3_cell)."
                    )
                    logger.error(msg)
                    raise ValueError(msg)

            return True

        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
            raise e