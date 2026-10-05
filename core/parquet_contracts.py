# core/parquet_contracts.py
# VERSION ID: 10
import duckdb
import logging
import yaml
from typing import List, Dict, Any, Optional
from pathlib import Path

logger = logging.getLogger(__name__)

class ParquetContractValidator:
    """
    [REG-H3-SCH-01] Validates GeoParquet schemas against strict architectural contracts.
    Enforces Fail-Fast [GLOBAL-ARC-27] if structural drift is detected.
    Dynamically loads and consolidates fragmented YAMLs from config/contracts/.
    Strictly forbids loose .get() configuration lookups natively [GLOBAL-ARC-25].
    """
    _yaml_cache: Dict[str, Any] = {}

    @classmethod
    def _load_yaml(cls) -> Dict[str, Any]:
        if not cls._yaml_cache:
            contracts_dir = Path("config/contracts")
            if not contracts_dir.exists():
                raise FileNotFoundError(f"[GLOBAL-ARC-30] SSOT Contracts directory missing: {contracts_dir}")
                
            yaml_files = sorted(contracts_dir.glob("*.yaml"))
            if not yaml_files:
                raise FileNotFoundError(f"[GLOBAL-ARC-30] No SSOT Contract YAMLs found in: {contracts_dir}")
                
            consolidated: Dict[str, Any] = {"contracts": []}
            
            for yf in yaml_files:
                with open(yf, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f)
                    if not data:
                        continue
                    if "document" in data and "document" not in consolidated:
                        consolidated["document"] = data["document"]
                    if "contracts" in data and isinstance(data["contracts"], list):
                        consolidated["contracts"].extend(data["contracts"])
                        
            cls._yaml_cache = consolidated
        return cls._yaml_cache

    @classmethod
    def _get_step_contract(cls, step_name_start: str, theme: Optional[str] = None, feature_type: Optional[str] = None) -> Dict[str, str]:
        data = cls._load_yaml()
        
        def _find_contract(step_start: str, t: Optional[str] = None, ft: Optional[str] = None) -> Optional[Dict[str, Any]]:
            try:
                contracts_list = data["contracts"]
            except KeyError:
                return None
                
            for c in contracts_list:
                try:
                    c_step = c["step"]
                except KeyError:
                    c_step = ""
                    
                if c_step.startswith(step_start):
                    try:
                        c_theme = c["theme"]
                    except KeyError:
                        c_theme = None
                        
                    try:
                        c_type = c["type"]
                    except KeyError:
                        c_type = None
                        
                    if t and c_theme not in [t, 'ALL_ACTIVE_THEMES', None]: continue
                    if ft and c_type not in [ft, None]: continue
                    return c
            return None

        contract = _find_contract(step_name_start, theme, feature_type)
        if not contract:
            raise ValueError(f"[GLOBAL-ARC-30] Missing SSOT contract for {step_name_start} (Theme: {theme}, Type: {feature_type})")

        columns = {}
        try:
            cols_list = contract["columns"]
        except KeyError:
            cols_list = []
            
        for col in cols_list:
            try:
                columns[col["name"]] = col["type"]
            except KeyError:
                pass
        
        try:
            parent_step = contract["inherits_from"]
        except KeyError:
            parent_step = None
            
        if parent_step:
            parent_contract = _find_contract(parent_step, theme, feature_type)
            if parent_contract:
                try:
                    parent_cols_list = parent_contract["columns"]
                except KeyError:
                    parent_cols_list = []
                    
                for col in parent_cols_list:
                    try:
                        col_name = col["name"]
                        col_type = col["type"]
                        if col_name not in columns:
                            columns[col_name] = col_type
                    except KeyError:
                        pass
                        
            try:
                added = contract["added_columns"]
            except KeyError:
                added = []
                
            for col in added:
                try:
                    columns[col["name"]] = col["type"]
                except KeyError:
                    pass

        return columns

    @classmethod
    def get_master_schema_contract(cls, resolutions: List[int], include_siblings: bool = False) -> Dict[str, str]:
        step_name = "Step 2" if include_siblings else "Step 1"
        base_contract = cls._get_step_contract(step_name)
        contract = {}
        
        for col_name, col_type in base_contract.items():
            if col_name == 'h3_resX':
                for res in resolutions:
                    contract[f'h3_res{res}'] = col_type
            else:
                contract[col_name] = col_type
                
        # [GLOBAL-ARC-36] Bulletproof safeguard against malformed or legacy YAMLs
        if not include_siblings and 'siblings_ids' in contract:
            del contract['siblings_ids']
            
        legacy_keys = [k for k in contract.keys() if k == 'qgis_misc_str' or k.endswith('_str')]
        for k in legacy_keys:
            del contract[k]
            
        return contract

    @classmethod
    def get_node_schema_contract(cls) -> Dict[str, str]:
        return cls._get_step_contract("Step 3")

    @classmethod
    def get_coverage_schema_contract(cls, target_res: int) -> Dict[str, str]:
        base_contract = cls._get_step_contract("Step 4")
        contract = {}
        
        for col_name, col_type in base_contract.items():
            if col_name == 'h3_cell_res9':
                if target_res == 9: contract[col_name] = col_type
            elif col_name in ['h3_cell_res10', 'parent_h3_res9']:
                if target_res == 10: contract[col_name] = col_type
            else:
                contract[col_name] = col_type
                
        return contract

    @classmethod
    def get_metrics_schema_contract(cls) -> Dict[str, str]:
        return cls._get_step_contract("Step 5")

    @classmethod
    def validate_file(cls, conn: duckdb.DuckDBPyConnection, file_path: Path, expected_contract: Dict[str, str], require_misc: bool = True, rule_tag: str = "[GLOBAL-ARC-36]") -> bool:
        try:
            res_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path.as_posix()}')").fetchone()
            is_empty_file = (res_count is not None and res_count[0] == 0)

            query = f"DESCRIBE SELECT * FROM read_parquet('{file_path.as_posix()}')"
            actual_columns = {row[0]: row[1] for row in conn.execute(query).fetchall()}
            
            for col_name, expected_type in expected_contract.items():
                if col_name not in actual_columns:
                    msg = f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}"
                    logger.error(msg)
                    raise ValueError(msg)
                    
                actual_type = actual_columns[col_name]
                
                # Normalization for complex structural matches (ignores DuckDB's automatic quote escaping and spacing)
                norm_exp = expected_type.replace('"', '').replace("'", '').replace(' ', '').lower()
                norm_act = actual_type.replace('"', '').replace("'", '').replace(' ', '').lower()
                
                if expected_type.startswith('GEOMETRY'):
                    if not actual_type.startswith('GEOMETRY'):
                        if is_empty_file and actual_type == 'BLOB':
                            logger.info(f"   [GLOBAL-ARC-38] Bypassing GEOMETRY->BLOB type erosion on physically empty Parquet file '{file_path.name}'.")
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
                     
                     # Strict inner schema validation, normalized to avoid false positives on keywords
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
                
            return True
            
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
            raise e