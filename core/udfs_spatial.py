# core/udfs_spatial.py
# VERSION ID: 31

import duckdb
from typing import Any

from core.udfs_geom_wkb import (
    _PACK_WKB_POINT,
    _extract_multipart_wkb_list,
    _extract_multipart_arrow_udf,
    _segmentize_udf,
    _segmentize_arrow_udf,
    _dump_points_udf,
    _dump_points_arrow_udf,
    _lateral_offset_points_udf,
    _lateral_offset_points_arrow_udf,
)
from core.udfs_h3_indexing import (
    _LATLNG_TO_CELL,
    _CELL_TO_LATLNG,
    _CELL_TO_PARENT,
    _CELL_TO_CHILDREN,
    _h3_to_polygon_wkt,
    _h3_to_polygon_wkt_arrow_udf,
    _h3_cell_to_lat_udf,
    _h3_cell_to_lat_arrow_udf,
    _h3_cell_to_lng_udf,
    _h3_cell_to_lng_arrow_udf,
    _h3_latlng_to_cell_udf,
    _h3_latlng_to_cell_arrow_udf,
    _h3_to_parent_udf,
    _h3_to_parent_arrow_udf,
    _h3_to_children_udf,
    _h3_to_children_arrow_udf,
    _iter_atomic_geoms,
    _h3_polygon_wkb_to_cells_udf,
    _h3_polygon_wkb_to_cells_arrow_udf,
)
from core.udfs_morpho_hull import (
    adaptive_hull_wkb,
    build_adaptive_hull_arrow_udf,
    parse_hull_profile,
)

__all__ = [
    "_PACK_WKB_POINT",
    "_LATLNG_TO_CELL",
    "_CELL_TO_LATLNG",
    "_CELL_TO_PARENT",
    "_CELL_TO_CHILDREN",
    "_extract_multipart_wkb_list",
    "_extract_multipart_arrow_udf",
    "_h3_to_polygon_wkt",
    "_h3_to_polygon_wkt_arrow_udf",
    "_h3_cell_to_lat_udf",
    "_h3_cell_to_lat_arrow_udf",
    "_h3_cell_to_lng_udf",
    "_h3_cell_to_lng_arrow_udf",
    "_segmentize_udf",
    "_segmentize_arrow_udf",
    "_dump_points_udf",
    "_dump_points_arrow_udf",
    "_lateral_offset_points_udf",
    "_lateral_offset_points_arrow_udf",
    "_h3_latlng_to_cell_udf",
    "_h3_latlng_to_cell_arrow_udf",
    "_h3_to_parent_udf",
    "_h3_to_parent_arrow_udf",
    "_h3_to_children_udf",
    "_h3_to_children_arrow_udf",
    "_iter_atomic_geoms",
    "_h3_polygon_wkb_to_cells_udf",
    "_h3_polygon_wkb_to_cells_arrow_udf",
    "adaptive_hull_wkb",
    "build_adaptive_hull_arrow_udf",
    "parse_hull_profile",
    "safe_register_udf",
    "register_core_spatial_udfs",
]

_H3_PARENT_MACRO_SQL = """
CREATE OR REPLACE MACRO h3_to_parent_macro(h, r) AS (
    CASE WHEN h IS NULL OR h <= 0 THEN 0::BIGINT
         ELSE ((h & (-67553994410557441::BIGINT)) | (CAST(r AS BIGINT) << 52) | ((1::BIGINT << (3 * (15 - r))) - 1)) END
);
"""


def safe_register_udf(
    conn: duckdb.DuckDBPyConnection,
    name: str,
    func: Any,
    params: list,
    ret_type: Any,
    **kwargs: Any
) -> None:
    """
    [GLOBAL-ARC-29] & [GLOBAL-ARC-31] Unified idempotent DuckDB UDF registrar.
    """
    kwargs.setdefault("null_handling", "special")
    try:
        conn.create_function(name, func, params, ret_type, **kwargs)
    except duckdb.NotImplementedException:
        pass


def register_core_spatial_udfs(conn: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-31] Code Deduplication & Token Optimization.
    [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Registers 100% vectorized PyArrow UDFs and C++ Bitwise H3 Macro.
    """
    exec_fn = getattr(conn, "execute", None)
    if callable(exec_fn):
        try:
            exec_fn(_H3_PARENT_MACRO_SQL)
        except Exception:
            pass
    safe_register_udf(conn, "ST_Segmentize_UDF", _segmentize_arrow_udf, [bytes, float], bytes, type="arrow", null_handling="special")
    safe_register_udf(conn, "ST_DumpPoints_UDF", _dump_points_arrow_udf, [bytes], "BLOB[]", type="arrow", null_handling="special")
    safe_register_udf(conn, "ST_LateralOffsetPoints_UDF", _lateral_offset_points_arrow_udf, [bytes, float, float], "BLOB[]", type="arrow", null_handling="special")
    safe_register_udf(conn, "ST_ExtractMultiParts_UDF", _extract_multipart_arrow_udf, [bytes, str], "BLOB[]", type="arrow", null_handling="special")
    safe_register_udf(conn, "h3_latlng_to_cell_udf", _h3_latlng_to_cell_arrow_udf, [float, float, int], int, type="arrow", null_handling="special")
    safe_register_udf(conn, "h3_to_parent_udf", _h3_to_parent_arrow_udf, [int, int], int, type="arrow", null_handling="special")
    safe_register_udf(conn, "h3_to_children_udf", _h3_to_children_arrow_udf, [int, int], "BIGINT[]", type="arrow", null_handling="special")
    safe_register_udf(conn, "h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_arrow_udf, [bytes, int], "BIGINT[]", type="arrow", null_handling="special")
    safe_register_udf(conn, "h3_to_polygon_wkt", _h3_to_polygon_wkt_arrow_udf, [int], str, type="arrow", null_handling="special")
    safe_register_udf(conn, "h3_cell_to_lat_udf", _h3_cell_to_lat_arrow_udf, [int], float, type="arrow", null_handling="special")
    safe_register_udf(conn, "h3_cell_to_lng_udf", _h3_cell_to_lng_arrow_udf, [int], float, type="arrow", null_handling="special")