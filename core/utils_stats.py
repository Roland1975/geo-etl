# core/utils_stats.py
# VERSION ID: 02

from typing import Dict, List, Optional, Tuple, Any
from config.settings import CONFIG

DEFAULT_RESOLUTION = 9

ENTITY_STAGE_IDS: List[Tuple[str, str]] = [
    ("ingest_overture_transit", "00_ingest_overture_transit"),
    ("build_entity_store", "10_build_entity_store"),
    ("build_entity_clipped_store", "11_build_entity_clipped_store"),
    ("filter_entity_store", "12_filter_entity_store"),
]

ENTITY_STAGES: List[str] = [label for _, label in ENTITY_STAGE_IDS]

DEFAULT_WIDE_CUBE_DIMS: List[str] = [
    "has_bld_residential",
    "is_face_to_secondary",
    "is_facing_road_with_tram",
    "is_facing_road_with_bus",
    "is_park_5_pedestrian",
]

DEFAULT_THEME_DIMENSIONS: Dict[str, List[str]] = {
    "addresses_address": ["misc.postcode", "misc.street"],
    "base_land_use": ["misc.subtype", "misc.class"],
    "base_water": ["misc.class", "misc.subtype"],
    "buildings_building": ["misc.subtype", "misc.class"],
    "places_place": ["misc.basic_category", "misc.category"],
    "transportation_segment": ["misc.class", "misc.subclass"],
    "transit_stop": ["misc.operator", "misc.route_type"],
    "transit_route": ["misc.operator", "misc.route_type"],
}

DEFAULT_STAGE_DIMENSIONS: Dict[str, List[str]] = {
    "build_feature_store": ["theme", "type", "primary_cat", "secondary_cat"],
    "build_isochrone_origins": ["resolution", "domain", "infra_type"],
    "build_isochrones": ["costing", "contour", "is_island"],
    "polyfill_isochrones": ["costing", "contour", "is_island"],
    "smooth_isochrones": ["costing", "contour", "is_island"],
    "assemble_metrics": ["costing", "contour", "metric_domain", "metric_category"],
    "topology_face_to_face": ["subtype", "class", "facing_road_class", "best_pass", "corner_cardinality"],
    "build_context_store_res10": list(DEFAULT_WIDE_CUBE_DIMS),
    "build_wide_feature_table_res11": list(DEFAULT_WIDE_CUBE_DIMS),
}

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


def get_theme_dimensions(config: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    cfg = config if config is not None else CONFIG
    if "global.cube_theme_dimensions" in cfg and isinstance(cfg["global.cube_theme_dimensions"], dict):
        return {str(k): [str(x) for x in v] for k, v in cfg["global.cube_theme_dimensions"].items()}
    return dict(DEFAULT_THEME_DIMENSIONS)


def get_stage_dimensions(config: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    cfg = config if config is not None else CONFIG
    if "global.cube_stage_dimensions" in cfg and isinstance(cfg["global.cube_stage_dimensions"], dict):
        return {str(k): [str(x) for x in v] for k, v in cfg["global.cube_stage_dimensions"].items()}
    return dict(DEFAULT_STAGE_DIMENSIONS)


def get_stage_cube_dimensions(config: Optional[Dict[str, Any]], stage_id: str) -> List[str]:
    cfg = config if config is not None else CONFIG
    stage_key = f"{stage_id}.cube_dimensions"
    if stage_key in cfg and isinstance(cfg[stage_key], list) and cfg[stage_key]:
        return [str(x) for x in cfg[stage_key][:5]]
    stage_dims = get_stage_dimensions(cfg)
    if stage_id in stage_dims and stage_dims[stage_id]:
        return [str(x) for x in stage_dims[stage_id][:5]]
    return list(DEFAULT_STAGE_DIMENSIONS.get(stage_id, DEFAULT_WIDE_CUBE_DIMS))[:5]


def resolve_context_res10_dim_sql(dim_name: str) -> str:
    clean = dim_name.strip()
    if "." in clean:
        return f"COALESCE(CAST({clean} AS VARCHAR), 'false')"
    if clean.startswith("has_bld_"):
        return f"COALESCE(CAST(building_type.{clean} AS VARCHAR), 'false')"
    if clean.startswith(("is_face_to_", "is_facing_road_with_", "has_pass_")):
        return f"COALESCE(CAST(topology_type.{clean} AS VARCHAR), 'false')"
    if clean.startswith(("has_road_", "has_route_", "has_stop_")):
        return f"COALESCE(CAST(transportation_type.{clean} AS VARCHAR), 'false')"
    if clean == "is_eligible_for_res11":
        return "COALESCE(CAST(is_eligible_for_res11 AS VARCHAR), 'false')"
    return f"COALESCE(CAST(map_extract(accessibility_flags, '{clean}')[1] AS VARCHAR), 'false')"


def resolve_wide_res11_dim_sql(dim_name: str, available_cols: List[str]) -> str:
    clean = dim_name.strip()
    if clean in available_cols:
        return f"COALESCE(CAST({clean} AS VARCHAR), 'false')"
    return "'false'"


def pad_dim_expressions(exprs: List[str], max_dims: int = 5) -> List[str]:
    padded = list(exprs[:max_dims])
    while len(padded) < max_dims:
        padded.append("''")
    return padded


def parse_cell_filter_list(raw_cells: Any) -> Optional[List[int]]:
    if not raw_cells:
        return None
    items = raw_cells if isinstance(raw_cells, list) else str(raw_cells).split(",")
    parsed: List[int] = []
    for tok in items:
        clean = str(tok).strip()
        if clean:
            parsed.append(int(clean) if clean.isdigit() else int(clean, 16))
    return parsed if parsed else None


def format_ascii_table(headers: Tuple[str, ...], rows: List[Tuple[str, ...]]) -> str:
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, val in enumerate(row):
            widths[idx] = max(widths[idx], len(val))
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    header_line = "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |"
    lines = [sep, header_line, sep]
    for row in rows:
        lines.append("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |")
    lines.append(sep)
    return "\n".join(lines)