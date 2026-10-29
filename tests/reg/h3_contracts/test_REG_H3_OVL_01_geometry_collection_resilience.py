# tests/reg/h3_contracts/test_REG_H3_OVL_01_geometry_collection_resilience.py
# VERSION ID: 01

import h3
import shapely.geometry
import shapely.wkb

from core.udfs_matrix import h3_polyfill_udf
from tests.base_test import BaseGeoETLTest
from tests.reg.h3_contracts.mixin_h3_contracts import H3ContractsSuiteMixin


class TestRegH3Ovl01GeometryCollectionResilience(H3ContractsSuiteMixin, BaseGeoETLTest):
    """[REG-H3-OVL-01] Validates that GeometryCollections are unpacked without dropping origins[cite: 1]."""

    def test_REG_H3_OVL_01_geometry_collection_resilience(self) -> None:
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
        wkb_coll = shapely.wkb.dumps(shapely.geometry.GeometryCollection([poly, dangling_line]))

        cells = h3_polyfill_udf(wkb_coll, 9)
        assert len(cells) > 0 and cell_int in cells