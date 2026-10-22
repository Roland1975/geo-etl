# tests/conftest.py
# VERSION ID: 43

import pytest
import duckdb
from typing import Dict, Any, Generator


@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(":memory:")
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()


def get_mock_config() -> Dict[str, Any]:
    """
    Provides a globally compliant StrictConfig mock utilizing the immutable primary key 'id' nomenclature.
    [GLOBAL-ARC-25], [REG-WIDE-01] & [TOOL-STATS-01] Includes the unified hardware profiles, routing constraints,
    build_entity_clipped_store (idx 11), filter_entity_store (idx 12), build_division_store (idx 15),
    build_context_store_res10 (idx 51), build_wide_feature_table_res11 (idx 52),
    and terminal OLAP stages map_res8_cube (idx 98) / reduce_res8_reports (idx 99).
    """
    wide_cube_dims = [
        "has_bld_residential",
        "is_face_to_secondary",
        "is_facing_road_with_tram",
        "is_facing_road_with_bus",
        "is_park_5_pedestrian"
    ]
    return {
        "engine.mode": "memory",
        "engine.active_profile": "fair",
        "global.cpu_max_workers": 2,
        "global.io_max_workers": 4,
        "global.spatial_batch_size_cpu": 10,
        "global.spatial_batch_size_io": 10,
        "global.parquet_row_group_size": 100000,
        "engine.max_memory_per_thread": "1GB",
        "engine.max_memory_global": "4GB",
        "global.toi_name": "test_toi",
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

        "global.cube_theme_dimensions": {
            "addresses_address": ["misc.postcode", "misc.street"],
            "base_land_use": ["misc.subtype", "misc.class"],
            "base_water": ["misc.class", "misc.subtype"],
            "buildings_building": ["misc.subtype", "misc.class"],
            "places_place": ["misc.basic_category", "misc.category"],
            "transportation_segment": ["misc.class", "misc.subclass"],
            "transit_stop": ["misc.operator", "misc.route_type"],
            "transit_route": ["misc.operator", "misc.route_type"]
        },

        "global.cube_stage_dimensions": {
            "build_division_store": ["hierarchy_level", "subtype", "name"],
            "build_feature_store": ["theme", "type", "primary_cat", "secondary_cat"],
            "build_isochrone_origins": ["resolution", "domain", "infra_type"],
            "build_isochrones": ["costing", "contour", "is_island"],
            "polyfill_isochrones": ["costing", "contour", "is_island"],
            "smooth_isochrones": ["costing", "contour", "is_island"],
            "assemble_metrics": ["costing", "contour", "metric_domain", "metric_category"],
            "topology_face_to_face": ["subtype", "class", "facing_road_class", "best_pass", "corner_cardinality"],
            "build_context_store_res10": list(wide_cube_dims),
            "build_wide_feature_table_res11": list(wide_cube_dims)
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
            {"idx": 20, "id": "build_feature_store"},
            {"idx": 30, "id": "build_isochrone_origins"},
            {"idx": 31, "id": "build_isochrones"},
            {"idx": 32, "id": "polyfill_isochrones"},
            {"idx": 33, "id": "smooth_isochrones"},
            {"idx": 40, "id": "compute_metrics"},
            {"idx": 41, "id": "assemble_metrics"},
            {"idx": 50, "id": "topology_face_to_face"},
            {"idx": 51, "id": "build_context_store_res10"},
            {"idx": 52, "id": "build_wide_feature_table_res11"},
            {"idx": 98, "id": "map_res8_cube"},
            {"idx": 99, "id": "reduce_res8_reports"}
        ],

        "ingest_overture_transit.enabled": True,
        "ingest_overture_transit.overture_release": "2026-10-21.0",
        "ingest_overture_transit.overture_source_dataset": "overture",
        "ingest_overture_transit.divisions_division": True,
        "ingest_overture_transit.divisions_division_area": True,

        "build_entity_store.enabled": True,
        "build_entity_store.building_min_area_m2": 20.0,
        "build_entity_store.simplify_tolerance_m": 0.25,

        "build_entity_clipped_store.enabled": True,
        "build_entity_clipped_store.depends_on": ["build_entity_store"],
        "build_entity_clipped_store.load_build_entity_store_current_run": True,

        "filter_entity_store.enabled": True,
        "filter_entity_store.depends_on": ["build_entity_clipped_store"],
        "filter_entity_store.load_build_entity_clipped_store_current_run": True,
        "filter_entity_store.addresses_address_filter_values": ["*"],
        "filter_entity_store.base_land_use_filter_values": ["residential", "developed", "park"],
        "filter_entity_store.base_water_filter_values": ["river", "canal", "pond"],
        "filter_entity_store.places_place_filter_values": ["cafe", "restaurant"],
        "filter_entity_store.buildings_building_filter_values": ["*"],
        "filter_entity_store.transportation_segment_filter_values": ["primary", "unclassified"],
        "filter_entity_store.transit_stop_filter_values": ["*"],
        "filter_entity_store.transit_route_filter_values": ["*"],
        "filter_entity_store.confidence": 0.7,
        "filter_entity_store.dedup_h3_resolution": 15,

        "build_division_store.enabled": True,
        "build_division_store.depends_on": ["ingest_overture_transit"],
        "build_division_store.load_ingest_overture_transit_current_run": True,
        "build_division_store.point_fallback_buffer_m": 25.0,

        "build_feature_store.enabled": True,

        "build_isochrone_origins.enabled": True,
        "build_isochrone_origins.depends_on": ["filter_entity_store"],
        "build_isochrone_origins.load_filter_entity_store_current_run": True,
        "build_isochrone_origins.max_anchor_ring": 35,

        "build_isochrones.enabled": True,
        "build_isochrones.qa_role": "isochrone_raw",
        "build_isochrones.depends_on": ["filter_entity_store", "build_isochrone_origins"],
        "build_isochrones.load_filter_entity_store_current_run": True,
        "build_isochrones.load_build_isochrone_origins_current_run": True,
        "build_isochrones.valhalla_api_url": "http://localhost:8002",
        "build_isochrones.valhalla_timeout_sec": 30,
        "build_isochrones.island_area_ratio_thresholds": '{"pedestrian": 0.1, "bicycle": 0.1, "auto": 0.1, "transit": 0.1}',
        "build_isochrones.isochrone_smoothing_profiles": {},
        "build_isochrones.habitable_roads_classes": ["primary", "secondary", "residential"],

        "polyfill_isochrones.enabled": True,
        "polyfill_isochrones.qa_role": "coverage_matrix",
        "polyfill_isochrones.depends_on": ["build_isochrones"],
        "polyfill_isochrones.load_build_isochrones_current_run": True,

        "smooth_isochrones.enabled": True,
        "smooth_isochrones.qa_role": "isochrone_smoothing",
        "smooth_isochrones.depends_on": ["polyfill_isochrones"],
        "smooth_isochrones.load_polyfill_isochrones_current_run": True,
        "smooth_isochrones.origin_window_size": 50,
        "smooth_isochrones.isochrone_hull_profiles": {
            "pedestrian": {
                5: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                15: {"method": "concave", "ratio": 0.15, "tolerance": 15.0}
            },
            "auto": {
                5: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                10: {"method": "concave", "ratio": 0.2, "tolerance": 0.001},
                15: {"method": "concave", "ratio": 0.2, "tolerance": 0.001}
            }
        },

        "compute_metrics.enabled": True,
        "compute_metrics.depends_on": ["build_feature_store", "polyfill_isochrones"],
        "compute_metrics.load_build_feature_store_current_run": True,
        "compute_metrics.load_polyfill_isochrones_current_run": True,
        "compute_metrics.included_schemas": [
            "places_place",
            "base_land_use",
            "transportation_segment",
            "transit_stop",
            "transit_route"
        ],

        "assemble_metrics.enabled": True,
        "assemble_metrics.depends_on": ["compute_metrics"],
        "assemble_metrics.load_compute_metrics_current_run": True,

        "topology_face_to_face.enabled": True,
        "topology_face_to_face.road_parameters": '{"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}',

        "build_context_store_res10.enabled": True,
        "build_context_store_res10.depends_on": [
            "filter_entity_store",
            "build_feature_store",
            "polyfill_isochrones",
            "topology_face_to_face"
        ],
        "build_context_store_res10.load_filter_entity_store_current_run": True,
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
        "build_context_store_res10.cube_dimensions": list(wide_cube_dims),

        "build_wide_feature_table_res11.enabled": True,
        "build_wide_feature_table_res11.depends_on": [
            "filter_entity_store",
            "topology_face_to_face",
            "build_context_store_res10"
        ],
        "build_wide_feature_table_res11.load_filter_entity_store_current_run": True,
        "build_wide_feature_table_res11.load_topology_face_to_face_current_run": True,
        "build_wide_feature_table_res11.load_build_context_store_res10_current_run": True,
        "build_wide_feature_table_res11.only_eligible_res10_cells": True,
        "build_wide_feature_table_res11.cube_dimensions": list(wide_cube_dims),

        "map_res8_cube.enabled": True,
        "map_res8_cube.depends_on": [
            "ingest_overture_transit",
            "build_entity_store",
            "build_entity_clipped_store",
            "filter_entity_store",
            "build_division_store",
            "build_feature_store",
            "build_isochrone_origins",
            "build_isochrones",
            "polyfill_isochrones",
            "smooth_isochrones",
            "assemble_metrics",
            "topology_face_to_face",
            "build_context_store_res10",
            "build_wide_feature_table_res11"
        ],
        "map_res8_cube.load_ingest_overture_transit_current_run": True,
        "map_res8_cube.load_build_entity_store_current_run": True,
        "map_res8_cube.load_build_entity_clipped_store_current_run": True,
        "map_res8_cube.load_filter_entity_store_current_run": True,
        "map_res8_cube.load_build_division_store_current_run": True,
        "map_res8_cube.load_build_feature_store_current_run": True,
        "map_res8_cube.load_build_isochrone_origins_current_run": True,
        "map_res8_cube.load_build_isochrones_current_run": True,
        "map_res8_cube.load_polyfill_isochrones_current_run": True,
        "map_res8_cube.load_smooth_isochrones_current_run": True,
        "map_res8_cube.load_assemble_metrics_current_run": True,
        "map_res8_cube.load_topology_face_to_face_current_run": True,
        "map_res8_cube.load_build_context_store_res10_current_run": True,
        "map_res8_cube.load_build_wide_feature_table_res11_current_run": True,

        "reduce_res8_reports.enabled": True,
        "reduce_res8_reports.depends_on": ["map_res8_cube"],
        "reduce_res8_reports.load_map_res8_cube_current_run": True,
        "reduce_res8_reports.cell_filter": []
    }