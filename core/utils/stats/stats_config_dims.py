# core/utils/stats/stats_config_dims.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from config.settings import CONFIG

DEFAULT_RESOLUTION: int = int(CONFIG["global.active_h3_resolution"])

ENTITY_STAGE_IDS: List[str] = [
    "ingest_overture_transit",
    "build_entity_store",
    "build_entity_clipped_store",
    "filter_entity_store",
]
ENTITY_STAGES: List[str] = list(ENTITY_STAGE_IDS)

SUPER_ENTITY_ANOMALY_TYPES: Tuple[str, ...] = (
    "EMPTY_H3_ARRAY",
    "ADDRESS_MISSING_STREET_OR_NUMBER",
    "HABITED_BUILDING_ISOLATED_ROAD",
    "MISSING_DIVISION_LOCALITY",
    "LOW_LEXICAL_SCORE_MATCH",
)

METRIC_COLUMN_DOMAINS: List[Tuple[str, str, str]] = [
    ("accessible_places_count", "places", "places_all"),
    ("accessible_parks_count", "parks", "parks_all"),
    ("accessible_stops_tram_count", "transit_stops", "stop_tram"),
    ("accessible_stops_bus_count", "transit_stops", "stop_bus"),
    ("accessible_stops_metro_count", "transit_stops", "stop_metro"),
    ("accessible_stops_rail_count", "transit_stops", "stop_rail"),
    ("accessible_routes_tram_count", "transit_routes", "route_tram"),
    ("accessible_routes_bus_count", "transit_routes", "route_bus"),
    ("accessible_routes_metro_count", "transit_routes", "route_metro"),
    ("accessible_routes_rail_count", "transit_routes", "route_rail"),
    ("accessible_roads_primary_count", "roads", "primary"),
    ("accessible_roads_secondary_count", "roads", "secondary"),
    ("accessible_roads_tertiary_count", "roads", "tertiary"),
    ("accessible_roads_residential_count", "roads", "residential"),
]

REDUCED_DATAMART_SQL: str = Path(
    "core/sql/reduce_res8/02_datamart_cartesian_select.sql"
).read_text(encoding="utf-8")


def _extract_dict_dims(config: Optional[Dict[str, Any]], key: str) -> Dict[str, List[str]]:
    cfg = config if config is not None else CONFIG
    raw = cfg[key]
    if not isinstance(raw, dict):
        raise TypeError(f"[GLOBAL-ARC-25] '{key}' must be a dict.")
    return {str(k): [str(x) for x in v] for k, v in raw.items()}


def get_theme_dimensions(config: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    return _extract_dict_dims(config, "global.cube_theme_dimensions")