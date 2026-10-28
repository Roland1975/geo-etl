# tests/mock_config/10_entity_and_divisions.py
# VERSION ID: 03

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
    "filter_entity_store.base_land_use_filter_values": [
        "residential", "developed", "park", "recreation", "protected", "nature_reserve", "garden"
    ],
    "filter_entity_store.base_water_filter_values": ["river", "canal", "pond"],
    "filter_entity_store.places_place_filter_values": [
        "cafe", "restaurant", "pharmacy", "pharmacy_and_drug_store", "doctors_office",
        "school", "college_university", "park", "nature_reserve"
    ],
    "filter_entity_store.buildings_building_filter_values": ["*"],
    "filter_entity_store.transportation_segment_filter_values": [
        "primary", "secondary", "tertiary", "residential", "unclassified", "living_street", "pedestrian"
    ],
    "filter_entity_store.transit_stop_filter_values": ["*"],
    "filter_entity_store.transit_route_filter_values": ["*"],
    "filter_entity_store.confidence": 0.7,
    "filter_entity_store.dedup_h3_resolution": 15,

    "build_division_store.enabled": True,
    "build_division_store.depends_on": ["ingest_overture_transit"],
    "build_division_store.load_ingest_overture_transit_current_run": True,
    "build_division_store.point_fallback_buffer_m": 25.0,

    "build_super_entity_store.enabled": True,
    "build_super_entity_store.depends_on": [
        "filter_entity_store",
        "build_division_store",
        "topology_face_to_face"
    ],
    "build_super_entity_store.load_filter_entity_store_current_run": True,
    "build_super_entity_store.load_build_division_store_current_run": True,
    "build_super_entity_store.load_topology_face_to_face_current_run": True,
    "build_super_entity_store.matching_radii_m": {
        "pass2_meta_building_m": 10.0,
        "pass2_meta_land_use_m": 15.0,
        "pass3_strict_proximity_m": 3.0
    },
    "build_super_entity_store.scoring_weights": {
        "pass1_containment_tol_m": 0.05,
        "pass1_min_score": 0.95,
        "pass3_min_score": 0.78,
        "domain_match_score": 0.92,
        "hosting_compat_score": 0.85,
        "house_number_bonus": 0.10,
        "anomaly_low_score_threshold": 0.75
    },
    "build_super_entity_store.lexical_similarity_threshold": 0.82,
    "build_super_entity_store.street_prefixes_fr_nl": [
        "rue", "avenue", "av", "chaussee", "ch", "boulevard", "bd", "bld",
        "place", "pl", "dreve", "square", "sq", "allee", "clos", "cite",
        "parc", "route", "chemin", "venelle", "impasse", "quai", "pont",
        "galerie", "passage", "parvis", "montee", "sentier", "voie", "cour",
        "esplanade", "steenweg op", "steenweg naar", "kleine", "grote",
        "oude", "nieuwe", "sint", "st", "saint", "sainte"
    ],
    "build_super_entity_store.street_suffixes_nl": [
        "straat", "laan", "steenweg", "weg", "plein", "dreef", "kaai",
        "vest", "markt", "berg", "dal", "park", "hof", "gang", "oord",
        "brug", "poort", "lei", "baan", "pad"
    ],
    "build_super_entity_store.semantic_fusion_domains": {
        "EDUCATION": ["education", "school", "elementary_school", "middle_school", "high_school", "college_university", "preschool", "place_of_learning", "specialty_school", "campus_building", "educational_facility"],
        "MEDICAL": ["medical", "hospital", "outpatient_care_facility", "health_care", "specialized_health_care", "physical_medicine_and_rehabilitation", "behavioral_or_mental_health_clinic", "pediatric_clinic", "urgent_care_clinic"],
        "PARK_NATURE": ["park", "recreation", "protected", "nature_reserve", "garden", "horticulture", "allotments", "cemetery", "playground", "public_plaza"],
        "SPORT_RECREATION": ["sport_or_fitness_facility", "gym", "fitness_studio", "sport_or_recreation_club", "sports_and_recreation", "stadium_arena", "swimming_pool", "sport_court", "sport_field", "entertainment"],
        "RELIGIOUS": ["religious", "christian_place_of_worship", "muslim_place_of_worship", "jewish_place_of_worship"],
        "CIVIC_CULTURE": ["civic", "government_office", "post_office", "library", "museum", "theatre_venue", "cultural_center", "community_center", "art_gallery"],
        "TRANSPORT_HUB": ["transportation", "train_station", "metro_station", "bus_station", "parking"]
    },
    "build_super_entity_store.semantic_hosting_categories": [
        "restaurant", "casual_eatery", "fast_food_restaurant", "cafe", "bar",
        "food_and_beverage_store", "convenience_store", "fashion_and_apparel_store",
        "hardware_home_and_garden_store", "pharmacy", "pharmacy_and_drug_store",
        "diagnostics_imaging_or_lab_service", "doctors_office", "dental_clinic",
        "doctor", "vision_or_eye_care_clinic", "primary_care_or_general_clinic",
        "bank_or_credit_union", "financial_service", "personal_or_beauty_service",
        "wellness_service", "family_service", "gas_station", "hotel", "lodging",
        "professional_service", "real_estate_service", "corporate_or_business_office"
    ],

    "build_feature_store.enabled": True,
    "build_feature_store.depends_on": ["build_super_entity_store", "filter_entity_store"],
    "build_feature_store.load_build_super_entity_store_current_run": True,
    "build_feature_store.load_filter_entity_store_current_run": True
}