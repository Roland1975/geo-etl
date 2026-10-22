# tests/mock_config/10_entity_and_divisions.py
# VERSION ID: 01

from typing import Any, Dict

MOCK_CONFIG_FRAGMENT: Dict[str, Any] = {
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

    "build_feature_store.enabled": True
}