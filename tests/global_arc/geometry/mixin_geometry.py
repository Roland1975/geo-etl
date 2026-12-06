# tests/global_arc/geometry/mixin_geometry.py

from typing import Any, Dict, List, Tuple

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_enrich_gtfs_layer_res12 import EnrichGtfsLayerRes12Processor
from core.logic_overture_build_morphology_store import OvertureMorphologyStoreProcessor
from tests.base_test import BaseGeoETLTest

PROCESSOR_MATRIX: List[Tuple[Any, Dict[str, Any], bool]] = [
    (EnrichGtfsLayerRes12Processor, {}, True),
    (BuildDaasIndexRes12Processor, {}, True),
    (OvertureMorphologyStoreProcessor, {}, True),
]


class GeometrySuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-10] & [GLOBAL-ARC-28] Shared mock builder for mixed-geometry tests."""

    def given_mixed_geom_table(self, table_name: str = "mock_mixed_geom") -> str:
        contract = {
            "id": "VARCHAR", "h3_cell": "BIGINT", "geometry": "GEOMETRY('EPSG:3035')",
            "theme": "VARCHAR", "type": "VARCHAR", "version": "INTEGER", "has_name": "BOOLEAN",
            "h3_res8": "BIGINT[]", "misc": "JSON",
        }
        rows = [
            {"id": "'1'", "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"},
            {"id": "'2'", "geometry": "ST_GeomFromText('POINT(0 0)')"},
            {"id": "'3'", "geometry": "ST_GeomFromText('LINESTRING(0 0, 1 1)')"},
        ]
        return self.given_table(table_name, contract, rows)
