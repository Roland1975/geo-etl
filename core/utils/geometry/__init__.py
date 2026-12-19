# core/utils/geometry/__init__.py

from core.utils.geometry.halo_envelope import (
    ALLOWED_METRIC_CRS,
    compute_halo_bbox,
    list_perimeter_slugs,
    load_perimeter_spec,
    parse_map_view_overrides,
)
from core.utils.geometry.infra_maps_geojson import (
    build_osm_and_overture_footprints_geojson,
    build_profile_coverage_geojson,
    build_profiles_bboxes_geojson,
    build_toi_perimeters_crescendo_geojson,
)
from core.utils.geometry.toi_country_clip import (
    build_active_countries_sql_in,
    build_effective_toi_polygon_wkt,
    detect_bbox_intersecting_countries,
)

__all__ = [
    "ALLOWED_METRIC_CRS",
    "build_active_countries_sql_in",
    "build_effective_toi_polygon_wkt",
    "build_osm_and_overture_footprints_geojson",
    "build_profile_coverage_geojson",
    "build_profiles_bboxes_geojson",
    "build_toi_perimeters_crescendo_geojson",
    "compute_halo_bbox",
    "detect_bbox_intersecting_countries",
    "list_perimeter_slugs",
    "load_perimeter_spec",
    "parse_map_view_overrides",
]
