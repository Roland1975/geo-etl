# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_29_udf_idempotence.py
# VERSION ID: 06

import pytest

from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestGlobalArc29UdfIdempotence(BaseGeoETLTest):
    """
    [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
    Ensures that registering the same UDF twice on the same connection does not crash the pipeline
    and that registered spatial/H3 UDFs and macros remain callable.
    """

    def test_GLOBAL_ARC_29_udf_idempotence(self) -> None:
        try:
            register_core_spatial_udfs(self.db)
            register_core_spatial_udfs(self.db)
        except Exception as e:
            pytest.fail(f"[GLOBAL-ARC-29] UDF Idempotence Violation. The registrar crashed on consecutive calls: {e}")

        row = self.db.execute(
            "SELECT h3_latlng_to_cell_udf(50.812, 4.355, 12), "
            "h3_to_parent_macro(h3_latlng_to_cell_udf(50.812, 4.355, 12), 9), "
            "xxh64_int64_udf('uccle_idempotence')"
        ).fetchone()
        assert row is not None
        cell_r12, cell_r9, h_val = int(row[0]), int(row[1]), int(row[2])
        assert cell_r12 > 0 and cell_r9 > 0 and cell_r12 != cell_r9 and h_val != 0