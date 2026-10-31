# core/logic_ingest_overture_transit.py
# VERSION ID: 18

import logging
from pathlib import Path
from typing import Any, Dict, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.mixins.ingest_overture_transit import IngestOvertureTransitMixin

logger = logging.getLogger(__name__)


class SemanticMappingProcessor(IngestOvertureTransitMixin, BaseProcessor):
    """
    [REG-DL-01], [GLOBAL-DEF-TOI] & [GLOBAL-ARC-31] Overture Semantic Mapping Engine
    inheriting IngestOvertureTransitMixin and BaseProcessor.
    """
    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def process_raw_download(
        self, raw_parquet_path: Path, out_parquet_path: Path, contract: Dict[str, Any]
    ) -> int:
        try:
            semantic_mapping = contract["semantic_mapping"]
        except KeyError as e:
            raise ValueError(
                f"[GLOBAL-ARC-30] Missing 'semantic_mapping' in contract for {raw_parquet_path.name}"
            ) from e

        try:
            row_group_size = int(self.config["global.parquet_row_group_size"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")
            raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size': {e}") from e

        theme = str(contract.get("theme", ""))
        feature_type = str(contract.get("type", ""))
        is_div_node = theme == "divisions" and feature_type == "division"
        root_mapping = semantic_mapping["root"] if "root" in semantic_mapping else {}
        misc_mapping = semantic_mapping["misc"] if "misc" in semantic_mapping else {}
        raw_cols = contract.get("columns", [])
        col_types = {
            str(c["name"]): str(c["type"])
            for c in (raw_cols if isinstance(raw_cols, list) else [])
            if isinstance(c, dict) and "name" in c and "type" in c
        }

        toi_env = ""
        inner_where = " WHERE geometry IS NOT NULL"
        if "global.toi" in self.config and not is_div_node:
            min_lon, min_lat, max_lon, max_lat = [float(x) for x in self.config["global.toi"]]
            toi_env = f"ST_MakeEnvelope({min_lon}, {min_lat}, {max_lon}, {max_lat})"
            inner_where += (
                f" AND ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon}"
                f" AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}"
                f" AND ST_Intersects(geometry, {toi_env})"
            )

        raw_str = raw_parquet_path.as_posix()
        root_exprs = []
        for col_name, mapping_info in root_mapping.items():
            raw_path = str(mapping_info["path"]) if "path" in mapping_info else "NULL"
            path = self._resolve_safe_path(raw_str, str(col_name), raw_path, True, feature_type)
            if col_name == "h3_cell" and toi_env and "ST_Centroid(geometry)" in path:
                path = path.replace(
                    "ST_Centroid(geometry)", f"ST_Centroid(ST_Intersection(geometry, {toi_env}))"
                )
            target_type = col_types.get(col_name, str(mapping_info.get("source_type", "")))
            if target_type.startswith("GEOMETRY("):
                root_exprs.append(f"ST_Multi({path})::{target_type} AS {col_name}")
            elif target_type == "BOOLEAN":
                root_exprs.append(f"COALESCE(CAST({path} AS BOOLEAN), FALSE) AS {col_name}")
            elif target_type == "BIGINT":
                root_exprs.append(f"COALESCE(CAST({path} AS BIGINT), 0)::BIGINT AS {col_name}")
            else:
                root_exprs.append(f"{path} AS {col_name}")

        if misc_mapping:
            misc_pairs = [
                f"'{c}': {self._resolve_safe_path(raw_str, str(c), str(info.get('path', 'NULL')), False, feature_type)}"
                for c, info in misc_mapping.items()
            ]
            misc_expr = f"{{ {', '.join(misc_pairs)} }} AS misc"
        else:
            misc_expr = "{'__empty': true} AS misc"

        outer_where = ""
        if theme == "divisions":
            land_c = " AND COALESCE(misc.is_land, TRUE) = TRUE" if "is_land" in misc_mapping else ""
            cls_c = (
                " AND COALESCE(LOWER(CAST(misc.\"class\" AS VARCHAR)), '') != 'maritime'"
                if "class" in misc_mapping else ""
            )
            outer_where = f" WHERE geometry IS NOT NULL{land_c}{cls_c}"

        sql = (
            f"CREATE OR REPLACE TEMP TABLE tmp_ingest_mapped AS "
            f"SELECT * FROM (SELECT {', '.join(root_exprs + [misc_expr])} "
            f"FROM read_parquet('{raw_str}'){inner_where}){outer_where}"
        )
        try:
            self.conn.execute(sql)
            if theme == "transit" and feature_type == "route":
                self._inject_overture_rail_fallback_if_missing(raw_parquet_path)
            res = self.conn.execute("SELECT COUNT(*) FROM tmp_ingest_mapped").fetchone()
            count = res[0] if res else 0
            self.conn.execute(
                f"COPY tmp_ingest_mapped TO '{out_parquet_path.as_posix()}' "
                f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})"
            )
            self.conn.execute("DROP TABLE tmp_ingest_mapped")
            return count
        except duckdb.Error as e:
            logger.error(f"[GLOBAL-ARC-27] Data-Driven Mapping Failed for {raw_parquet_path.name}: {e}")
            raise duckdb.Error(f"[GLOBAL-ARC-27] Data-Driven Mapping Failed for {raw_parquet_path.name}: {e}") from e