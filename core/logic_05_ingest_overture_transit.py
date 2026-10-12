# core/logic_05_ingest_overture_transit.py
# VERSION ID: 04
import duckdb
import logging
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)

class SemanticMappingProcessor:
    """
    [REG-DL-01] Overture Semantic Mapping Engine.
    Data-driven extraction using YAML SSOT. Extracts specified operational keys 
    to native columns and cleanly packs the rest into a strict STRUCT.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn

    def process_raw_download(self, raw_parquet_path: Path, out_parquet_path: Path, contract: Dict[str, Any]) -> int:
        try:
            semantic_mapping = contract["semantic_mapping"]
        except KeyError:
            raise ValueError(f"[GLOBAL-ARC-30] Missing 'semantic_mapping' in contract for {raw_parquet_path.name}")
        
        try:
            root_mapping = semantic_mapping["root"]
        except KeyError:
            root_mapping = {}
            
        try:
            misc_mapping = semantic_mapping["misc"]
        except KeyError:
            misc_mapping = {}

        # 1. Build Root Expressions directly from the YAML paths
        root_exprs = []
        for col_name, mapping_info in root_mapping.items():
            try:
                path = mapping_info["path"]
            except KeyError:
                path = "NULL"
            root_exprs.append(f"{path} AS {col_name}")
        
        # 2. Build Misc Expression
        if misc_mapping:
            misc_pairs = []
            for col_name, mapping_info in misc_mapping.items():
                try:
                    path = mapping_info["path"]
                except KeyError:
                    path = "NULL"
                misc_pairs.append(f"'{col_name}': {path}")
            misc_expr = f"{{ {', '.join(misc_pairs)} }} AS misc"
        else:
            misc_expr = "{'__empty': true} AS misc"
        
        all_exprs = ",\n            ".join(root_exprs + [misc_expr])

        sql = f"""
        CREATE OR REPLACE TEMP TABLE tmp_alias_mapped AS 
        SELECT 
            {all_exprs}
        FROM read_parquet('{raw_parquet_path.as_posix()}')
        """
        
        try:
            self.conn.execute(sql)
            res = self.conn.execute("SELECT COUNT(*) FROM tmp_alias_mapped").fetchone()
            count = res[0] if res else 0

            self.conn.execute(f"COPY tmp_alias_mapped TO '{out_parquet_path.as_posix()}' (FORMAT PARQUET)")
            self.conn.execute("DROP TABLE tmp_alias_mapped")
            return count
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Data-Driven Mapping Failed for {raw_parquet_path.name}.\nSQL:\n{sql}\nError: {e}")
            raise e