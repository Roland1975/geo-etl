# tests/reg/metrics/test_REG_METRICS_01_empty_origins_preserved.py
# VERSION ID: 01

from core.logic_compute_metrics import MetricsComputeProcessor
from core.parquet_contracts import ParquetContractValidator
from tests.base_test import BaseGeoETLTest


class TestRegMetrics01EmptyOriginsPreserved(BaseGeoETLTest):
    """[REG-METRICS-01] Validates that origins intersecting 0 POIs survive with 0 counters[cite: 1]."""

    def test_REG_METRICS_01_empty_origins_preserved(self) -> None:
        contract_iso = ParquetContractValidator.get_flat_h3_schema_contract()
        rows_iso = [{
            "origin_h3_cell": "999888777::BIGINT",
            "costing": "'pedestrian'",
            "contour": "5",
            "isochrone_h3_cell": "555444333::BIGINT",
            "parent_h3_cell": "999::BIGINT",
        }]
        matrix_path = self.given_parquet("mock_matrix_empty", contract_iso, rows_iso)

        contract_fs = ParquetContractValidator.get_node_schema_contract()
        fs_path = self.given_parquet("mock_fs_empty", contract_fs, rows=[])

        processor = MetricsComputeProcessor(self.db, config=self.config)
        try:
            processor.process_metrics(
                matrix_expr=f"read_parquet('{matrix_path.as_posix()}')",
                fs_expr=f"read_parquet('{fs_path.as_posix()}')",
                output_table_name="out_metrics_empty",
            )
            res = self.db.execute(
                "SELECT origin_h3_cell, accessible_places_count, accessible_parks_count, "
                "accessible_stops_tram_count, accessible_roads_primary_count FROM out_metrics_empty"
            ).fetchone()
            assert res is not None and res[1:] == (0, 0, 0, 0)
        finally:
            processor.cleanup()