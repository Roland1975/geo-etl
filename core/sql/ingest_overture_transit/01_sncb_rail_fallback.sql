-- core/sql/ingest_overture_transit/01_sncb_rail_fallback.sql
-- VERSION ID: 05
-- [REG-DL-01] & [GLOBAL-DEF-TOI] Replaces coarse GTFS rail chords with TOI-bounded physical Overture standard_gauge rail segments.

DELETE FROM tmp_ingest_mapped
WHERE misc.route_type = 'route_rail'
   OR UPPER(COALESCE(misc.operator, '')) = 'SNCB';

INSERT INTO tmp_ingest_mapped
SELECT
    ('SNCB_' || id)::VARCHAR AS id,
    COALESCE(
        h3_latlng_to_cell_udf(ST_Y(ST_Centroid({centroid_geom})), ST_X(ST_Centroid({centroid_geom})), 9),
        0
    )::BIGINT AS h3_cell,
    ST_Multi(geometry)::GEOMETRY('OGC:CRS84') AS geometry,
    'transit'::VARCHAR AS theme,
    'route'::VARCHAR AS type,
    COALESCE(version, 1)::INTEGER AS version,
    TRUE::BOOLEAN AS has_name,
    {{
        'operator': 'SNCB',
        'route_short_name': 'SNCB',
        'route_long_name': COALESCE(NULLIF(TRIM(names.primary), ''), 'SNCB Rail Line'),
        'route_type': 'route_rail'
    }} AS misc
FROM read_parquet('{seg_str}')
WHERE geometry IS NOT NULL
  AND LOWER(COALESCE(CAST(subtype AS VARCHAR), '')) = 'rail'
  AND LOWER(COALESCE(CAST("class" AS VARCHAR), '')) = 'standard_gauge'
  {extra_rail_filters};