# tests/global_arc/geometry/test_GLOBAL_ARC_10_mixed_tolerance.py

from typing import Any, Dict, Type
import pytest

from core.audit.utils_assertions import enforce_strict_multipart_geometry
from tests.base_test import BaseGeoETLTest
from tests.global_arc.geometry.mixin_geometry import PROCESSOR_MATRIX, GeometrySuiteMixin


class TestGlobalArc10MixedTolerance(GeometrySuiteMixin, BaseGeoETLTest):
    """[GLOBAL-ARC-10] Validates that mixed schemas pass when the overarching 'GEOMETRY' contract is specified."""

    @pytest.mark.parametrize("processor_class, init_args, inject_config", PROCESSOR_MATRIX)
    def test_GLOBAL_ARC_10_mixed_geometry_tolerance(
        self, processor_class: Type[Any], init_args: Dict[str, Any], inject_config: bool
    ) -> None:
        kwargs = {**init_args, "config": self.config} if inject_config else dict(init_args)
        processor_class(self.db, **kwargs)
        table_name = self.given_mixed_geom_table()
        enforce_strict_multipart_geometry(self.db, table_name, "geometry", "GEOMETRY")
        self.assert_count(table_name, 3)
        geom_types = {
            r[0] for r in self.db.execute(f"SELECT DISTINCT ST_GeometryType(geometry) FROM {table_name}").fetchall()
        }
        assert geom_types == {"POLYGON", "POINT", "LINESTRING"}