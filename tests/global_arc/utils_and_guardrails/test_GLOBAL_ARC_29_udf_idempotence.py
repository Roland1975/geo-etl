# tests/global_arc/utils_and_guardrails/test_GLOBAL_ARC_29_udf_idempotence.py
# VERSION ID: 05

import pytest

from core.udfs.udfs_spatial import register_core_spatial_udfs
from tests.base_test import BaseGeoETLTest


class TestGlobalArc29UdfIdempotence(BaseGeoETLTest):
    """
    [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
    Ensures that registering the same UDF twice on the same connection does not crash the pipeline.
    """

    def test_GLOBAL_ARC_29_udf_idempotence(self) -> None:
        try:
            register_core_spatial_udfs(self.db)
            register_core_spatial_udfs(self.db)
        except Exception as e:
            pytest.fail(f"[GLOBAL-ARC-29] UDF Idempotence Violation. The registrar crashed on consecutive calls: {e}")