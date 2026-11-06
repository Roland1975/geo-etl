# core/logic_wide_query.py
# VERSION ID: 08

import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Union
import duckdb
import pyarrow as pa
import shapely.geometry
import shapely.wkb

from core.base_processor import BaseProcessor
from core.udfs.udfs_h3_indexing import _h3_polygon_wkb_to_cells_udf

logger = logging.getLogger(__name__)
_SAFE_COL_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class WideTableQueryEngine(BaseProcessor):
    """
    [REG-WIDE-01], [GLOBAL-ARC-31] & [GLOBAL-ARC-50] Analytical Query Engine over
    Wide Boolean Feature Table (Res 11) and Context Store (Res 10), inheriting BaseProcessor.
    """
    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    @staticmethod
    def _parse_h3_int(cell: Union[int, str]) -> int:
        if isinstance(cell, int):
            return cell
        clean = cell.strip().lower().removeprefix("0x")
        return int(clean) if clean.isdigit() else int(clean, 16)

    @staticmethod
    def _compile_boolean_where(
        boolean_filters: Optional[Union[Dict[str, bool], Sequence[str]]],
        table_alias: str = "w",
    ) -> str:
        if not boolean_filters:
            return "1=1"
        clauses: List[str] = []
        if isinstance(boolean_filters, dict):
            for col, expected in boolean_filters.items():
                if not _SAFE_COL_RE.match(col):
                    raise ValueError(
                        f"[GLOBAL-ARC-27] Unsafe column identifier in boolean filter: '{col}'"
                    )
                clauses.append(f"{table_alias}.{col} = {'TRUE' if bool(expected) else 'FALSE'}")
        else:
            for expr in boolean_filters:
                clean = expr.strip()
                if clean:
                    if not _SAFE_COL_RE.match(clean):
                        raise ValueError(
                            f"[GLOBAL-ARC-27] Unsafe column identifier in boolean filter: '{clean}'"
                        )
                    clauses.append(f"{table_alias}.{clean} = TRUE")
        return " AND ".join(clauses) if clauses else "1=1"

    def query_by_isochrone(
        self,
        wide_table_expr: str,
        polyfill_expr: str,
        origin_h3_cell: Union[int, str],
        costing: str,
        contour: int,
        boolean_filters: Optional[Union[Dict[str, bool], Sequence[str]]] = None,
    ) -> pa.Table:
        orig_int = self._parse_h3_int(origin_h3_cell)
        where_bool = self._compile_boolean_where(boolean_filters, table_alias="w")
        cols = self.get_relation_columns(wide_table_expr)
        target_res = int(self.config["global.active_h3_resolution"])
        res_col = f"h3_res{target_res}"
        join_col = (
            res_col if res_col in cols else ("h3_res9" if "h3_res9" in cols else "h3_res10")
        )
        order_col = "w.h3_res12" if "h3_res12" in cols else ("w.h3_res11" if "h3_res11" in cols else "w.h3_res10")
        sql = (
            f"WITH iso_cells AS (SELECT DISTINCT isochrone_h3_cell FROM {polyfill_expr} "
            f"WHERE origin_h3_cell = {orig_int} AND costing = '{costing}' AND contour = {int(contour)}) "
            f"SELECT w.* FROM {wide_table_expr} w JOIN iso_cells i ON w.{join_col} = i.isochrone_h3_cell "
            f"WHERE {where_bool} ORDER BY {order_col} ASC"
        )
        return self.conn.execute(sql).to_arrow_table()

    def query_by_polygon(
        self,
        wide_table_expr: str,
        polygon_wkt_or_bbox: Union[str, Sequence[float]],
        boolean_filters: Optional[Union[Dict[str, bool], Sequence[str]]] = None,
        target_res: Optional[int] = None,
    ) -> pa.Table:
        cols = self.get_relation_columns(wide_table_expr)
        res = int(target_res) if target_res is not None else (12 if "h3_res12" in cols else (11 if "h3_res11" in cols else 10))
        res_col = f"h3_res{res}"
        join_col = (
            res_col if res_col in cols else ("h3_res12" if "h3_res12" in cols else ("h3_res11" if "h3_res11" in cols else "h3_res10"))
        )
        if isinstance(polygon_wkt_or_bbox, str):
            wkt = polygon_wkt_or_bbox.strip()
            geom_row = self.conn.execute(f"SELECT ST_AsWKB(ST_GeomFromText('{wkt}'))").fetchone()
            wkb_bytes = bytes(geom_row[0]) if geom_row and geom_row[0] is not None else None
        else:
            min_lon, min_lat, max_lon, max_lat = [float(x) for x in polygon_wkt_or_bbox]
            wkb_bytes = shapely.wkb.dumps(shapely.geometry.box(min_lon, min_lat, max_lon, max_lat))
        target_cells = _h3_polygon_wkb_to_cells_udf(wkb_bytes, res)
        if not target_cells:
            return self.conn.execute(f"SELECT * FROM {wide_table_expr} WHERE 1=0").to_arrow_table()
        where_bool = self._compile_boolean_where(boolean_filters, table_alias="w")
        cells_sql = ", ".join(str(c) for c in target_cells)
        return self.conn.execute(
            f"SELECT w.* FROM {wide_table_expr} w "
            f"WHERE w.{join_col} IN ({cells_sql}) AND ({where_bool}) ORDER BY w.{join_col} ASC"
        ).to_arrow_table()
