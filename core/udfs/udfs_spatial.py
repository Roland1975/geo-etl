# core/udfs/udfs_spatial.py

import logging
from typing import Any, List, Tuple
import duckdb

from core.udfs.udfs_geom_wkb import (
    _PACK_WKB_POINT,
    _dump_points_arrow_udf,
    _dump_points_udf,
    _extract_multipart_arrow_udf,
    _extract_multipart_wkb_list,
    _lateral_offset_points_arrow_udf,
    _lateral_offset_points_udf,
    _segmentize_arrow_udf,
    _segmentize_dump_points_arrow_udf,
    _segmentize_dump_points_udf,
    _segmentize_udf,
)
from core.udfs.udfs_h3_indexing import (
    _CELL_TO_CHILDREN,
    _CELL_TO_LATLNG,
    _CELL_TO_PARENT,
    _LATLNG_TO_CELL,
    _h3_cell_to_lat_arrow_udf,
    _h3_cell_to_lat_udf,
    _h3_cell_to_lng_arrow_udf,
    _h3_cell_to_lng_udf,
    _h3_grid_disk_arrow_udf,
    _h3_grid_disk_udf,
    _h3_latlng_to_cell_arrow_udf,
    _h3_latlng_to_cell_udf,
    _h3_polygon_wkb_to_cells_arrow_udf,
    _h3_polygon_wkb_to_cells_udf,
    _h3_to_children_arrow_udf,
    _h3_to_children_udf,
    _h3_to_parent_arrow_udf,
    _h3_to_parent_udf,
    _h3_to_polygon_wkt,
    _h3_to_polygon_wkt_arrow_udf,
    _iter_atomic_geoms,
)
from core.udfs.udfs_polygon_h3 import _xxh64_int64_arrow_udf, _xxh64_int64_udf

logger = logging.getLogger(__name__)

__all__ = [
    "_PACK_WKB_POINT",
    "_LATLNG_TO_CELL",
    "_CELL_TO_LATLNG",
    "_CELL_TO_PARENT",
    "_CELL_TO_CHILDREN",
    "_xxh64_int64_udf",
    "_xxh64_int64_arrow_udf",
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
    "_segmentize_dump_points_udf",
    "_segmentize_dump_points_arrow_udf",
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
    "_h3_grid_disk_udf",
    "_h3_grid_disk_arrow_udf",
    "_iter_atomic_geoms",
    "_h3_polygon_wkb_to_cells_udf",
    "_h3_polygon_wkb_to_cells_arrow_udf",
    "safe_register_udf",
    "register_core_spatial_udfs",
]

_H3_PARENT_MACRO_SQL = (
    "CREATE OR REPLACE MACRO h3_to_parent_macro(h, r) AS ("
    "CASE WHEN h IS NULL OR h <= 0 THEN 0::BIGINT ELSE ("
    "(h & (-67553994410557441::BIGINT)) | (CAST(r AS BIGINT) << 52) "
    "| ((1::BIGINT << (3 * (15 - r))) - 1)) END);"
)


def safe_register_udf(
    conn: duckdb.DuckDBPyConnection, name: str, func: Any, params: list, ret_type: Any, **kwargs: Any
) -> None:
    """[GLOBAL-ARC-29] & [GLOBAL-ARC-31] Unified idempotent DuckDB UDF registrar."""
    kwargs.setdefault("null_handling", "special")
    try:
        conn.create_function(name, func, params, ret_type, **kwargs)
    except duckdb.NotImplementedException:
        logger.debug(f"[GLOBAL-ARC-29] UDF '{name}' already registered on connection.")


def register_core_spatial_udfs(conn: duckdb.DuckDBPyConnection) -> None:
    """
    [GLOBAL-ARC-20], [GLOBAL-ARC-29], [GLOBAL-ARC-31] & [GLOBAL-ARC-49]
    Registers 100% vectorized PyArrow UDFs and C++ Bitwise H3 Macro.
    """
    exec_fn = getattr(conn, "execute", None)
    if callable(exec_fn):
        exec_fn(_H3_PARENT_MACRO_SQL)

    specs: List[Tuple[str, Any, List[Any], Any]] = [
        ("ST_Segmentize_UDF", _segmentize_arrow_udf, [bytes, float], bytes),
        ("ST_DumpPoints_UDF", _dump_points_arrow_udf, [bytes], "BLOB[]"),
        ("ST_SegmentizeDumpPoints_UDF", _segmentize_dump_points_arrow_udf, [bytes, float], "BLOB[]"),
        ("ST_LateralOffsetPoints_UDF", _lateral_offset_points_arrow_udf, [bytes, float, float], "BLOB[]"),
        ("ST_ExtractMultiParts_UDF", _extract_multipart_arrow_udf, [bytes, str], "BLOB[]"),
        ("h3_latlng_to_cell_udf", _h3_latlng_to_cell_arrow_udf, [float, float, int], int),
        ("h3_to_parent_udf", _h3_to_parent_arrow_udf, [int, int], int),
        ("h3_to_children_udf", _h3_to_children_arrow_udf, [int, int], "BIGINT[]"),
        ("h3_grid_disk_udf", _h3_grid_disk_arrow_udf, [int, int], "BIGINT[]"),
        ("h3_polygon_wkb_to_cells_udf", _h3_polygon_wkb_to_cells_arrow_udf, [bytes, int], "BIGINT[]"),
        ("h3_to_polygon_wkt", _h3_to_polygon_wkt_arrow_udf, [int], str),
        ("h3_cell_to_lat_udf", _h3_cell_to_lat_arrow_udf, [int], float),
        ("h3_cell_to_lng_udf", _h3_cell_to_lng_arrow_udf, [int], float),
        ("xxh64_int64_udf", _xxh64_int64_arrow_udf, [str], int),
    ]
    for name, fn, params, ret in specs:
        safe_register_udf(conn, name, fn, params, ret, type="arrow", null_handling="special")
