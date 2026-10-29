# tests/reg/metrics/test_REG_METRICS_01_multimodal_ventilation.py
# VERSION ID: 01

from core.logic_compute_metrics import MetricsComputeProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegMetrics01MultimodalVentilation(BaseGeoETLTest):
    """[REG-METRICS-01] & [GLOBAL-ARC-45] Validates EQUI-JOIN on Z-Ordered flat schemas and 14-counter ventilation[cite: 1]."""

    def test_REG_METRICS_01_flat_relational_schema_and_multimodal_ventilation(self) -> None:
        contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_iso = [
            {
                "origin_h3_cell": "111222333::BIGINT",
                "costing": "'pedestrian'",
                "contour": "15",
                "isochrone_h3_cell": "888000111::BIGINT",
                "parent_h3_cell": "999::BIGINT",
            },
            {
                "origin_h3_cell": "111222333::BIGINT",
                "costing": "'pedestrian'",
                "contour": "15",
                "isochrone_h3_cell": "888000222::BIGINT",
                "parent_h3_cell": "999::BIGINT",
            },
        ]
        matrix_path = self.given_parquet("mock_matrix", contract_iso, rows_iso)

        contract_fs = ParquetContractValidator.get_node_schema_contract()
        rows_fs = [
            {"h3_index": "888000111::BIGINT", "id": "'f1'", "entity_id": "'poi_1'", "theme": "'places'", "type": "'place'", "primary_cat": "'restaurant'", "secondary_cat": "'cafe'"},
            {"h3_index": "888000111::BIGINT", "id": "'f2'", "entity_id": "'poi_2'", "theme": "'places'", "type": "'place'", "primary_cat": "'restaurant'", "secondary_cat": "'bistro'"},
            {"h3_index": "888000111::BIGINT", "id": "'f3'", "entity_id": "'park_1'", "theme": "'base'", "type": "'land_use'", "primary_cat": "'park'", "secondary_cat": "'park'"},
            {"h3_index": "888000111::BIGINT", "id": "'f4'", "entity_id": "'stop_1'", "theme": "'transit'", "type": "'stop'", "primary_cat": "'STIB'", "secondary_cat": "'stop_tram'"},
            {"h3_index": "888000111::BIGINT", "id": "'f4'", "entity_id": "'stop_1'", "theme": "'transit'", "type": "'stop'", "primary_cat": "'STIB'", "secondary_cat": "'stop_bus'"},
            {"h3_index": "888000111::BIGINT", "id": "'f5'", "entity_id": "'route_1'", "theme": "'transit'", "type": "'route'", "primary_cat": "'STIB'", "secondary_cat": "'route_tram'"},
            {"h3_index": "888000111::BIGINT", "id": "'f6'", "entity_id": "'road_1'", "theme": "'transportation'", "type": "'segment'", "primary_cat": "'primary'", "secondary_cat": "'<NULL>'"},
            {"h3_index": "888000222::BIGINT", "id": "'f7'", "entity_id": "'poi_2'", "theme": "'places'", "type": "'place'", "primary_cat": "'restaurant'", "secondary_cat": "'bistro'"},
            {"h3_index": "888000222::BIGINT", "id": "'f8'", "entity_id": "'poi_3'", "theme": "'places'", "type": "'place'", "primary_cat": "'cafe'", "secondary_cat": "'coffee'"},
            {"h3_index": "888000222::BIGINT", "id": "'f9'", "entity_id": "'route_2'", "theme": "'transit'", "type": "'route'", "primary_cat": "'STIB'", "secondary_cat": "'route_bus'"},
            {"h3_index": "888000222::BIGINT", "id": "'f10'", "entity_id": "'road_2'", "theme": "'transportation'", "type": "'segment'", "primary_cat": "'residential'", "secondary_cat": "'<NULL>'"},
        ]
        fs_path = self.given_parquet("mock_fs", contract_fs, rows_fs)

        processor = MetricsComputeProcessor(self.db, config=self.config)
        try:
            processor.process_metrics(
                matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
                fs_expr=f"read_parquet('{fs_path.as_posix()}')",
                output_table_name="out_metrics",
            )
            res = self.db.execute(
                "SELECT accessible_places_count, accessible_parks_count, accessible_stops_tram_count, "
                "accessible_stops_bus_count, accessible_routes_tram_count, accessible_routes_bus_count, "
                "accessible_roads_primary_count, accessible_roads_residential_count FROM out_metrics"
            ).fetchone()
            assert res == (3, 1, 1, 1, 1, 1, 1, 1)
        finally:
            processor.cleanup()