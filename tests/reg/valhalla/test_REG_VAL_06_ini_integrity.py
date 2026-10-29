# tests/reg/valhalla/test_REG_VAL_06_ini_integrity.py
# VERSION ID: 01

from config.settings import CONFIG
from tests.base_test import BaseValhallaTest
from tests.reg.valhalla.mixin_valhalla import ValhallaSuiteMixin


class TestRegVal06IniIntegrity(ValhallaSuiteMixin, BaseValhallaTest):
    """[GLOBAL-ARC-25] & [REG-VAL-06] Verifies that 100% of routing_profiles have matching hull definitions in INI[cite: 1]."""

    def test_REG_VAL_06_ini_configuration_integrity(self) -> None:
        routing_profiles = CONFIG["global.routing_profiles"]
        hull_profiles = CONFIG["smooth_isochrones.isochrone_hull_profiles"]

        for profile in routing_profiles:
            mode, contour = profile["mode"], profile["contour"]
            assert mode in hull_profiles
            assert contour in hull_profiles[mode] or str(contour) in hull_profiles[mode]