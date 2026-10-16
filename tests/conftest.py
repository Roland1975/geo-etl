# tests/conftest.py
# VERSION ID: 37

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
    [GLOBAL-ARC-25] & [GLOBAL-ARC-47] Includes the unified hardware profiles, routing constraints,
    elastic RAM, global thematic flags, multi-resolution [8, 9, 10], and the 3-way split
    (build_isochrones, polyfill_isochrones, smooth_isochrones).
    [REG-FLT-SEM-01] Uses <schema>_filter_values coupled with SSOT filter_in.
    """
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
        "global.transit_reference_date": "2026-10-13",
        "global.transit_reference_time": "08:00",
        "global.transit_baseline_dir": "data/baselines/transit",
        "global.overture_base_dir": "data/in/overture",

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
            {"idx": 11, "id": "filter_entity_store"},
            {"idx": 20, "id": "build_feature_store"},
            {"idx": 30, "id": "build_isochrone_origins"},
            {"idx": 31, "id": "build_isochrones"},
            {"idx": 32, "id": "polyfill_isochrones"},
            {"idx": 33, "id": "smooth_isochrones"},
            {"idx": 40, "id": "compute_metrics"},
            {"idx": 41, "id": "assemble_metrics"},
            {"idx": 50, "id": "topology_face_to_face"},
            {"idx": 60, "id": "qa"}
        ],

        "ingest_overture_transit.enabled": True,
        "ingest_overture_transit.overture_release": "2024-04-16",
        "ingest_overture_transit.overture_source_dataset": "overture",

        "build_entity_store.enabled": True,

        "filter_entity_store.enabled": True,
        "filter_entity_store.addresses_address_filter_values": ["*"],
        "filter_entity_store.base_land_use_filter_values": ["residential", "developed", "park"],
        "filter_entity_store.base_water_filter_values": ["river", "canal", "pond"],
        "filter_entity_store.places_place_filter_values": ["cafe", "restaurant"],
        "filter_entity_store.buildings_building_filter_values": ["*"],
        "filter_entity_store.transportation_segment_filter_values": ["primary", "unclassified"],
        "filter_entity_store.transit_stop_filter_values": ["*"],
        "filter_entity_store.transit_route_filter_values": ["*"],
        "filter_entity_store.confidence": 0.7,
        "filter_entity_store.building_min_area_m2": 20.0,
        "filter_entity_store.dedup_h3_resolution": 15,

        "build_feature_store.enabled": True,

        "build_isochrone_origins.enabled": True,
        "build_isochrone_origins.depends_on": ["filter_entity_store"],
        "build_isochrone_origins.load_filter_entity_store_current_run": True,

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

        "assemble_metrics.enabled": True,
        "assemble_metrics.depends_on": ["compute_metrics"],
        "assemble_metrics.load_compute_metrics_current_run": True,

        "topology_face_to_face.enabled": True,
        "topology_face_to_face.road_parameters": '{"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}',

        "qa.enabled": True,
        "qa.run_semantic_matrix": True,
        "qa.run_spatial_analytics": True,
        "qa.run_exploration_queries": True,
        "ui_portal.sample_size": 5
    }