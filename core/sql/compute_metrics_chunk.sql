-- core/sql/compute_metrics_chunk.sql
-- VERSION ID: 01
-- [REG-METRICS-01] & [GLOBAL-ARC-50] Computes 14 ventilated multimodal accessibility counters per Z-Order origin chunk.

WITH chunk_matrix AS (
    SELECT
        origin_h3_cell,
        costing,
        contour,
        {cell_col} AS h3_cell
    FROM {matrix_expr}
    WHERE {range_where}
),
chunk_origins AS (
    SELECT DISTINCT origin_h3_cell, costing, contour
    FROM chunk_matrix
),
joined_data AS (
    SELECT
        m.origin_h3_cell,
        fs.theme,
        fs.type,
        fs.entity_id,
        {prim_sel},
        {sec_sel}
    FROM chunk_matrix m
    JOIN {fs_expr} fs ON m.h3_cell = fs.h3_index
    WHERE ({included_filter_sql})
)
SELECT
    o.origin_h3_cell,
    o.costing,
    o.contour,
    COUNT(DISTINCT CASE WHEN j.theme = 'places' AND j.type = 'place' THEN j.entity_id END)::INTEGER AS accessible_places_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'base' AND j.type = 'land_use' AND (j.primary_cat IN ('park', 'recreation') OR j.secondary_cat IN ('park', 'recreation', 'garden', 'nature_reserve')) THEN j.entity_id END)::INTEGER AS accessible_parks_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_tram', '0', 'tram') THEN j.entity_id END)::INTEGER AS accessible_stops_tram_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_bus', '3', 'bus', '<NULL>') THEN j.entity_id END)::INTEGER AS accessible_stops_bus_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_metro', '1', 'metro') THEN j.entity_id END)::INTEGER AS accessible_stops_metro_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_rail', '2', 'rail') THEN j.entity_id END)::INTEGER AS accessible_stops_rail_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_tram', '0', 'tram') THEN j.entity_id END)::INTEGER AS accessible_routes_tram_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_bus', '3', 'bus', '<NULL>') THEN j.entity_id END)::INTEGER AS accessible_routes_bus_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_metro', '1', 'metro') THEN j.entity_id END)::INTEGER AS accessible_routes_metro_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_rail', '2', 'rail') THEN j.entity_id END)::INTEGER AS accessible_routes_rail_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'primary' THEN j.entity_id END)::INTEGER AS accessible_roads_primary_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'secondary' THEN j.entity_id END)::INTEGER AS accessible_roads_secondary_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'tertiary' THEN j.entity_id END)::INTEGER AS accessible_roads_tertiary_count,
    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'residential' THEN j.entity_id END)::INTEGER AS accessible_roads_residential_count
FROM chunk_origins o
LEFT JOIN joined_data j ON o.origin_h3_cell = j.origin_h3_cell
GROUP BY o.origin_h3_cell, o.costing, o.contour
ORDER BY o.origin_h3_cell