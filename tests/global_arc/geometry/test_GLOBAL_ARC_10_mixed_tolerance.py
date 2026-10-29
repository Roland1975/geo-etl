# tests/global_arc/geometry/test_GLOBAL_ARC_10_mixed_tolerance.py
# VERSION ID: 03

from typing import Any, Dict, Type
import pytest

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from tests.base_test import BaseGeoETLTest
from tests.global_arc.geometry.mixin_geometry import PROCESSOR_MATRIX, GeometrySuiteMixin


class TestGlobalArc10MixedTolerance(GeometrySuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-10] Validates that mixed schemas pass when the overarching 'GEOMETRY' contract is specified."""

    @pytest.mark.parametrize("processor_class, init_args", PROCESSOR_MATRIX)
    def test_GLOBAL_ARC_10_mixed_geometry_tolerance(
        self, processor_class: Type[Any], init_args: Dict[str, Any]
    ) -> None:
        processor_class(self.db, **init_args)
        table_name = self.given_mixed_geom_table()
        enforce_strict_multipart_geometry(self.db, table_name, "geometry", "GEOMETRY")