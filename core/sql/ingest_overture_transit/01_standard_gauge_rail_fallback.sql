-- core/sql/ingest_overture_transit/01_standard_gauge_rail_fallback.sql
-- [REG-DL-01] & [GLOBAL-DEF-TOI] Replaces coarse GTFS rail chords with TOI-bounded physical Overture standard_gauge rail segments.

DELETE FROM tmp_ingest_mapped
WHERE misc.route_type = '{default_route_label}'
   OR UPPER(COALESCE(misc.operator, '')) = UPPER('{operator_name}');

INSERT INTO tmp_ingest_mapped
SELECT
    ('{id_prefix}' || id)::VARCHAR AS id,
    COALESCE(
        h3_latlng_to_cell_udf(ST_Y(ST_Centroid({centroid_geom})), ST_X(ST_Centroid({centroid_geom})), 9),
        0
    )::BIGINT AS h3_cell,
    ST_Multi(geometry)::GEOMETRY('OGC:CRS84') AS geometry,
    'transit'::VARCHAR AS theme,
    'route'::VARCHAR AS type,
    COALESCE(version, 1)::INTEGER AS version,
    TRUE::BOOLEAN AS has_name,
    {
        'operator': '{operator_name}',
        'route_short_name': '{operator_name}',
        'route_long_name': COALESCE(NULLIF(TRIM(names.primary), ''), '{fallback_line_label}'),
        'route_type': '{default_route_label}'
    } AS misc
FROM read_parquet('{seg_str}')
WHERE geometry IS NOT NULL
  AND LOWER(COALESCE(CAST(subtype AS VARCHAR), '')) = 'rail'
  AND LOWER(COALESCE(CAST("class" AS VARCHAR), '')) = 'standard_gauge'
  {extra_rail_filters};
