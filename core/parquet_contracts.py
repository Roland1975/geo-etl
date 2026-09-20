# core/parquet_contracts.py
# VERSION ID: PQC35
import duckdb
import logging
from typing import List, Dict
from pathlib import Path

logger = logging.getLogger(__name__)

class ParquetContractValidator:
    """
    [REG-H3-SCH-01] Validates GeoParquet schemas against strict architectural contracts.
    Enforces Fail-Fast [GLOBAL-ARC-27] if structural drift is detected.
    """
    
    @staticmethod
    def get_master_schema_contract(resolutions: List[int]) -> Dict[str, str]:
        """
        Returns the strictly expected column names and DuckDB SQL types for the Master Tables.
        """
        contract = {
            'id': 'VARCHAR',
            'geometry': 'GEOMETRY',
            'theme': 'VARCHAR',
            'type': 'VARCHAR',
            'version': 'INTEGER',
            'qgis_misc_str': 'VARCHAR'
        }
        for res in resolutions:
            contract[f'h3_res{res}'] = 'BIGINT[]'
            contract[f'h3_res{res}_str'] = 'VARCHAR'
            
        return contract

    @staticmethod
    def get_clipped_schema_contract() -> Dict[str, str]:
        """
        [REG-H3-SCH-02] 1-N Spatial Fragmentation Contract.
        """
        return {
            'h3_index': 'BIGINT',
            'h3_index_str': 'VARCHAR',
            'id': 'VARCHAR',
            'theme': 'VARCHAR',
            'type': 'VARCHAR',
            'clipped_geom': 'GEOMETRY'
        }

    @staticmethod
    def get_routing_schema_contract() -> Dict[str, str]:
        """
        [REG-H3-SCH-03] Isochrone Routing Contract.
        """
        return {
            'id': 'VARCHAR',
            'theme': 'VARCHAR',
            'type': 'VARCHAR',
            'costing': 'VARCHAR',
            'contour': 'INTEGER',
            'h3_macro': 'BIGINT',
            'h3_macro_str': 'VARCHAR',
            'isochrone_geom': 'GEOMETRY'
        }

    @classmethod
    def validate_file(cls, conn: duckdb.DuckDBPyConnection, file_path: Path, expected_contract: Dict[str, str], require_misc: bool = True) -> bool:
        """
        Validates a written Parquet file against a strict provided contract.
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
                
                # DuckDB array typing and Geometry CRS representation check
                if expected_type == 'BIGINT[]' and not actual_type.startswith('BIGINT['):
                     msg = f"[REG-H3-SCH-X] Type mismatch for '{col_name}'. Expected array of BIGINT, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type == 'GEOMETRY' and not actual_type.startswith('GEOMETRY'):
                     msg = f"[REG-H3-SCH-X] Type mismatch for '{col_name}'. Expected GEOMETRY, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type not in ['BIGINT[]', 'GEOMETRY'] and actual_type != expected_type:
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