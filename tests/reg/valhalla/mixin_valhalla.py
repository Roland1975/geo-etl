# tests/reg/valhalla/mixin_valhalla.py
# VERSION ID: 02

from typing import Any, Dict, Tuple
import shapely.geometry
import shapely.wkb

from tests.base_test import BaseValhallaTest


class ValhallaSuiteMixin(BaseValhallaTest):
    """[REG-VAL-04..06] & [GLOBAL-ARC-28] Shared fixtures for Valhalla routing, origins, and hull tests[cite: 1]."""

    @staticmethod
    def sample_hull_profiles_config() -> Dict[str, Any]:
        return {
            "smooth_isochrones.isochrone_hull_profiles": {
                "auto": {
                    5: {"method": "concave", "ratio": 0.15, "tolerance": 25.0},
                    10: {"method": "concave", "ratio": 0.05, "tolerance": 25.0},
                },
                "transit": {
                    15: {"method": "convex"},
                    30: {"method": "concave", "ratio": 0.05, "tolerance": 25.0},
                },
            }
        }

    @staticmethod
    def build_u_shape_multipolygon() -> Tuple[shapely.geometry.MultiPolygon, bytes]:
        squares = []
        for x in range(650000, 656000, 1000):
            for y in range(660000, 670000, 1000):
                if 652000 <= x < 654000 and y >= 663000:
                    continue
                squares.append(shapely.geometry.box(x, y, x + 1000, y + 1000))
        u_shape = shapely.geometry.MultiPolygon(squares)
        return u_shape, shapely.wkb.dumps(u_shape)