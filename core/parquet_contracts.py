# core/parquet_contracts.py
# VERSION ID: 04
import duckdb
import logging
import yaml
from typing import List, Dict, Any
from pathlib import Path

logger = logging.getLogger(__name__)

class ParquetContractValidator:
    """
    [REG-H3-SCH-01] Validates GeoParquet schemas against strict architectural contracts.
    Enforces Fail-Fast [GLOBAL-ARC-27] if structural drift is detected.
    Dynamically loads and consolidates fragmented YAMLs from config/contracts/.
    """
    _yaml_cache: Dict[str, Any] = {}

    @classmethod
    def _load_yaml(cls) -> Dict[str, Any]:
        """
        [GLOBAL-ARC-30] SSOT Enforcement.
        Loads and aggregates all fragmented YAML specifications dynamically from config/contracts/.
        """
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
    def _get_step_contract(cls, step_name_start: str) -> Dict[str, str]:
        """
        Extracts the explicit column type mappings for a given pipeline step from the YAML SSOT.
        """
        data = cls._load_yaml()
        for contract in data.get('contracts', []):
            if contract.get('step', '').startswith(step_name_start):
                return {col['name']: col['type'] for col in contract.get('columns', [])}
        raise ValueError(f"[GLOBAL-ARC-30] Missing contract for step starting with: {step_name_start}")

    @classmethod
    def get_master_schema_contract(cls, resolutions: List[int], include_siblings: bool = False) -> Dict[str, str]:
        """
        Returns the strictly expected column names and DuckDB SQL types for the Master Tables.
        [REG-FLT-DEDUP-01] Dynamically includes siblings_ids array for Step 2 outputs.
        """
        base_contract = cls._get_step_contract("Step 1")
        contract = {}
        
        # Dynamically evaluate templated variable schemas defined in the SSOT
        for col_name, col_type in base_contract.items():
            if col_name == 'h3_resX':
                for res in resolutions:
                    contract[f'h3_res{res}'] = col_type
            elif col_name == 'h3_resX_str':
                for res in resolutions:
                    contract[f'h3_res{res}_str'] = col_type
            elif col_name == 'siblings_ids':
                if include_siblings:
                    contract[col_name] = col_type
            else:
                contract[col_name] = col_type
                
        return contract

    @classmethod
    def get_node_schema_contract(cls) -> Dict[str, str]:
        """
        [REG-H3-SCH-02] 1-1 Spatial Feature Store (Node Schema) Contract.
        Horizontalizes entities via vector arrays per spatial cell, replacing legacy 1-N clipping.
        """
        return cls._get_step_contract("Step 3")

    @classmethod
    def get_coverage_schema_contract(cls, target_res: int) -> Dict[str, str]:
        """
        [REG-H3-SCH-03] Isochrone Flattened Schema Contract (Macro/Micro).
        Reflects the radical architectural shift from Arrays to 1-1 flattening.
        """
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
        """
        [REG-METRICS-01] Accessibility Metrics Engine Contract for Step 5.
        Outputs strict, deduplicated scalar access counts including multimodal transit nodes.
        """
        return cls._get_step_contract("Step 5")

    @classmethod
    def validate_file(cls, conn: duckdb.DuckDBPyConnection, file_path: Path, expected_contract: Dict[str, str], require_misc: bool = True, rule_tag: str = "[GLOBAL-ARC-36]") -> bool:
        """
        [GLOBAL-ARC-36] Validates a written Parquet file against a strict provided contract.
        Raises an explicit exception if the output diverges from the architectural design, injecting the specific rule_tag.
        """
        try:
            # [GLOBAL-ARC-38] Determine if the physical file is completely empty to prevent DuckDB GeoParquet false-positives
            res_count = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{file_path.as_posix()}')").fetchone()
            is_empty_file = (res_count is not None and res_count[0] == 0)

            query = f"DESCRIBE SELECT * FROM read_parquet('{file_path.as_posix()}')"
            actual_columns = {row[0]: row[1] for row in conn.execute(query).fetchall()}
            
            # 1. Structural Existence & Strict Type Compliance
            for col_name, expected_type in expected_contract.items():
                if col_name not in actual_columns:
                    msg = f"{rule_tag} Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}"
                    logger.error(msg)
                    raise ValueError(msg)
                    
                actual_type = actual_columns[col_name]
                
                # DuckDB array typing, Struct and Geometry CRS representation check
                if expected_type == 'GEOMETRY':
                    if not actual_type.startswith('GEOMETRY'):
                        # [GLOBAL-ARC-38] GeoParquet Empty State Metadata Resilience
                        if is_empty_file and actual_type == 'BLOB':
                            logger.info(f"   [GLOBAL-ARC-38] Bypassing GEOMETRY->BLOB type erosion on physically empty Parquet file '{file_path.name}'.")
                            continue
                        msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected GEOMETRY, got {actual_type}"
                        logger.error(msg)
                        raise TypeError(msg)
                elif expected_type == 'BIGINT[]' and not actual_type.startswith('BIGINT['):
                     msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected array of BIGINT, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type == 'VARCHAR[]' and not actual_type.startswith('VARCHAR['):
                     msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected array of VARCHAR, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type == 'STRUCT' and not actual_type.startswith('STRUCT'):
                     msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected STRUCT, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type not in ['BIGINT[]', 'VARCHAR[]', 'GEOMETRY', 'STRUCT'] and actual_type != expected_type:
                    msg = f"{rule_tag} Type mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}"
                    logger.error(msg)
                    raise TypeError(msg)
                    
            # 2. Dynamic Overture Struct validation (Master tables only)
            if require_misc:
                if 'misc' not in actual_columns or not actual_columns['misc'].startswith('STRUCT'):
                    msg = f"{rule_tag} Contract Violation: 'misc' column missing or not a STRUCT in {file_path.name}"
                    logger.error(msg)
                    raise TypeError(msg)
                
            return True
            
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
            raise e