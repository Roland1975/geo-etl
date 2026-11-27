# tests/global_arc/geometry/test_GLOBAL_ARC_10_multipart_rejection.py

from typing import Any, Dict, Type
import pytest

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from tests.base_test import BaseGeoETLTest
from tests.global_arc.geometry.mixin_geometry import PROCESSOR_MATRIX, GeometrySuiteMixin


class TestGlobalArc10MultipartRejection(GeometrySuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-10] Validates that non-compliant mixed geometries are rejected when MULTIPOLYGON is required."""

    @pytest.mark.parametrize("processor_class, init_args, inject_config", PROCESSOR_MATRIX)
    def test_GLOBAL_ARC_10_strict_multipart_rejection(
        self, processor_class: Type[Any], init_args: Dict[str, Any], inject_config: bool
    ) -> None:
        kwargs = {**init_args, "config": self.config} if inject_config else dict(init_args)
        processor_class(self.db, **kwargs)
        table_name = self.given_mixed_geom_table()

        with pytest.raises(ValueError, match=r"\[GLOBAL-ARC-10\]"):
            enforce_strict_multipart_geometry(self.db, table_name, "geometry", "MULTIPOLYGON")