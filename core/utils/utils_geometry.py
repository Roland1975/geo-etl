# core/utils/utils_geometry.py

from core.utils.geometry import (
    ALLOWED_METRIC_CRS,
    build_active_countries_sql_in,
    build_effective_toi_polygon_wkt,
    build_osm_and_overture_footprints_geojson,
    build_profile_coverage_geojson,
    build_profiles_bboxes_geojson,
    build_toi_perimeters_crescendo_geojson,
    compute_halo_bbox,
    detect_bbox_intersecting_countries,
    list_perimeter_slugs,
    load_perimeter_spec,
    parse_map_view_overrides,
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
