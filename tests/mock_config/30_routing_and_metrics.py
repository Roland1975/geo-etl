# tests/mock_config/30_routing_and_metrics.py
# VERSION ID: 01

from typing import Any, Dict

MOCK_CONFIG_FRAGMENT: Dict[str, Any] = {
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
    "assemble_metrics.load_compute_metrics_current_run": True
}