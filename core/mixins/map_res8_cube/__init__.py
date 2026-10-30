# core/mixins/map_res8_cube/__init__.py
# VERSION ID: 01

from core.mixins.map_res8_cube.mixin_cube_discovery import CubeDiscoveryMixin
from core.mixins.map_res8_cube.mixin_cube_init import CubeInitMixin
from core.mixins.map_res8_cube.mixin_cube_routing_topo import (
    H3_AREA_KM2,
    CubeRoutingTopoMixin,
)
from core.mixins.map_res8_cube.mixin_cube_super_wide import CubeSuperWideMapperMixin
from core.mixins.map_res8_cube.mixin_cube_thematic import CubeThematicMapperMixin


class CubeStageMapperMixin(
    CubeSuperWideMapperMixin,
    CubeDiscoveryMixin,
    CubeInitMixin,
    CubeRoutingTopoMixin,
):
    """[TOOL-STATS-01] & [GLOBAL-ARC-31] Analytical stage mappers mixin for Res8CubeMapProcessor[cite: 1]."""


__all__ = [
    "H3_AREA_KM2",
    "CubeDiscoveryMixin",
    "CubeInitMixin",
    "CubeRoutingTopoMixin",
    "CubeSuperWideMapperMixin",
    "CubeStageMapperMixin",
    "CubeThematicMapperMixin",
]