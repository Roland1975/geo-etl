# tests/conftest.py
# VERSION ID: 33

import pytest
import duckdb
from typing import Dict, Any, Generator


@pytest.fixture
def memory_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Provides a fresh isolated in-memory catalog with spatial extension."""
    conn = duckdb.connect(':memory:')
    conn.execute("INSTALL spatial; LOAD spatial;")
    yield conn
    conn.close()


def get_mock_config() -> Dict[str, Any]:
    """
    Provides a globally compliant StrictConfig mock utilizing the new DAG alias naming.
    [GLOBAL-ARC-25] & [GLOBAL-ARC-47] Includes the unified hardware profiles, routing constraints,
    elastic RAM, and the 3-way split (Alias 25, Alias 26, Alias 27).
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
        "global.segmentize_step_m": 5.0,
        "global.export_parquet": False,
        "global.transit_baseline_dir": "data/baselines/transit",
        "global.overture_base_dir": "data/in/overture",
        "global.routing_profiles": [
            {"mode": "pedestrian", "contour": 5, "origin_res": 10, "target_res": 10},
            {"mode": "auto", "contour": 10, "origin_res": 10, "target_res": 10},
            {"mode": "auto", "contour": 15, "origin_res": 10, "target_res": 10}
        ],
        "dag.execution_order": [
            "alias_05__ingest_overture_transit",
            "alias_10__build_entity_store",
            "alias_15__filter_entity_store",
            "alias_20__build_feature_store",
            "alias_22__build_isochrone_origins",
            "alias_25__build_isochrones",
            "alias_26__polyfill_isochrones",
            "alias_27__smooth_isochrones",
            "alias_30__compute_metrics",
            "alias_32__assemble_metrics",
            "alias_35__topology_face_to_face",
            "alias_40__qa"
        ],

        "alias_05__ingest_overture_transit.enabled": True,
        "alias_05__ingest_overture_transit.overture_release": "2024-04-16",
        "alias_05__ingest_overture_transit.overture_source_dataset": "overture",
        "alias_05__ingest_overture_transit.places_place": True,
        "alias_05__ingest_overture_transit.buildings_building": True,
        "alias_05__ingest_overture_transit.transportation_segment": True,

        "alias_10__build_entity_store.enabled": True,
        "alias_10__build_entity_store.places_place": True,
        "alias_10__build_entity_store.buildings_building": True,
        "alias_10__build_entity_store.transportation_segment": True,

        "alias_15__filter_entity_store.enabled": True,
        "alias_15__filter_entity_store.places_place": True,
        "alias_15__filter_entity_store.buildings_building": True,
        "alias_15__filter_entity_store.transportation_segment": True,
        "alias_15__filter_entity_store.addresses_address_filter_values": ["*"],
        "alias_15__filter_entity_store.base_land_use_filter_values": ["residential", "developed", "park"],
        "alias_15__filter_entity_store.base_water_filter_values": ["river", "canal", "pond"],
        "alias_15__filter_entity_store.places_place_filter_values": ["cafe", "restaurant"],
        "alias_15__filter_entity_store.buildings_building_filter_values": ["*"],
        "alias_15__filter_entity_store.transportation_segment_filter_values": ["primary", "unclassified"],
        "alias_15__filter_entity_store.transit_stop_filter_values": ["*"],
        "alias_15__filter_entity_store.transit_route_filter_values": ["*"],
        "alias_15__filter_entity_store.confidence": 0.7,
        "alias_15__filter_entity_store.building_min_area_m2": 20.0,
        "alias_15__filter_entity_store.dedup_h3_resolution": 15,

        "alias_20__build_feature_store.enabled": True,
        "alias_20__build_feature_store.target_resolutions": [9, 10],
        "alias_20__build_feature_store.places_place": True,
        "alias_20__build_feature_store.buildings_building": True,

        "alias_22__build_isochrone_origins.enabled": True,
        "alias_22__build_isochrone_origins.depends_on": ["alias_15__filter_entity_store"],
        "alias_22__build_isochrone_origins.load_alias_15__filter_entity_store_current_run": True,

        "alias_25__build_isochrones.enabled": True,
        "alias_25__build_isochrones.qa_role": "isochrone_raw",
        "alias_25__build_isochrones.depends_on": ["alias_15__filter_entity_store", "alias_22__build_isochrone_origins"],
        "alias_25__build_isochrones.load_alias_15__filter_entity_store_current_run": True,
        "alias_25__build_isochrones.load_alias_22__build_isochrone_origins_current_run": True,
        "alias_25__build_isochrones.valhalla_api_url": "http://localhost:8002",
        "alias_25__build_isochrones.valhalla_timeout_sec": 30,
        "alias_25__build_isochrones.island_area_ratio_thresholds": '{"pedestrian": 0.1, "bicycle": 0.1, "auto": 0.1, "transit": 0.1}',
        "alias_25__build_isochrones.isochrone_smoothing_profiles": {},
        "alias_25__build_isochrones.isochrone_hull_profiles": {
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
        "alias_25__build_isochrones.habitable_roads_classes": ["primary", "secondary", "residential"],

        "alias_26__polyfill_isochrones.enabled": True,
        "alias_26__polyfill_isochrones.qa_role": "coverage_matrix",
        "alias_26__polyfill_isochrones.depends_on": ["alias_25__build_isochrones"],
        "alias_26__polyfill_isochrones.load_alias_25__build_isochrones_current_run": True,

        "alias_27__smooth_isochrones.enabled": True,
        "alias_27__smooth_isochrones.qa_role": "isochrone_smoothing",
        "alias_27__smooth_isochrones.depends_on": ["alias_26__polyfill_isochrones"],
        "alias_27__smooth_isochrones.load_alias_26__polyfill_isochrones_current_run": True,
        "alias_27__smooth_isochrones.isochrone_hull_profiles": {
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

        "alias_30__compute_metrics.enabled": True,
        "alias_30__compute_metrics.depends_on": ["alias_20__build_feature_store", "alias_26__polyfill_isochrones"],
        "alias_30__compute_metrics.load_alias_20__build_feature_store_current_run": True,
        "alias_30__compute_metrics.load_alias_26__polyfill_isochrones_current_run": True,

        "alias_32__assemble_metrics.enabled": True,
        "alias_32__assemble_metrics.depends_on": ["alias_30__compute_metrics"],
        "alias_32__assemble_metrics.load_alias_30__compute_metrics_current_run": True,

        "alias_35__topology_face_to_face.enabled": True,
        "alias_35__topology_face_to_face.road_parameters": '{"residential": {"distances": [3.0], "active_passes": [1], "seg": 5.0}}',

        "alias_40__qa.enabled": True,
        "alias_40__qa.run_semantic_matrix": True,
        "alias_40__qa.run_spatial_analytics": True,
        "alias_40__qa.run_exploration_queries": True,
        "ui_portal.sample_size": 5
    }