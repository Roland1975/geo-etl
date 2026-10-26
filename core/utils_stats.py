# core/utils_stats.py
# VERSION ID: 09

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

REDUCED_DATAMART_SQL = """
WITH cell_grouped AS (
    SELECT
        report_id, stage_id, h3_res::INTEGER AS h3_res,
        dim_1, dim_2, dim_3, dim_4, dim_5,
        h3_cell::BIGINT AS h3_cell,
        SUM(n_obs)::BIGINT AS cell_obs,
        SUM(n_active)::BIGINT AS cell_active
    FROM v_cube
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
),
sparse_stats AS (
    SELECT
        report_id, stage_id, h3_res,
        dim_1, dim_2, dim_3, dim_4, dim_5,
        SUM(cell_obs)::BIGINT AS n_obs,
        SUM(cell_active)::BIGINT AS n_active,
        COUNT(DISTINCT h3_cell) FILTER (WHERE h3_cell > 0)::BIGINT AS n_cells,
        COALESCE(MIN(cell_obs), 0)::BIGINT AS min_val,
        COALESCE(MAX(cell_obs), 0)::BIGINT AS max_val,
        ROUND(COALESCE(AVG(cell_obs), 0.0), 2)::DOUBLE AS avg_val,
        ROUND(COALESCE(STDDEV_POP(cell_obs), 0.0), 2)::DOUBLE AS std_val,
        ROUND(COALESCE(MEDIAN(cell_obs), 0.0), 2)::DOUBLE AS med_val,
        COALESCE(
            (list({'h3_cell': h3_cell, 'cell_cnt': cell_obs} ORDER BY cell_obs DESC, h3_cell ASC) FILTER (WHERE h3_cell > 0))[1:200],
            []::STRUCT(h3_cell BIGINT, cell_cnt BIGINT)[]
        ) AS h3_cells
    FROM cell_grouped
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8
),
dom_1 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_1 FROM sparse_stats),
dom_2 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_2 FROM sparse_stats),
dom_1_2 AS (
    SELECT DISTINCT report_id, stage_id, h3_res, dim_1, dim_2
    FROM sparse_stats
    WHERE stage_id IN ('ingest_overture_transit', 'build_entity_store', 'build_entity_clipped_store', 'filter_entity_store')
      AND dim_3 != ''
    UNION ALL
    SELECT d1.report_id, d1.stage_id, d1.h3_res, d1.dim_1, d2.dim_2
    FROM dom_1 d1
    JOIN dom_2 d2 USING (report_id, stage_id, h3_res)
    WHERE NOT (
        d1.stage_id IN ('ingest_overture_transit', 'build_entity_store', 'build_entity_clipped_store', 'filter_entity_store')
        AND EXISTS (
            SELECT 1 FROM sparse_stats sx
            WHERE sx.report_id = d1.report_id AND sx.stage_id = d1.stage_id AND sx.h3_res = d1.h3_res AND sx.dim_3 != ''
        )
    )
),
dom_3 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_3 FROM sparse_stats),
dom_4 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_4 FROM sparse_stats),
dom_5 AS (SELECT DISTINCT report_id, stage_id, h3_res, dim_5 FROM sparse_stats),
cartesian_grid AS (
    SELECT d12.report_id, d12.stage_id, d12.h3_res, d12.dim_1, d12.dim_2, d3.dim_3, d4.dim_4, d5.dim_5
    FROM dom_1_2 d12
    JOIN dom_3 d3 USING (report_id, stage_id, h3_res)
    JOIN dom_4 d4 USING (report_id, stage_id, h3_res)
    JOIN dom_5 d5 USING (report_id, stage_id, h3_res)
    WHERE d12.report_id != 'topology_face_to_face'
       OR (d3.dim_3 = 'ISOLATED' AND d4.dim_4 = 'NONE' AND d5.dim_5 = '0')
       OR (d3.dim_3 != 'ISOLATED' AND d4.dim_4 != 'NONE' AND d5.dim_5 != '0')
)
SELECT
    g.report_id::VARCHAR AS report_id,
    g.stage_id::VARCHAR AS stage_id,
    g.h3_res::INTEGER AS h3_res,
    (s.n_obs IS NULL OR s.n_obs = 0)::BOOLEAN AS is_cartesian_zero,
    g.dim_1::VARCHAR AS dim_1,
    g.dim_2::VARCHAR AS dim_2,
    g.dim_3::VARCHAR AS dim_3,
    g.dim_4::VARCHAR AS dim_4,
    g.dim_5::VARCHAR AS dim_5,
    COALESCE(s.n_obs, 0)::BIGINT AS n_obs,
    COALESCE(s.n_active, 0)::BIGINT AS n_active,
    COALESCE(s.n_cells, 0)::BIGINT AS n_cells,
    COALESCE(
        ROUND(COALESCE(s.n_obs, 0) * 100.0 / NULLIF(SUM(COALESCE(s.n_obs, 0)) OVER (PARTITION BY g.report_id, g.stage_id, g.h3_res), 0), 2),
        0.0
    )::DOUBLE AS pct,
    COALESCE(s.min_val, 0)::BIGINT AS min_val,
    COALESCE(s.max_val, 0)::BIGINT AS max_val,
    COALESCE(s.avg_val, 0.0)::DOUBLE AS avg_val,
    COALESCE(s.std_val, 0.0)::DOUBLE AS std_val,
    COALESCE(s.med_val, 0.0)::DOUBLE AS med_val,
    COALESCE(s.h3_cells, []::STRUCT(h3_cell BIGINT, cell_cnt BIGINT)[]) AS h3_cells
FROM cartesian_grid g
LEFT JOIN sparse_stats s
  ON g.report_id = s.report_id AND g.stage_id = s.stage_id AND g.h3_res = s.h3_res
 AND g.dim_1 = s.dim_1 AND g.dim_2 = s.dim_2 AND g.dim_3 = s.dim_3 AND g.dim_4 = s.dim_4 AND g.dim_5 = s.dim_5
WHERE g.report_id != 'build_division_store' OR COALESCE(s.n_obs, 0) > 0
ORDER BY g.report_id ASC, g.stage_id ASC, g.h3_res ASC, n_obs DESC, g.dim_1 ASC, g.dim_2 ASC, g.dim_3 ASC, g.dim_4 ASC, g.dim_5 ASC
"""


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


def resolve_theme_dim_sql(dim_name: str, struct_keys: Collection[str], div_alias: str = "div") -> str:
    """[TOOL-STATS-01] & [GLOBAL-ARC-15] Resolves thematic dimension SQL expression without BinderException."""
    c = dim_name.strip()
    if c == "has_name":
        cols = [f"NULLIF(TRIM(CAST(misc.\"{k}\" AS VARCHAR)), '')" for k in ("name", "name_fr", "name_nl") if k in struct_keys]
        return f"CASE WHEN COALESCE({', '.join(cols)}) IS NOT NULL THEN 'true' ELSE 'false' END" if "name" in struct_keys else "'false'"
    if c == "division":
        return f"COALESCE({div_alias}.division, '<NULL>')"
    f = c.split(".", 1)[1].strip('"') if c.startswith("misc.") else ""
    return ("'<NULL>'" if (struct_keys and f not in struct_keys) else f"COALESCE(CAST(misc.\"{f}\" AS VARCHAR), '<NULL>')") if f else f"COALESCE(CAST({c} AS VARCHAR), '<NULL>')"


def resolve_context_res10_dim_sql(dim_name: str) -> str:
    c = dim_name.strip()
    st = "building_type." if c.startswith("has_bld_") else ("topology_type." if c.startswith(("is_face_to_", "is_facing_road_with_", "has_pass_")) else ("transportation_type." if c.startswith(("has_road_", "has_route_", "has_stop_")) else ""))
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