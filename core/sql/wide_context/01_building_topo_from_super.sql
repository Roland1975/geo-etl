-- core/sql/wide_context/01_building_topo_from_super.sql
-- VERSION ID: 01
-- [REG-WIDE-01] & [REG-SUPER-01] Populates building topology lookup directly from pre-computed super_entities_atomic.

INSERT INTO {out_temp_table}
SELECT
    entity_id::VARCHAR,
    COALESCE(topo_flags.is_face_to_primary, FALSE),
    COALESCE(topo_flags.is_face_to_secondary, FALSE),
    COALESCE(topo_flags.is_face_to_tertiary, FALSE),
    COALESCE(topo_flags.is_face_to_residential, FALSE),
    COALESCE(topo_flags.is_facing_road_with_tram, FALSE),
    COALESCE(topo_flags.is_facing_road_with_bus, FALSE),
    COALESCE(topo_flags.has_pass_1, FALSE),
    COALESCE(topo_flags.has_pass_2, FALSE),
    COALESCE(topo_flags.has_pass_3, FALSE),
    COALESCE(topo_flags.has_pass_4, FALSE)
FROM {super_atomic_expr}
WHERE entity_role = 'BUILDING' AND topo_flags IS NOT NULL
  AND (
      best_pass IS NOT NULL
      OR COALESCE(topo_flags.has_pass_1, FALSE)
      OR COALESCE(topo_flags.has_pass_2, FALSE)
      OR COALESCE(topo_flags.has_pass_3, FALSE)
      OR COALESCE(topo_flags.has_pass_4, FALSE)
  );