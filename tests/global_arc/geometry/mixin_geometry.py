# tests/global_arc/geometry/mixin_geometry.py
# VERSION ID: 03

from core.logic_build_daas_index_res12 import BuildDaasIndexRes12Processor
from core.logic_build_entity_store import SpatialIndexingProcessor
from core.logic_compute_local_nuisances_res12 import ComputeLocalNuisancesRes12Processor
from core.logic_filter_entity_store import SemanticFilteringProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest
from tests.conftest import get_mock_config

PROCESSOR_MATRIX = [
    (SpatialIndexingProcessor, {"toi_bbox": [0.0, 0.0, 0.0, 0.0], "h3_resolutions": [8], "segmentize_step_m": 5.0}),
    (SemanticFilteringProcessor, {}),
    (ComputeLocalNuisancesRes12Processor, {"config": get_mock_config()}),
    (BuildDaasIndexRes12Processor, {"config": get_mock_config()}),
]


class GeometrySuiteMixin(BaseGeoETLTest):
    """[GLOBAL-ARC-10] & [GLOBAL-ARC-28] Shared mock builder for mixed-geometry tests."""

    def given_mixed_geom_table(self, table_name: str = "mock_mixed_geom") -> str:
        contract = ParquetContractValidator.get_master_schema_contract([8], include_siblings=False)
        rows = [
            {"id": "'1'", "geometry": "ST_GeomFromText('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))')"},
            {"id": "'2'", "geometry": "ST_GeomFromText('POINT(0 0)')"},
            {"id": "'3'", "geometry": "ST_GeomFromText('LINESTRING(0 0, 1 1)')"},
        ]
        return self.given_table(table_name, contract, rows)
