# core/mixins/build_wide_feature_table_res11/mixin_wide_res11.py
# VERSION ID: 02

from typing import Callable, Dict, List, Optional, Tuple

from core.mixins.base_wide_context import WideTopologyLookupMixin


class WideFeatureTableRes11Mixin(WideTopologyLookupMixin):
    """[REG-WIDE-01], [REG-SUPER-01] & [GLOBAL-ARC-31] Helper mixin for Stage 52."""
    BUILDING_SUBTYPES: Tuple[str, ...]
    ROAD_CLASSES: Tuple[str, ...]
    TRANSIT_MODES: Tuple[str, ...]
    bld_agg_sql: Callable[..., str]
    topo_agg_sql: Callable[..., str]
    trans_agg_sql: Callable[..., str]

    def _build_res11_orphan_diag_table(
        self, flt_tables: Dict[str, str], super_atomic_expr: Optional[str]
    ) -> None:
        self.conn.execute(
            "CREATE OR REPLACE TEMP TABLE tmp_res11_orphan_diag ("
            "h3_res11 BIGINT, has_orphan_address BOOLEAN, has_orphan_poi BOOLEAN, has_fused_superpoi BOOLEAN)"
        )
        if not super_atomic_expr or "entity_role" not in self.get_relation_columns(super_atomic_expr):
            return
        pt_unions: List[str] = []
        for schema_k in ("addresses_address", "places_place", "transit_stop"):
            if schema_k in flt_tables:
                tbl = flt_tables[schema_k]
                cols = self.get_relation_columns(tbl)
                if "geometry" in cols and "h3_res10" in cols:
                    eid = self.resolve_entity_id_expr(tbl, cols=cols)
                    pt_unions.append(
                        f"SELECT {eid}::VARCHAR AS entity_id, unnest(h3_res10)::BIGINT AS h3_res10, geometry, "
                        f"ST_XMin(geometry) AS xmin, ST_XMax(geometry) AS xmax, ST_YMin(geometry) AS ymin, ST_YMax(geometry) AS ymax "
                        f"FROM {tbl} WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL"
                    )
        pt_sql = (
            " UNION ALL ".join(pt_unions)
            if pt_unions
            else "SELECT ''::VARCHAR AS entity_id, 0::BIGINT AS h3_res10, NULL::GEOMETRY('EPSG:3812') AS geometry, 0.0::DOUBLE AS xmin, 0.0::DOUBLE AS xmax, 0.0::DOUBLE AS ymin, 0.0::DOUBLE AS ymax WHERE 1=0"
        )
        self.conn.execute(f"""
            INSERT INTO tmp_res11_orphan_diag
            WITH super_flags AS (
                SELECT entity_id::VARCHAR AS entity_id, unnest(h3_res10)::BIGINT AS h3_res10,
                       (entity_role = 'ADDRESS' AND match_pass = 'PASS_4_ORPHAN') AS is_orphan_addr,
                       (entity_role IN ('POI', 'TRANSIT_STOP') AND match_pass = 'PASS_4_ORPHAN') AS is_orphan_poi,
                       COALESCE(is_h3_fused, FALSE) AS is_fused
                FROM {super_atomic_expr} WHERE h3_res10 IS NOT NULL AND (match_pass = 'PASS_4_ORPHAN' OR COALESCE(is_h3_fused, FALSE) = TRUE)
            ),
            pt_frags AS ({pt_sql})
            SELECT c.h3_res11, COALESCE(BOOL_OR(sf.is_orphan_addr), FALSE) AS has_orphan_address,
                   COALESCE(BOOL_OR(sf.is_orphan_poi), FALSE) AS has_orphan_poi, COALESCE(BOOL_OR(sf.is_fused), FALSE) AS has_fused_superpoi
            FROM super_flags sf JOIN tmp_target_res11 c ON sf.h3_res10 = c.h3_res10
            LEFT JOIN pt_frags p ON sf.entity_id = p.entity_id AND sf.h3_res10 = p.h3_res10
            WHERE sf.is_fused = TRUE OR p.entity_id IS NULL
               OR (p.xmax >= c.xmin AND p.xmin <= c.xmax AND p.ymax >= c.ymin AND p.ymin <= c.ymax AND ST_Intersects(p.geometry, c.cell11_geom))
            GROUP BY c.h3_res11
        """)

    def _build_res11_bld_and_trans_tables(self, flt_tables: Dict[str, str]) -> None:
        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_id = self.resolve_entity_id_expr(b_tbl)
            known_in = ", ".join(f"'{s}'" for s in self.BUILDING_SUBTYPES)
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS
                WITH bld_res10 AS (
                    SELECT unnest(h3_res10)::BIGINT AS h3_res10, {b_id}::VARCHAR AS building_id,
                           NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), '') AS raw_sub, geometry,
                           ST_XMin(geometry) AS b_xmin, ST_XMax(geometry) AS b_xmax, ST_YMin(geometry) AS b_ymin, ST_YMax(geometry) AS b_ymax
                    FROM {b_tbl} WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
                ),
                clipped_bld_res11 AS (
                    SELECT c.h3_res11, b.building_id,
                           COALESCE(b.raw_sub, NULLIF(NULLIF(sb.imputed_cat, '<NULL>'), 'unclassified'), '') AS subtype,
                           sb.topo_match_status
                    FROM bld_res10 b LEFT JOIN tmp_super_bld_cat_11 sb ON b.building_id = sb.building_id
                    JOIN tmp_target_res11 c ON b.h3_res10 = c.h3_res10
                    WHERE b.b_xmax >= c.xmin AND b.b_xmin <= c.xmax AND b.b_ymax >= c.ymin AND b.b_ymin <= c.ymax
                      AND ST_IsEmpty(ST_Intersection(b.geometry, c.cell11_geom)) = FALSE
                )
                SELECT b.h3_res11, {self.bld_agg_sql('b')}, {self.topo_agg_sql('t')},
                       COALESCE(
                           BOOL_OR(b.subtype IN ({known_in}) AND COALESCE(b.topo_match_status = 'ISOLATED_UNMATCHED', t.building_id IS NULL)),
                           FALSE
                       ) AS is_isolated_habited_bld
                FROM clipped_bld_res11 b LEFT JOIN tmp_bld_topo_lookup_11 t ON b.building_id = t.building_id GROUP BY b.h3_res11
            """)
        else:
            empty_bld = ", ".join(
                f"FALSE AS has_bld_{s}" for s in (*self.BUILDING_SUBTYPES, "unclassified")
            )
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS SELECT 0::BIGINT AS h3_res11, {empty_bld}, "
                f"FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary, FALSE AS is_face_to_tertiary, "
                f"FALSE AS is_face_to_residential, FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus, "
                f"FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4, FALSE AS is_isolated_habited_bld WHERE 1=0"
            )
        tr_parts = self.build_transport_token_unions(flt_tables, include_geom=True)
        if tr_parts:
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS WITH raw_trans AS ({' UNION ALL '.join(tr_parts)}), "
                f"clipped_trans AS (SELECT c.h3_res11, r.tok FROM raw_trans r JOIN tmp_target_res11 c ON r.h3_res10 = c.h3_res10 "
                f"WHERE ST_XMax(r.geometry) >= c.xmin AND ST_XMin(r.geometry) <= c.xmax AND ST_YMax(r.geometry) >= c.ymin AND ST_YMin(r.geometry) <= c.ymax "
                f"AND ST_IsEmpty(ST_Intersection(r.geometry, c.cell11_geom)) = FALSE) SELECT h3_res11, {self.trans_agg_sql()} FROM clipped_trans GROUP BY h3_res11"
            )
        else:
            empty_tr = ", ".join(
                [f"FALSE AS has_road_{rc}" for rc in self.ROAD_CLASSES]
                + [f"FALSE AS has_route_{m}" for m in self.TRANSIT_MODES]
                + [f"FALSE AS has_stop_{m}" for m in self.TRANSIT_MODES]
            )
            self.conn.execute(
                f"CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS SELECT 0::BIGINT AS h3_res11, {empty_tr} WHERE 1=0"
            )