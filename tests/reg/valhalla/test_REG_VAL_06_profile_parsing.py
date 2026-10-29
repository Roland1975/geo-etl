# tests/reg/valhalla/test_REG_VAL_06_profile_parsing.py
# VERSION ID: 01

import pytest

from core.logic_build_isochrones import get_hull_sql_expression
from core.udfs_spatial import parse_hull_profile
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal06ProfileParsing(ValhallaSuiteMixin, BaseValhallaTest):
    """[REG-VAL-06] & [GLOBAL-ARC-25] Validates parametric hull profile parsing and Fail-Fast on missing keys[cite: 1]."""

    def test_REG_VAL_06_profile_parsing(self) -> None:
        config = self.sample_hull_profiles_config()

        p_auto_5 = parse_hull_profile(config, "auto", 5)
        assert p_auto_5["method"] == "concave"
        assert p_auto_5["ratio"] == 0.15 and p_auto_5["tolerance"] == 25.0

        p_transit_15 = parse_hull_profile(config, "transit", 15)
        assert p_transit_15["method"] == "convex"

        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            parse_hull_profile(config, "unknown_mode", 15)

        with pytest.raises(KeyError, match=r"\[GLOBAL-ARC-25\]"):
            parse_hull_profile(config, "auto", 99)

        bad_config = {"smooth_isochrones.isochrone_hull_profiles": {"auto": {5: {"method": "concave"}}}}
        with pytest.raises(KeyError):
            get_hull_sql_expression(bad_config, "auto", 5, "geom_cells_3812")