# tests/reg/h3_contracts/test_REG_H3_OVL_01_polyfill_flattened.py
# VERSION ID: 01

import pyarrow as pa

from core.udfs_matrix import h3_polyfill_udf, polyfill_wkb_to_flat_arrow_table
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Ovl01PolyfillFlattened(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-OVL-01] & [GLOBAL-ARC-49] Zero-UNNEST Flat PyArrow Polyfill Strategy on thin boundary polygons[cite: 1]."""

    def test_REG_H3_OVL_01_polyfill_flattened(self) -> None:
        cell_int, thin_wkb = self.make_thin_border_polygon_wkb()

        cells = h3_polyfill_udf(thin_wkb, 9)
        assert cell_int in cells, "[REG-H3-OVL-01] Polyfill Violation: Thin tail polygon missed its host cell."

        arrow_input = pa.Table.from_pydict({
            "origin_h3_cell": [cell_int],
            "costing": ["pedestrian"],
            "contour": [5],
            "geom_wkb_wgs84": [thin_wkb],
        })
        flat_table = polyfill_wkb_to_flat_arrow_table(arrow_input, target_res=9, parent_res=8)
        assert flat_table.num_rows > 0
        assert cell_int in flat_table.column("isochrone_h3_cell").to_pylist()