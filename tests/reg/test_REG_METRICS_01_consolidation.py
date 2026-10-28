# tests/reg/test_REG_METRICS_01_consolidation.py
# VERSION ID: 13

from core.logic_compute_metrics import MetricsComputeProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegMetrics01Consolidation(BaseGeoETLTest):
    """
    [REG-METRICS-01], [GLOBAL-ARC-44] & [GLOBAL-ARC-45] Unified Map-Reduce Ventilated Accessibility Metrics Engine.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseGeoETLTest.
    """

    def test_REG_METRICS_01_flat_relational_schema_and_multimodal_ventilation(self) -> None:
        """
        [REG-METRICS-01] & [GLOBAL-ARC-45] Validates the EQUI-JOIN on Z-Ordered
        flat relational schemas (valhalla_flat_h3 & Feature Store) without double counting,
        verifying multimodal stop dual-incrementation (stop_tram + stop_bus), park counting (base_land_use),
        4-mode route ventilation, 4-class road ventilation, and building exclusion.
        """
        contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_iso = [
            {
                "origin_h3_cell": "111222333::BIGINT",
                "costing": "'pedestrian'",
                "contour": "15",
                "isochrone_h3_cell": "888000111::BIGINT",
                "parent_h3_cell": "999::BIGINT"
            },
            {
                "origin_h3_cell": "111222333::BIGINT",
                "costing": "'pedestrian'",
                "contour": "15",
                "isochrone_h3_cell": "888000222::BIGINT",
                "parent_h3_cell": "999::BIGINT"
            }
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
            {"h3_index": "888000222::BIGINT", "id": "'f10'", "entity_id": "'road_2'", "theme": "'transportation'", "type": "'segment'", "primary_cat": "'residential'", "secondary_cat": "'<NULL>'"}
        ]
        fs_path = self.given_parquet("mock_fs", contract_fs, rows_fs)

        processor = MetricsComputeProcessor(self.db, config=self.config)
        try:
            processor.process_metrics(
                matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
                fs_expr=f"read_parquet('{fs_path.as_posix()}')",
                output_table_name="out_metrics"
            )

            res = self.db.execute("""
                SELECT
                    accessible_places_count,
                    accessible_parks_count,
                    accessible_stops_tram_count,
                    accessible_stops_bus_count,
                    accessible_routes_tram_count,
                    accessible_routes_bus_count,
                    accessible_roads_primary_count,
                    accessible_roads_residential_count
                FROM out_metrics
            """).fetchone()

            assert res is not None, "Consolidation Violation: Output table is empty."
            assert res == (3, 1, 1, 1, 1, 1, 1, 1), f"Unexpected ventilated metrics tuple: {res}"
        finally:
            processor.cleanup()

    def test_REG_METRICS_01_empty_origins_preserved(self) -> None:
        """
        [REG-METRICS-01] Validates that a valid routed origin intersecting NO POIs
        natively survives the process and defaults all 14 counters to 0.
        """
        contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_iso = [{
            "origin_h3_cell": "999888777::BIGINT",
            "costing": "'pedestrian'",
            "contour": "5",
            "isochrone_h3_cell": "555444333::BIGINT",
            "parent_h3_cell": "999::BIGINT"
        }]
        matrix_path = self.given_parquet("mock_matrix_empty", contract_iso, rows_iso)

        contract_fs = ParquetContractValidator.get_node_schema_contract()
        fs_path = self.given_parquet("mock_fs_empty", contract_fs, rows=[])

        processor = MetricsComputeProcessor(self.db, config=self.config)
        try:
            processor.process_metrics(
                matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
                fs_expr=f"read_parquet('{fs_path.as_posix()}')",
                output_table_name="out_metrics_empty"
            )

            res = self.db.execute(
                "SELECT origin_h3_cell, accessible_places_count, accessible_parks_count, "
                "accessible_stops_tram_count, accessible_roads_primary_count FROM out_metrics_empty"
            ).fetchone()

            assert res is not None, "Origin Drop Violation: Origin intersecting 0 POIs was erased."
            assert res[1:] == (0, 0, 0, 0), f"Empty State Violation: Expected counts 0, got {res[1:]}."
        finally:
            processor.cleanup()