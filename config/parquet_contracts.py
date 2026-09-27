# core/parquet_contracts.py
# VERSION ID: PQC41
import duckdb
import logging
import yaml
from typing import List, Dict, Optional, Any
from pathlib import Path

logger = logging.getLogger(__name__)

class ParquetContractValidator:
    """
    [GLOBAL-ARC-30] Contract-Driven Runtime.
    [REG-H3-SCH-01] Validates GeoParquet schemas against strict architectural contracts.
    Reads dynamically from 'config/parquet_contracts.yaml' acting as the SSOT.
    Enforces Fail-Fast [GLOBAL-ARC-27] if structural drift is detected.
    """
    
    _YAML_CACHE: Optional[Dict[str, Any]] = None

    @classmethod
    def _load_yaml(cls) -> Dict[str, Any]:
        """Loads and caches the YAML contract to prevent I/O bottlenecks."""
        if cls._YAML_CACHE is None:
            yaml_path = Path("config/parquet_contracts.yaml")
            if not yaml_path.exists():
                msg = f"[GLOBAL-ARC-30] Single Source of Truth missing: {yaml_path.as_posix()}"
                logger.critical(msg)
                raise FileNotFoundError(msg)
                
            with open(yaml_path, 'r', encoding='utf-8') as f:
                cls._YAML_CACHE = yaml.safe_load(f)
        return cls._YAML_CACHE

    @classmethod
    def _build_contract(cls, step_prefix: str, resolutions: Optional[List[int]] = None) -> Dict[str, str]:
        """
        Dynamically parses the YAML contract and translates 'X' template variables 
        (e.g., h3_resX) into explicit strictly-typed dictionaries.
        """
        data = cls._load_yaml()
        contract_dict: Dict[str, str] = {}
        
        for contract in data.get('contracts', []):
            if contract.get('step', '').startswith(step_prefix):
                for col in contract.get('columns', []):
                    col_name = col['name']
                    col_type = col['type']
                    
                    if 'X' in col_name and resolutions:
                        for res in resolutions:
                            res_name = col_name.replace('X', str(res))
                            contract_dict[res_name] = col_type
                    else:
                        contract_dict[col_name] = col_type
                        
                return contract_dict
                
        raise ValueError(f"[GLOBAL-ARC-30] Contract definition for '{step_prefix}' not found in YAML SSOT.")

    @staticmethod
    def get_master_schema_contract(resolutions: List[int], include_siblings: bool = False) -> Dict[str, str]:
        """
        [REG-H3-SCH-01] Generates the dynamically configured Master Schema.
        [REG-FLT-DEDUP-01] Conditionally includes siblings_ids array for Step 2 outputs.
        """
        contract = ParquetContractValidator._build_contract("Step 1", resolutions)
        if not include_siblings:
            contract.pop('siblings_ids', None)
        return contract

    @staticmethod
    def get_node_schema_contract() -> Dict[str, str]:
        """
        [REG-H3-SCH-02] 1-1 Spatial Feature Store (Node Schema) Contract.
        """
        return ParquetContractValidator._build_contract("Step 3")

    @staticmethod
    def get_coverage_schema_contract(resolutions: List[int]) -> Dict[str, str]:
        """
        [REG-H3-SCH-03] Isochrone Coverage Matrix Contract.
        """
        return ParquetContractValidator._build_contract("Step 4", resolutions)

    @staticmethod
    def get_metrics_schema_contract() -> Dict[str, str]:
        """
        [REG-METRICS-01] Accessibility Metrics Engine Contract.
        """
        return ParquetContractValidator._build_contract("Step 5")

    @classmethod
    def validate_file(cls, conn: duckdb.DuckDBPyConnection, file_path: Path, expected_contract: Dict[str, str], require_misc: bool = True) -> bool:
        """
        Validates a written Parquet file against the strictly provided contract.
        Raises an explicit exception if the output diverges from the architectural design.
        """
        try:
            query = f"DESCRIBE SELECT * FROM read_parquet('{file_path.as_posix()}')"
            actual_columns = {row[0]: row[1] for row in conn.execute(query).fetchall()}
            
            # 1. Structural Existence & Strict Type Compliance
            for col_name, expected_type in expected_contract.items():
                if col_name not in actual_columns:
                    msg = f"[REG-H3-SCH-X] Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}"
                    logger.error(msg)
                    raise ValueError(msg)
                    
                actual_type = actual_columns[col_name]
                
                # DuckDB array typing, Struct and Geometry CRS representation check
                if expected_type == 'BIGINT[]' and not actual_type.startswith('BIGINT['):
                     msg = f"[REG-H3-SCH-X] Type mismatch for '{col_name}'. Expected array of BIGINT, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type == 'VARCHAR[]' and not actual_type.startswith('VARCHAR['):
                     msg = f"[REG-H3-SCH-X] Type mismatch for '{col_name}'. Expected array of VARCHAR, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type == 'GEOMETRY' and not actual_type.startswith('GEOMETRY'):
                     msg = f"[REG-H3-SCH-X] Type mismatch for '{col_name}'. Expected GEOMETRY, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type == 'STRUCT' and not actual_type.startswith('STRUCT'):
                     msg = f"[REG-H3-SCH-X] Type mismatch for '{col_name}'. Expected STRUCT, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type not in ['BIGINT[]', 'VARCHAR[]', 'GEOMETRY', 'STRUCT'] and actual_type != expected_type:
                    msg = f"[REG-H3-SCH-X] Type mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}"
                    logger.error(msg)
                    raise TypeError(msg)
                    
            # 2. Dynamic Overture Struct validation (Master tables only)
            if require_misc:
                if 'misc' not in actual_columns or not actual_columns['misc'].startswith('STRUCT'):
                    msg = f"[REG-H3-SCH-01] Contract Violation: 'misc' column missing or not a STRUCT in {file_path.name}"
                    logger.error(msg)
                    raise TypeError(msg)
                
            return True
            
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
            raise e