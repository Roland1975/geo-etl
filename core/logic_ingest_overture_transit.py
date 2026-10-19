# core/logic_ingest_overture_transit.py
# VERSION ID: 09

import duckdb
import logging
from pathlib import Path
from typing import Dict, Any, Optional

from core.base_processor import BaseProcessor

logger = logging.getLogger(__name__)


class SemanticMappingProcessor(BaseProcessor):
    """
    [REG-DL-01] & [GLOBAL-ARC-31] Overture Semantic Mapping Engine inheriting BaseProcessor.
    Data-driven extraction using YAML SSOT. Extracts specified operational keys
    to native columns and cleanly packs the rest into a strict STRUCT.
    [GLOBAL-ARC-10] & [GLOBAL-ARC-37] Normalizes geometries to ST_Multi and preserves explicit CRS qualifiers.
    [GLOBAL-ARC-15] Safe introspection fallback for multimodal transit_stop baseline attributes.
    [GLOBAL-ARC-43] Enforces strict ROW_GROUP_SIZE and ZSTD compression during Parquet export.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _resolve_misc_path(self, raw_parquet_str: str, col_name: str, path: str) -> str:
        if col_name not in ("route_type", "route_types") or not path.startswith("misc."):
            return path
        try:
            self.conn.execute(f"SELECT {path} FROM read_parquet('{raw_parquet_str}') LIMIT 0")
            return path
        except duckdb.BinderException:
            default_expr = "CASE WHEN UPPER(COALESCE(misc.operator, '')) = 'SNCB' THEN 'stop_rail' ELSE 'stop_bus' END"
            if col_name == "route_types":
                return f"[{default_expr}]::VARCHAR[]"
            return default_expr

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

        raw_str = raw_parquet_path.as_posix()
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
                root_exprs.append(f"ST_Multi({path})::{target_type} AS {col_name}")
            else:
                root_exprs.append(f"{path} AS {col_name}")

        if misc_mapping:
            misc_pairs = []
            for col_name, mapping_info in misc_mapping.items():
                try:
                    raw_path = str(mapping_info["path"])
                except KeyError:
                    raw_path = "NULL"
                resolved_path = self._resolve_misc_path(raw_str, str(col_name), raw_path)
                misc_pairs.append(f"'{col_name}': {resolved_path}")
            misc_expr = f"{{ {', '.join(misc_pairs)} }} AS misc"
        else:
            misc_expr = "{'__empty': true} AS misc"

        all_exprs = ",\n            ".join(root_exprs + [misc_expr])

        sql = f"""
        CREATE OR REPLACE TEMP TABLE tmp_ingest_mapped AS
        SELECT
            {all_exprs}
        FROM read_parquet('{raw_str}')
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