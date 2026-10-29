# tests/reg/valhalla/test_REG_VAL_06_sql_expression.py
# VERSION ID: 01

from core.logic_build_isochrones import get_hull_sql_expression
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal06SqlExpression(ValhallaSuiteMixin, BaseValhallaTest):
    """[REG-VAL-06] Validates DuckDB SQL expression generation for concave and convex hull profiles[cite: 1]."""

    def test_REG_VAL_06_sql_expression_generation(self) -> None:
        config = self.sample_hull_profiles_config()

        sql_concave = get_hull_sql_expression(config, "auto", 10, "geom_cells_3812")
        assert "adaptive_hull_wkb" in sql_concave and "'concave', 0.05, 25.0" in sql_concave

        sql_convex = get_hull_sql_expression(config, "transit", 15, "geom_cells_3812")
        assert sql_convex == "ST_ConvexHull(geom_cells_3812)"