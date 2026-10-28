# core/utils_stats.py
# VERSION ID: 12

from pathlib import Path
from typing import Any, Collection, Dict, List, Optional, Tuple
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

REDUCED_DATAMART_SQL: str = Path("core/sql/reduce_res8_datamart.sql").read_text(encoding="utf-8")


def get_theme_dimensions(config: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    cfg = config if config is not None else CONFIG
    raw = cfg["global.cube_theme_dimensions"]
    if not isinstance(raw, dict):
        raise TypeError("[GLOBAL-ARC-25] 'global.cube_theme_dimensions' must be a dict.")
    return {str(k): [str(x) for x in v] for k, v in raw.items()}


def get_stage_dimensions(config: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
    cfg = config if config is not None else CONFIG
    raw = cfg["global.cube_stage_dimensions"]
    if not isinstance(raw, dict):
        raise TypeError("[GLOBAL-ARC-25] 'global.cube_stage_dimensions' must be a dict.")
    return {str(k): [str(x) for x in v] for k, v in raw.items()}


def get_stage_cube_dimensions(config: Optional[Dict[str, Any]], stage_id: str) -> List[str]:
    cfg = config if config is not None else CONFIG
    stage_key = f"{stage_id}.cube_dimensions"
    if stage_key in cfg:
        raw_stage = cfg[stage_key]
        if not isinstance(raw_stage, list) or not raw_stage:
            raise ValueError(f"[GLOBAL-ARC-25] '{stage_key}' must be a non-empty list.")
        return [str(x) for x in raw_stage[:5]]
    stage_dims = get_stage_dimensions(cfg)
    if stage_id not in stage_dims or not stage_dims[stage_id]:
        raise KeyError(f"[GLOBAL-ARC-25] Missing cube dimensions for stage '{stage_id}'.")
    return [str(x) for x in stage_dims[stage_id][:5]]


def resolve_theme_dim_sql(
    dim_name: str, struct_keys: Collection[str], div_alias: str = "div", root_cols: Optional[Collection[str]] = None
) -> str:
    """[TOOL-STATS-01] & [GLOBAL-ARC-15] Resolves thematic dimension SQL expression using root has_name and misc.name."""
    c = dim_name.strip()
    if c == "has_name":
        name_cols = [f"NULLIF(TRIM(CAST(misc.\"{k}\" AS VARCHAR)), '')" for k in ("name", "name_fr", "name_nl") if k in struct_keys]
        has_root = bool(root_cols and "has_name" in root_cols)
        if has_root and name_cols:
            return f"CASE WHEN COALESCE(src.has_name, FALSE) OR COALESCE({', '.join(name_cols)}) IS NOT NULL THEN 'true' ELSE 'false' END"
        if has_root:
            return "CASE WHEN COALESCE(src.has_name, FALSE) THEN 'true' ELSE 'false' END"
        return f"CASE WHEN COALESCE({', '.join(name_cols)}) IS NOT NULL THEN 'true' ELSE 'false' END" if name_cols else "'false'"
    if c == "division":
        return f"COALESCE({div_alias}.division, '<NULL>')"
    f = c.split(".", 1)[1].strip('"') if c.startswith("misc.") else ""
    return ("'<NULL>'" if (struct_keys and f not in struct_keys) else f"COALESCE(CAST(misc.\"{f}\" AS VARCHAR), '<NULL>')") if f else f"COALESCE(CAST({c} AS VARCHAR), '<NULL>')"


def resolve_context_res10_dim_sql(dim_name: str) -> str:
    c = dim_name.strip()
    topo_prefixes = (
        "is_face_to_",
        "is_facing_road_with_",
        "has_pass_",
        "has_orphan_",
        "is_isolated_",
        "has_fused_",
    )
    st = (
        "building_type."
        if c.startswith("has_bld_")
        else (
            "topology_type."
            if c.startswith(topo_prefixes)
            else ("transportation_type." if c.startswith(("has_road_", "has_route_", "has_stop_")) else "")
        )
    )
    if "." in c or c == "is_eligible_for_res11" or st:
        return f"COALESCE(CAST({st}{c} AS VARCHAR), 'false')"
    return f"COALESCE(CAST(map_extract(accessibility_flags, '{c}')[1] AS VARCHAR), 'false')"

def resolve_wide_res11_dim_sql(dim_name: str, available_cols: List[str]) -> str:
    clean = dim_name.strip()
    return f"COALESCE(CAST({clean} AS VARCHAR), 'false')" if clean in available_cols else "'false'"


def pad_dim_expressions(exprs: List[str], max_dims: int = 5) -> List[str]:
    padded = list(exprs[:max_dims])
    while len(padded) < max_dims:
        padded.append("''")
    return padded


def parse_cell_filter_list(raw_cells: Any) -> Optional[List[int]]:
    if not raw_cells:
        return None
    items = raw_cells if isinstance(raw_cells, list) else str(raw_cells).split(",")
    parsed = [int(str(t).strip()) if str(t).strip().isdigit() else int(str(t).strip(), 16) for t in items if str(t).strip()]
    return parsed if parsed else None


def format_ascii_table(headers: Tuple[str, ...], rows: List[Tuple[str, ...]]) -> str:
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    lines = [sep, "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |", sep]
    for row in rows:
        lines.append("| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |")
    lines.append(sep)
    return "\n".join(lines)