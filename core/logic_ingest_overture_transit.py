# core/logic_ingest_overture_transit.py
# VERSION ID: 06
import duckdb
import logging
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class SemanticMappingProcessor:
    """
    [REG-DL-01] Overture Semantic Mapping Engine.
    Data-driven extraction using YAML SSOT. Extracts specified operational keys
    to native columns and cleanly packs the rest into a strict STRUCT.
    [GLOBAL-ARC-37] Preserves explicit CRS qualifiers on geometry columns.
    [GLOBAL-ARC-43] Enforces strict ROW_GROUP_SIZE and ZSTD compression during Parquet export.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        self.conn = conn
        if config is not None:
            self.config: Dict[str, Any] = config
        else:
            from config.settings import CONFIG
            self.config = dict(CONFIG)

    def process_raw_download(self, raw_parquet_path: Path, out_parquet_path: Path, contract: Dict[str, Any]) -> int:
        try:
            semantic_mapping = contract["semantic_mapping"]
        except KeyError:
            raise ValueError(f"[GLOBAL-ARC-30] Missing 'semantic_mapping' in contract for {raw_parquet_path.name}")

        try:
            row_group_size = int(self.config["global.parquet_row_group_size"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")
            raise e

        try:
            root_mapping = semantic_mapping["root"]
        except KeyError:
            root_mapping = {}

        try:
            misc_mapping = semantic_mapping["misc"]
        except KeyError:
            misc_mapping = {}

        col_types: Dict[str, str] = {}
        if "columns" in contract and isinstance(contract["columns"], list):
            for c in contract["columns"]:
                if isinstance(c, dict) and "name" in c and "type" in c:
                    col_types[str(c["name"])] = str(c["type"])

        root_exprs = []
        for col_name, mapping_info in root_mapping.items():
            try:
                path = mapping_info["path"]
            except KeyError:
                path = "NULL"

            target_type = col_types[col_name] if col_name in col_types else (
                str(mapping_info["source_type"]) if "source_type" in mapping_info else ""
            )
            if target_type.startswith("GEOMETRY("):
                root_exprs.append(f"({path})::{target_type} AS {col_name}")
            else:
                root_exprs.append(f"{path} AS {col_name}")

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
        CREATE OR REPLACE TEMP TABLE tmp_ingest_mapped AS
        SELECT
            {all_exprs}
        FROM read_parquet('{raw_parquet_path.as_posix()}')
        """

        try:
            self.conn.execute(sql)
            res = self.conn.execute("SELECT COUNT(*) FROM tmp_ingest_mapped").fetchone()
            count = res[0] if res else 0

            self.conn.execute(
                f"COPY tmp_ingest_mapped TO '{out_parquet_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
            self.conn.execute("DROP TABLE tmp_ingest_mapped")
            return count
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Data-Driven Mapping Failed for {raw_parquet_path.name}.\nSQL:\n{sql}\nError: {e}")
            raise e