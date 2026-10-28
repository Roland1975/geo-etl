# tests/mock_config/00_global.py
# VERSION ID: 05

from typing import Any, Dict

WIDE_CUBE_DIMS = [
    "has_bld_residential",
    "is_face_to_secondary",
    "is_facing_road_with_tram",
    "is_facing_road_with_bus",
    "is_park_5_pedestrian"
]

MOCK_CONFIG_FRAGMENT: Dict[str, Any] = {
    "engine.mode": "memory",
    "engine.active_profile": "fair",
    "global.cpu_max_workers": 2,
    "global.io_max_workers": 4,
    "global.spatial_batch_size_cpu": 10,
    "global.spatial_batch_size_io": 10,
    "global.parquet_row_group_size": 100000,
    "engine.max_memory_per_thread": "1GB",
    "engine.max_memory_global": "4GB",
    "global.active_toi": "test_toi",
    "global.toi_name": "test_toi",
    "global.toi_test_toi": [4.34, 50.80, 4.37, 50.82],
    "global.toi": [4.34, 50.80, 4.37, 50.82],
    "global.h3_resolutions": [8, 9, 10],
    "global.active_h3_resolution": 9,
    "global.origin_anchor_h3_resolution": 12,
    "global.segmentize_step_m": 5.0,
    "global.export_parquet": False,
    "global.audit_samples_limit": 2,
    "global.transit_reference_date": "2026-10-13",
    "global.transit_reference_time": "08:00",
    "global.transit_baseline_dir": "data/baselines/transit",
    "global.overture_base_dir": "data/in/overture",

    "global.transit_route_types": {
        "0": {"mode": "tram", "category": "heavy_surface", "stop_label": "stop_tram", "route_label": "route_tram"},
        "1": {"mode": "metro", "category": "heavy_grade_separated", "stop_label": "stop_metro", "route_label": "route_metro"},
        "2": {"mode": "rail", "category": "heavy_national_rail", "stop_label": "stop_rail", "route_label": "route_rail"},
        "3": {"mode": "bus", "category": "surface_bus", "stop_label": "stop_bus", "route_label": "route_bus"}
    },

    "global.cube_division_level": 4,

    "global.cube_theme_dimensions": {
        "addresses_address": ["misc.postcode", "misc.street", "has_name", "division"],
        "base_land_use": ["misc.subtype", "misc.class", "has_name", "division"],
        "base_water": ["misc.class", "misc.subtype", "has_name", "division"],
        "buildings_building": ["misc.subtype", "misc.class", "has_name", "division"],
        "places_place": ["misc.basic_category", "misc.category", "has_name", "division"],
        "transportation_segment": ["misc.class", "misc.subclass", "has_name", "division"],
        "transit_stop": ["misc.operator", "misc.route_type", "has_name", "division"],
        "transit_route": ["misc.operator", "misc.route_type", "has_name", "division"]
    },

    "global.cube_stage_dimensions": {
        "build_division_store": ["hierarchy_level", "subtype", "name"],
        "build_super_entity_store": ["entity_role", "primary_cat", "host_target_type", "match_pass", "division"],
        "build_feature_store": ["theme", "type", "primary_cat", "secondary_cat"],
        "build_isochrone_origins": ["resolution", "domain", "infra_type"],
        "build_isochrones": ["costing", "contour", "is_island"],
        "polyfill_isochrones": ["costing", "contour", "is_island"],
        "smooth_isochrones": ["costing", "contour", "is_island"],
        "assemble_metrics": ["costing", "contour", "metric_domain", "metric_category"],
        "topology_face_to_face": ["subtype", "class", "facing_road_class", "best_pass", "corner_cardinality"],
        "build_context_store_res10": list(WIDE_CUBE_DIMS),
        "build_wide_feature_table_res11": list(WIDE_CUBE_DIMS)
    },

    "global.addresses_address": True,
    "global.buildings_building": True,
    "global.places_place": True,
    "global.transportation_segment": True,
    "global.transit_route": True,
    "global.transit_stop": True,
    "global.base_land_use": True,
    "global.base_water": True,
    "global.base_bathymetry": False,
    "global.base_infrastructure": False,
    "global.base_land": False,
    "global.base_land_cover": False,
    "global.buildings_building_part": False,
    "global.divisions_division": False,
    "global.divisions_division_area": False,
    "global.divisions_division_boundary": False,
    "global.transportation_connector": False,

    "global.routing_profiles": [
        {"mode": "pedestrian", "contour": 5, "origin_res": 9, "target_res": 9},
        {"mode": "auto", "contour": 10, "origin_res": 8, "target_res": 9},
        {"mode": "auto", "contour": 15, "origin_res": 8, "target_res": 9}
    ],
    "dag.execution_order": [
        {"idx": 0, "id": "ingest_overture_transit"},
        {"idx": 10, "id": "build_entity_store"},
        {"idx": 11, "id": "build_entity_clipped_store"},
        {"idx": 12, "id": "filter_entity_store"},
        {"idx": 15, "id": "build_division_store"},
        {"idx": 16, "id": "topology_face_to_face"},
        {"idx": 18, "id": "build_super_entity_store"},
        {"idx": 20, "id": "build_feature_store"},
        {"idx": 30, "id": "build_isochrone_origins"},
        {"idx": 31, "id": "build_isochrones"},
        {"idx": 32, "id": "polyfill_isochrones"},
        {"idx": 33, "id": "smooth_isochrones"},
        {"idx": 40, "id": "compute_metrics"},
        {"idx": 41, "id": "assemble_metrics"},
        {"idx": 51, "id": "build_context_store_res10"},
        {"idx": 52, "id": "build_wide_feature_table_res11"},
        {"idx": 98, "id": "map_res8_cube"},
        {"idx": 99, "id": "reduce_res8_reports"}
    ]
}