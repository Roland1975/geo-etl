# core/logic_wide_query.py

import logging
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Union
import duckdb
import pyarrow as pa
import shapely.geometry
import shapely.wkb

from core.base_processor import BaseProcessor
from core.udfs.udfs_h3_indexing import _h3_polygon_wkb_to_cells_udf
from core.utils.utils_execution import load_valhalla_routing_profiles_csv

logger = logging.getLogger(__name__)
_SAFE_COL_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class WideTableQueryEngine(BaseProcessor):
    """
    [REG-WIDE-01], [GLOBAL-ARC-31], [GLOBAL-ARC-34] & [GLOBAL-ARC-50] Analytical Query Engine over
    Wide Boolean & Count Feature Tables at H3 Resolution 12 and res12_tt_edges.parquet.
    """
    def __init__(
        self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    @staticmethod
    def _parse_h3_int(cell: Union[int, str]) -> int:
        if isinstance(cell, bool):
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid H3 cell identifier: '{cell}'")
        if isinstance(cell, int):
            if cell <= 0:
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid H3 cell identifier: '{cell}'")
            return cell
        raw = str(cell).strip().lower()
        has_hex_prefix = raw.startswith("0x")
        clean = raw.removeprefix("0x")
        if not clean or not all(ch in "0123456789abcdef" for ch in clean):
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid H3 cell identifier: '{cell}'")
        val = int(clean, 16) if (has_hex_prefix or not clean.isdigit() or len(clean) == 15) else int(clean)
        if val <= 0:
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid H3 cell identifier: '{cell}'")
        return val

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
                        f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Unsafe column identifier in boolean filter: '{col}'"
                    )
                clauses.append(f"{table_alias}.{col} = {'TRUE' if bool(expected) else 'FALSE'}")
        else:
            for expr in boolean_filters:
                clean = expr.strip()
                if clean:
                    if not _SAFE_COL_RE.match(clean):
                        raise ValueError(
                            f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Unsafe column identifier in boolean filter: '{clean}'"
                        )
                    clauses.append(f"{table_alias}.{clean} = TRUE")
        return " AND ".join(clauses) if clauses else "1=1"

    def query_by_isochrone(
        self,
        wide_table_expr: str,
        tt_edges_expr: str,
        origin_h3_cell: Union[int, str],
        costing: str,
        contour: int,
        boolean_filters: Optional[Union[Dict[str, bool], Sequence[str]]] = None,
    ) -> pa.Table:
        orig_int = self._parse_h3_int(origin_h3_cell)
        clean_mode = str(costing).strip().lower()
        valid_modes = {str(p["mode"]) for p in load_valhalla_routing_profiles_csv(self.config)}
        if clean_mode not in valid_modes:
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid costing mode: '{costing}'")
        if isinstance(contour, bool):
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid isochrone contour: '{contour}'")
        try:
            contour_int = int(contour)
        except (TypeError, ValueError) as err:
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid isochrone contour: '{contour}'") from err
        if contour_int <= 0:
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid isochrone contour: '{contour}'")
        where_bool = self._compile_boolean_where(boolean_filters, table_alias="w")
        max_sec = contour_int * 60
        sql = (
            f"WITH reachable AS (SELECT DISTINCT target_res12 FROM {tt_edges_expr} "
            f"WHERE origin_res12 = {orig_int} AND mode = '{clean_mode}' AND travel_time_sec <= {max_sec}) "
            f"SELECT w.* FROM {wide_table_expr} w JOIN reachable r ON w.h3_res12 = r.target_res12 "
            f"WHERE {where_bool} ORDER BY w.h3_res12 ASC"
        )
        try:
            return self.conn.execute(sql).to_arrow_table()
        except duckdb.Error as err:
            logger.error(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] WideTableQueryEngine query failed: {err}")
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] WideTableQueryEngine query failed: {err}") from err

    def query_by_polygon(
        self,
        wide_table_expr: str,
        polygon_wkt_or_bbox: Union[str, Sequence[float]],
        boolean_filters: Optional[Union[Dict[str, bool], Sequence[str]]] = None,
        target_res: Optional[int] = None,
    ) -> pa.Table:
        cols = self.get_relation_columns(wide_table_expr)
        if target_res is not None:
            if isinstance(target_res, bool):
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid target_res: '{target_res}'")
            try:
                res = int(target_res)
            except (TypeError, ValueError) as err:
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid target_res: '{target_res}'") from err
            if not (0 <= res <= 15):
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid target_res (must be 0..15): '{target_res}'")
        else:
            res = 12 if "h3_res12" in cols else 9
        res_col = f"h3_res{res}"
        if res_col in cols:
            filter_expr = f"w.{res_col}"
        elif "h3_res12" in cols and res < 12:
            filter_expr = f"h3_to_parent_macro(w.h3_res12, {res})"
        elif "h3_res9" in cols and res < 9:
            filter_expr = f"h3_to_parent_macro(w.h3_res9, {res})"
        else:
            raise ValueError(
                f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Cannot resolve H3 resolution {res} from columns {sorted(cols)}"
            )
        if isinstance(polygon_wkt_or_bbox, str):
            wkt = polygon_wkt_or_bbox.strip()
            if not wkt:
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid polygon WKT: '{polygon_wkt_or_bbox}'")
            try:
                geom_row = self.conn.execute("SELECT ST_AsWKB(ST_GeomFromText(?))", [wkt]).fetchone()
            except duckdb.Error as err:
                logger.error(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid polygon WKT '{wkt}': {err}")
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid polygon WKT: '{polygon_wkt_or_bbox}'") from err
            wkb_bytes = bytes(geom_row[0]) if geom_row and geom_row[0] is not None else None
        else:
            try:
                coords = [float(x) for x in polygon_wkt_or_bbox]
            except (TypeError, ValueError) as err:
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid BBOX coordinates: {polygon_wkt_or_bbox}") from err
            if (
                len(coords) != 4
                or not all(math.isfinite(c) for c in coords)
                or not (-180.0 <= coords[0] < coords[2] <= 180.0)
                or not (-90.0 <= coords[1] < coords[3] <= 90.0)
            ):
                raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] Invalid WGS84 BBOX coordinates: {polygon_wkt_or_bbox}")
            min_lon, min_lat, max_lon, max_lat = coords
            wkb_bytes = shapely.wkb.dumps(shapely.geometry.box(min_lon, min_lat, max_lon, max_lat))
        target_cells = _h3_polygon_wkb_to_cells_udf(wkb_bytes, res)
        if not target_cells:
            return self.conn.execute(f"SELECT * FROM {wide_table_expr} WHERE 1=0").to_arrow_table()
        where_bool = self._compile_boolean_where(boolean_filters, table_alias="w")
        cells_sql = ", ".join(str(c) for c in target_cells)
        order_col = "h3_res12" if "h3_res12" in cols else ("h3_res9" if "h3_res9" in cols else res_col)
        try:
            return self.conn.execute(
                f"SELECT w.* FROM {wide_table_expr} w "
                f"WHERE {filter_expr} IN ({cells_sql}) AND ({where_bool}) ORDER BY w.{order_col} ASC"
            ).to_arrow_table()
        except duckdb.Error as err:
            logger.error(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] WideTableQueryEngine query failed: {err}")
            raise ValueError(f"[GLOBAL-ARC-27] [GLOBAL-ARC-34] WideTableQueryEngine query failed: {err}") from err
