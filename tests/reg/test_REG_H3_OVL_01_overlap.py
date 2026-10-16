# tests/reg/test_REG_H3_OVL_01_overlap.py
# VERSION ID: 08

import duckdb
import pyarrow as pa
import h3
import shapely.geometry
import shapely.wkb
from core.udfs_matrix import h3_polyfill_udf, polyfill_wkb_to_flat_arrow_table


def test_REG_H3_OVL_01_polyfill_flattened(memory_db: duckdb.DuckDBPyConnection) -> None:
    """
    [REG-H3-OVL-01] & [GLOBAL-ARC-49] Zero-UNNEST Flat PyArrow Polyfill Strategy.
    Injects a deliberately thin polygon ("long-tail") crossing the border of a cell
    without covering its centroid. Validates that the cell is captured (100% recall)
    both in `h3_polyfill_udf` and in the 1D PyArrow table transformer `polyfill_wkb_to_flat_arrow_table`.
    """
    ref_lat, ref_lng = 50.8, 4.3
    cell_hex = (
        h3.latlng_to_cell(ref_lat, ref_lng, 9)
        if hasattr(h3, "latlng_to_cell")
        else h3.geo_to_h3(ref_lat, ref_lng, 9)
    )
    cell_int = int(cell_hex, 16)

    boundary = (
        h3.cell_to_boundary(cell_hex)
        if hasattr(h3, "cell_to_boundary")
        else h3.h3_to_geo_boundary(cell_hex)
    )

    pt1 = boundary[0]
    pt2 = boundary[1]

    line = shapely.geometry.LineString([(pt1[1], pt1[0]), (pt2[1], pt2[0])])
    thin_poly = line.buffer(0.0001)
    thin_wkb = shapely.wkb.dumps(thin_poly)

    cells = h3_polyfill_udf(thin_wkb, 9)
    assert cell_int in cells, "[REG-H3-OVL-01] Polyfill Violation: Thin tail polygon missed its host cell."

    arrow_input = pa.Table.from_pydict({
        "origin_h3_cell": [cell_int],
        "costing": ["pedestrian"],
        "contour": [5],
        "geom_wkb_wgs84": [thin_wkb]
    })
    flat_table = polyfill_wkb_to_flat_arrow_table(arrow_input, target_res=9, parent_res=8)
    assert flat_table.num_rows > 0
    assert cell_int in flat_table.column("isochrone_h3_cell").to_pylist()


def test_REG_H3_OVL_01_geometry_collection_resilience() -> None:
    """
    [REG-H3-OVL-01] Validates that GeometryCollections (produced by ST_MakeValid on self-intersecting
    isochrones) and micro-polygons are recursively unpacked and never drop an origin in polyfill_isochrones.
    """
    ref_lat, ref_lng = 50.81, 4.35
    cell_hex = (
        h3.latlng_to_cell(ref_lat, ref_lng, 9)
        if hasattr(h3, "latlng_to_cell")
        else h3.geo_to_h3(ref_lat, ref_lng, 9)
    )
    cell_int = int(cell_hex, 16)

    poly = shapely.geometry.Polygon([
        (4.349, 50.809), (4.351, 50.809), (4.351, 50.811), (4.349, 50.811), (4.349, 50.809)
    ])
    dangling_line = shapely.geometry.LineString([(4.351, 50.811), (4.352, 50.812)])
    geom_coll = shapely.geometry.GeometryCollection([poly, dangling_line])
    wkb_coll = shapely.wkb.dumps(geom_coll)

    cells = h3_polyfill_udf(wkb_coll, 9)
    assert len(cells) > 0, "[REG-H3-OVL-01] GeometryCollection was improperly dropped by h3_polyfill_udf."
    assert cell_int in cells