-- core/sql/ingest_overture_transit/01_sncb_rail_fallback.sql
-- VERSION ID: 02
-- [REG-DL-01] Injects Overture standard_gauge rail segments as SNCB route_rail when missing in GTFS baseline.

INSERT INTO tmp_ingest_mapped
SELECT
    ('SNCB_' || id)::VARCHAR AS id,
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
  AND (
      LOWER(COALESCE(CAST(subtype AS VARCHAR), '')) = 'rail'
      OR LOWER(COALESCE(CAST("class" AS VARCHAR), '')) IN ('standard_gauge', 'rail', 'narrow_gauge')
  );