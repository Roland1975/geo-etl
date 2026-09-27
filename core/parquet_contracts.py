# core/parquet_contracts.py
# VERSION ID: PQC41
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
    def get_master_schema_contract(resolutions: List[int], include_siblings: bool = False) -> Dict[str, str]:
        """
        Returns the strictly expected column names and DuckDB SQL types for the Master Tables.
        [REG-FLT-DEDUP-01] Dynamically includes siblings_ids array for Step 2 outputs.
        """
        contract = {
            'id': 'VARCHAR',
            'geometry': 'GEOMETRY',
            'theme': 'VARCHAR',
            'type': 'VARCHAR',
            'version': 'INTEGER',
            'misc': 'STRUCT',  # <-- FIX : Réintégration de la structure sémantique
            'qgis_misc_str': 'VARCHAR'
        }
        
        if include_siblings:
            contract['siblings_ids'] = 'VARCHAR[]'
            
        for res in resolutions:
            contract[f'h3_res{res}'] = 'BIGINT[]'
            contract[f'h3_res{res}_str'] = 'VARCHAR'
            
        return contract

    @staticmethod
    def get_node_schema_contract() -> Dict[str, str]:
        """
        [REG-H3-SCH-02] 1-1 Spatial Feature Store (Node Schema) Contract.
        Horizontalizes entities via vector arrays per spatial cell, replacing legacy 1-N clipping.
        """
        return {
            'h3_index': 'BIGINT',
            'h3_index_str': 'VARCHAR',
            'places_ids': 'VARCHAR[]',
            'buildings_ids': 'VARCHAR[]',
            'transportation_segment_ids': 'VARCHAR[]',
            'transportation_connector_ids': 'VARCHAR[]',
            'addresses_ids': 'VARCHAR[]',
            'infrastructure_ids': 'VARCHAR[]',
            'water_ids': 'VARCHAR[]',
            'land_use_ids': 'VARCHAR[]'
        }

    @staticmethod
    def get_coverage_schema_contract(resolutions: List[int]) -> Dict[str, str]:
        """
        [REG-H3-SCH-03] Isochrone Coverage Matrix Contract.
        Integrates Broad/Narrow phase overlapping states [REG-H3-OVL-01] and precise origin centroids [REG-VAL-05].
        """
        contract = {
            'origin_h3': 'BIGINT',
            'origin_centroid': 'GEOMETRY',
            'costing': 'VARCHAR',
            'contour': 'INTEGER',
            'isochrone_geom': 'GEOMETRY'
        }
        for res in resolutions:
            contract[f'coverage_res{res}'] = 'STRUCT'
            
        return contract

    @staticmethod
    def get_metrics_schema_contract() -> Dict[str, str]:
        """
        [REG-METRICS-01] Accessibility Metrics Engine Contract for Step 5.
        Outputs strict, deduplicated scalar access counts.
        """
        return {
            'origin_h3': 'BIGINT',
            'origin_centroid': 'GEOMETRY',
            'costing': 'VARCHAR',
            'contour': 'INTEGER',
            'accessible_places_count': 'INTEGER',
            'accessible_places_ids': 'VARCHAR[]'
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