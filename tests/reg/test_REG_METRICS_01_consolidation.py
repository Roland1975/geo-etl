# tests/reg/test_REG_METRICS_01_consolidation.py
# VERSION ID: 08

from core.logic_30_compute_metrics import MetricsComputeProcessor
from core.logic_32_assemble_metrics import MetricsAssembleProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegMetrics01Consolidation(BaseGeoETLTest):
    """
    [REG-METRICS-01] & [GLOBAL-ARC-45] Map-Reduce Accessibility Metrics Engine.
    [GLOBAL-ARC-28] & [GLOBAL-ARC-31] Inherits from BaseGeoETLTest.
    """

    def test_REG_METRICS_01_flat_relational_schema(self) -> None:
        """
        [REG-METRICS-01] & [GLOBAL-ARC-45] Validates the EQUI-JOIN on Z-Ordered
        flat relational schemas (valhalla_flat_h3 & Feature Store) without double counting.
        """
        contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_iso = [
            {
                "origin_h3_res10": "111222333::BIGINT",
                "costing": "'pedestrian'",
                "contour": "15",
                "isochrone_h3_cell": "888000111::BIGINT",
                "parent_h3_res9": "999::BIGINT"
            },
            {
                "origin_h3_res10": "111222333::BIGINT",
                "costing": "'pedestrian'",
                "contour": "15",
                "isochrone_h3_cell": "888000222::BIGINT",
                "parent_h3_res9": "999::BIGINT"
            }
        ]
        matrix_path = self.given_parquet("mock_matrix", contract_iso, rows_iso)

        contract_fs = ParquetContractValidator.get_node_schema_contract()
        rows_fs = [
            {"h3_index": "888000111::BIGINT", "entity_id": "'poi_1'", "theme": "'places'", "type": "'place'"},
            {"h3_index": "888000111::BIGINT", "entity_id": "'poi_2'", "theme": "'places'", "type": "'place'"},
            {"h3_index": "888000111::BIGINT", "entity_id": "'bld_1'", "theme": "'buildings'", "type": "'building'"},
            {"h3_index": "888000222::BIGINT", "entity_id": "'poi_2'", "theme": "'places'", "type": "'place'"},
            {"h3_index": "888000222::BIGINT", "entity_id": "'poi_3'", "theme": "'places'", "type": "'place'"},
            {"h3_index": "888000999::BIGINT", "entity_id": "'poi_4'", "theme": "'places'", "type": "'place'"}
        ]
        fs_path = self.given_parquet("mock_fs", contract_fs, rows_fs)

        chunks_dir = self.tmp_path / "chunks"

        processor_map = MetricsComputeProcessor(self.db, config=self.config)
        processor_map.process_metrics(
            matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
            fs_expr=f"read_parquet('{fs_path.as_posix()}')",
            chunks_dir=chunks_dir
        )

        processor_reduce = MetricsAssembleProcessor(self.db)
        processor_reduce.process_reduce(chunks_dir=chunks_dir, output_table_name="out_metrics")

        res = self.db.execute(
            "SELECT accessible_places_count, accessible_transit_stops_count, accessible_buildings_count FROM out_metrics"
        ).fetchone()

        assert res is not None, "Consolidation Violation: Output table is empty."
        count_p, count_t, count_b = res

        assert count_p == 3, f"Double Counting Violation: Expected 3 unique places, got {count_p}."
        assert count_t == 0, f"Expected 0 transit stops, got {count_t}."
        assert count_b == 1, f"Double Counting Violation: Expected 1 unique building, got {count_b}."

    def test_REG_METRICS_01_empty_origins_preserved(self) -> None:
        """
        [REG-METRICS-01] Validates that a valid routed origin intersecting NO POIs
        natively survives the process and defaults to a count of 0.
        """
        contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_iso = [{
            "origin_h3_res10": "999888777::BIGINT",
            "costing": "'pedestrian'",
            "contour": "5",
            "isochrone_h3_cell": "555444333::BIGINT",
            "parent_h3_res9": "999::BIGINT"
        }]
        matrix_path = self.given_parquet("mock_matrix_empty", contract_iso, rows_iso)

        contract_fs = ParquetContractValidator.get_node_schema_contract()
        fs_path = self.given_parquet("mock_fs_empty", contract_fs, rows=[])

        chunks_dir = self.tmp_path / "chunks_empty"

        processor_map = MetricsComputeProcessor(self.db, config=self.config)
        processor_map.process_metrics(
            matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
            fs_expr=f"read_parquet('{fs_path.as_posix()}')",
            chunks_dir=chunks_dir
        )

        processor_reduce = MetricsAssembleProcessor(self.db)
        processor_reduce.process_reduce(chunks_dir=chunks_dir, output_table_name="out_metrics_empty")

        res = self.db.execute("SELECT origin_h3_res10, accessible_places_count FROM out_metrics_empty").fetchone()

        assert res is not None, "Origin Drop Violation: Origin intersecting 0 POIs was erased."
        assert res[1] == 0, f"Empty State Violation: Expected count 0, got {res[1]}."