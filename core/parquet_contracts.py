# core/parquet_contracts.py
# VERSION ID: PQC35
import duckdb
import logging
from typing import List, Dict
from pathlib import Path
from core.specs import GeoETLSpecs

logger = logging.getLogger(__name__)

class ParquetContractValidator:
    """
    [REG-H3-SCH-01] Validates GeoParquet schemas against strict architectural contracts.
    Enforces Fail-Fast [GLOBAL-ARC-27] if structural drift is detected.
    """
    
    @staticmethod
    def get_master_schema_contract() -> Dict[str, str]:
        """
        Returns the strictly expected column names and DuckDB SQL types for the Master Tables (v0.34).
        Includes QGIS UI performance strings (qgis_misc_str, h3_resX_str).
        """
        contract = {
            'id': 'VARCHAR',
            'geometry': 'GEOMETRY',
            'theme': 'VARCHAR',
            'type': 'VARCHAR',
            'version': 'INTEGER',
            'qgis_misc_str': 'VARCHAR'
        }
        
        # Dynamically inject the H3 array and string columns based on specifications
        for res in GeoETLSpecs.H3_RESOLUTIONS:
            contract[f'h3_res{res}'] = 'BIGINT[]'
            contract[f'h3_res{res}_str'] = 'VARCHAR'
            
        return contract

    @classmethod
    def validate_file(cls, conn: duckdb.DuckDBPyConnection, file_path: Path) -> bool:
        """
        Validates a written Parquet file against the strict v0.34 contract.
        Raises an explicit exception if the output diverges from the architectural design.
        """
        contract = cls.get_master_schema_contract()
        
        try:
            query = f"DESCRIBE SELECT * FROM read_parquet('{file_path.as_posix()}')"
            actual_columns = {row[0]: row[1] for row in conn.execute(query).fetchall()}
            
            # 1. Structural Existence & Strict Type Compliance
            for col_name, expected_type in contract.items():
                if col_name not in actual_columns:
                    msg = f"[REG-H3-SCH-01] Contract Violation: Missing mandatory column '{col_name}' in {file_path.name}"
                    logger.error(msg)
                    raise ValueError(msg)
                    
                actual_type = actual_columns[col_name]
                
                # DuckDB array typing and Geometry CRS representation check
                if expected_type == 'BIGINT[]' and not actual_type.startswith('BIGINT['):
                     msg = f"[REG-H3-SCH-01] Type mismatch for '{col_name}'. Expected array of BIGINT, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type == 'GEOMETRY' and not actual_type.startswith('GEOMETRY'):
                     msg = f"[REG-H3-SCH-01] Type mismatch for '{col_name}'. Expected GEOMETRY, got {actual_type}"
                     logger.error(msg)
                     raise TypeError(msg)
                elif expected_type not in ['BIGINT[]', 'GEOMETRY'] and actual_type != expected_type:
                    msg = f"[REG-H3-SCH-01] Type mismatch for '{col_name}'. Expected {expected_type}, got {actual_type}"
                    logger.error(msg)
                    raise TypeError(msg)
                    
            # 2. Dynamic Overture Struct validation
            if 'misc' not in actual_columns or not actual_columns['misc'].startswith('STRUCT'):
                msg = f"[REG-H3-SCH-01] Contract Violation: 'misc' column missing or not a STRUCT in {file_path.name}"
                logger.error(msg)
                raise TypeError(msg)
                
            return True
            
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Failed to introspect parquet file for contract validation: {file_path.name} - {e}")
            raise e