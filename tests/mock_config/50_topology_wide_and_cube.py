# tests/mock_config/50_topology_wide_and_cube.py
# VERSION ID: 05

from typing import Any, Dict

WIDE_CUBE_DIMS = [
    "has_bld_residential",
    "is_face_to_secondary",
    "is_facing_road_with_tram",
    "has_orphan_address",
    "has_orphan_poi",
]

MOCK_CONFIG_FRAGMENT: Dict[str, Any] = {
    "topology_face_to_face.enabled": True,
    "topology_face_to_face.depends_on": ["filter_entity_store"],
    "topology_face_to_face.load_filter_entity_store_current_run": True,
    "topology_face_to_face.road_parameters": (
        '{"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}, '
        '"secondary": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}'
    ),

    "build_context_store_res10.enabled": True,
    "build_context_store_res10.depends_on": [
        "filter_entity_store",
        "build_super_entity_store",
        "build_feature_store",
        "polyfill_isochrones",
        "topology_face_to_face"
    ],
    "build_context_store_res10.load_filter_entity_store_current_run": True,
    "build_context_store_res10.load_build_super_entity_store_current_run": True,
    "build_context_store_res10.load_build_feature_store_current_run": True,
    "build_context_store_res10.load_polyfill_isochrones_current_run": True,
    "build_context_store_res10.load_topology_face_to_face_current_run": True,
    "build_context_store_res10.accessibility_targets": [
        "park",
        "college_university",
        "school",
        "hospital",
        "pharmacy",
        "supermarket",
        "restaurant",
        "stop_tram",
        "stop_metro",
        "stop_rail",
        "stop_bus"
    ],
    "build_context_store_res10.cube_dimensions": list(WIDE_CUBE_DIMS),

    "build_wide_feature_table_res11.enabled": True,
    "build_wide_feature_table_res11.depends_on": [
        "filter_entity_store",
        "build_super_entity_store",
        "topology_face_to_face",
        "build_context_store_res10"
    ],
    "build_wide_feature_table_res11.load_filter_entity_store_current_run": True,
    "build_wide_feature_table_res11.load_build_super_entity_store_current_run": True,
    "build_wide_feature_table_res11.load_topology_face_to_face_current_run": True,
    "build_wide_feature_table_res11.load_build_context_store_res10_current_run": True,
    "build_wide_feature_table_res11.only_eligible_res10_cells": True,
    "build_wide_feature_table_res11.cube_dimensions": list(WIDE_CUBE_DIMS),

    "map_res8_cube.enabled": True,
    "map_res8_cube.depends_on": [
        "ingest_overture_transit",
        "build_entity_store",
        "build_entity_clipped_store",
        "filter_entity_store",
        "build_division_store",
        "topology_face_to_face",
        "build_super_entity_store",
        "build_feature_store",
        "build_isochrone_origins",
        "build_isochrones",
        "polyfill_isochrones",
        "smooth_isochrones",
        "assemble_metrics",
        "build_context_store_res10",
        "build_wide_feature_table_res11"
    ],
    "map_res8_cube.load_ingest_overture_transit_current_run": True,
    "map_res8_cube.load_build_entity_store_current_run": True,
    "map_res8_cube.load_build_entity_clipped_store_current_run": True,
    "map_res8_cube.load_filter_entity_store_current_run": True,
    "map_res8_cube.load_build_division_store_current_run": True,
    "map_res8_cube.load_topology_face_to_face_current_run": True,
    "map_res8_cube.load_build_super_entity_store_current_run": True,
    "map_res8_cube.load_build_feature_store_current_run": True,
    "map_res8_cube.load_build_isochrone_origins_current_run": True,
    "map_res8_cube.load_build_isochrones_current_run": True,
    "map_res8_cube.load_polyfill_isochrones_current_run": True,
    "map_res8_cube.load_smooth_isochrones_current_run": True,
    "map_res8_cube.load_assemble_metrics_current_run": True,
    "map_res8_cube.load_build_context_store_res10_current_run": True,
    "map_res8_cube.load_build_wide_feature_table_res11_current_run": True,

    "reduce_res8_reports.enabled": True,
    "reduce_res8_reports.depends_on": ["map_res8_cube"],
    "reduce_res8_reports.load_map_res8_cube_current_run": True,
    "reduce_res8_reports.cell_filter": [],
    "reduce_res8_reports.addresses_report_limit": 500
}