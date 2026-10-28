# core/logic_build_wide_feature_table_res11.py
# VERSION ID: 08

import time
import logging
from typing import Dict, List, Optional

from core.base_wide_context_processor import (
    BUILDING_SUBTYPES,
    ROAD_CLASSES,
    TRANSIT_MODES,
    BaseWideContextProcessor,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class WideFeatureTableRes11Processor(BaseWideContextProcessor):
    """
    [REG-WIDE-01], [REG-SUPER-01], [GLOBAL-ARC-31], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Targeted H3 Res 10 -> Res 11 C++ Spatial Clipping & Wide Boolean Feature Table Processor.
    Propagates upstream building category imputation, Res 9 Road <-> Transit <-> Building topological
    inheritance, and the 4 orphan/diagnostic flags onto Res 11 cells.
    """
    def _build_res11_orphan_diag_table(self, flt_tables: Dict[str, str], super_atomic_expr: Optional[str]) -> None:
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
                FROM {super_atomic_expr}
                WHERE h3_res10 IS NOT NULL AND ((match_pass = 'PASS_4_ORPHAN') OR COALESCE(is_h3_fused, FALSE) = TRUE)
            ),
            pt_frags AS ({pt_sql})
            SELECT c.h3_res11,
                   COALESCE(BOOL_OR(sf.is_orphan_addr), FALSE) AS has_orphan_address,
                   COALESCE(BOOL_OR(sf.is_orphan_poi), FALSE) AS has_orphan_poi,
                   COALESCE(BOOL_OR(sf.is_fused), FALSE) AS has_fused_superpoi
            FROM super_flags sf
            JOIN tmp_target_res11 c ON sf.h3_res10 = c.h3_res10
            LEFT JOIN pt_frags p ON sf.entity_id = p.entity_id AND sf.h3_res10 = p.h3_res10
            WHERE sf.is_fused = TRUE
               OR p.entity_id IS NULL
               OR (p.xmax >= c.xmin AND p.xmin <= c.xmax AND p.ymax >= c.ymin AND p.ymin <= c.ymax AND ST_Intersects(p.geometry, c.cell11_geom))
            GROUP BY c.h3_res11
        """)

    def process_wide_table(
        self, context_res10_expr: Optional[str], flt_tables: Dict[str, str], topo_store_expr: Optional[str],
        output_table_name: str, only_eligible_res10_cells: bool = True, super_atomic_expr: Optional[str] = None
    ) -> None:
        t0 = time.time()
        contract = ParquetContractValidator.get_wide_feature_table_res11_contract(self.config)
        if not context_res10_expr:
            logger.warning("[GLOBAL-ARC-14] Empty state detected for build_wide_feature_table_res11 (missing Res 10 context).")
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return
        elig_filter = "WHERE is_eligible_for_res11 = TRUE" if only_eligible_res10_cells else ""
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {context_res10_expr} {elig_filter}").fetchone()
        if not res_cnt or int(res_cnt[0]) == 0:
            logger.warning("[GLOBAL-ARC-14] No eligible Res 10 cells found for Res 11 subdivision. Generating empty table.")
            self.create_empty_contract_relation(output_table_name, contract, is_view=False)
            return

        self.conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE tmp_target_res11 AS
            WITH unnested_children AS (
                SELECT unnest(h3_to_children_udf(h3_res10, 11))::BIGINT AS h3_res11, h3_res10::BIGINT AS h3_res10,
                       h3_res9::BIGINT AS h3_res9, h3_res8::BIGINT AS h3_res8, accessibility_flags
                FROM {context_res10_expr} {elig_filter}
            ),
            projected_cells AS (
                SELECT h3_res11, h3_res10, h3_res9, h3_res8, accessibility_flags,
                       ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(h3_res11)), 'OGC:CRS84', 'EPSG:3812', true) AS cell11_geom
                FROM unnested_children WHERE h3_res11 IS NOT NULL AND h3_res11 > 0
            )
            SELECT h3_res11, h3_res10, h3_res9, h3_res8, accessibility_flags, cell11_geom,
                   ST_XMin(cell11_geom) AS xmin, ST_XMax(cell11_geom) AS xmax, ST_YMin(cell11_geom) AS ymin, ST_YMax(cell11_geom) AS ymax
            FROM projected_cells
        """)
        self.build_building_topology_lookup(flt_tables, topo_store_expr, "tmp_bld_topo_lookup_11", super_atomic_expr=super_atomic_expr)
        self.build_super_building_lookup(super_atomic_expr, "tmp_super_bld_cat_11")
        self._build_res11_orphan_diag_table(flt_tables, super_atomic_expr)

        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_id, known_in = self.resolve_entity_id_expr(b_tbl), ", ".join(f"'{s}'" for s in BUILDING_SUBTYPES)
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS
                WITH bld_res10 AS (
                    SELECT unnest(h3_res10)::BIGINT AS h3_res10, {b_id}::VARCHAR AS building_id,
                           NULLIF(TRIM(CAST(misc.subtype AS VARCHAR)), '') AS raw_sub, geometry,
                           ST_XMin(geometry) AS b_xmin, ST_XMax(geometry) AS b_xmax, ST_YMin(geometry) AS b_ymin, ST_YMax(geometry) AS b_ymax
                    FROM {b_tbl} WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
                ),
                clipped_bld_res11 AS (
                    SELECT c.h3_res11, b.building_id, COALESCE(b.raw_sub, NULLIF(NULLIF(sb.imputed_cat, '<NULL>'), 'unclassified'), '') AS subtype
                    FROM bld_res10 b LEFT JOIN tmp_super_bld_cat_11 sb ON b.building_id = sb.building_id JOIN tmp_target_res11 c ON b.h3_res10 = c.h3_res10
                    WHERE b.b_xmax >= c.xmin AND b.b_xmin <= c.xmax AND b.b_ymax >= c.ymin AND b.b_ymin <= c.ymax AND ST_IsEmpty(ST_Intersection(b.geometry, c.cell11_geom)) = FALSE
                )
                SELECT b.h3_res11, {self.bld_agg_sql('b')}, {self.topo_agg_sql('t')}, COALESCE(BOOL_OR(b.subtype IN ({known_in}) AND t.building_id IS NULL), FALSE) AS is_isolated_habited_bld
                FROM clipped_bld_res11 b LEFT JOIN tmp_bld_topo_lookup_11 t ON b.building_id = t.building_id GROUP BY b.h3_res11
            """)
        else:
            empty_bld = ", ".join([f"FALSE AS has_bld_{s}" for s in (*BUILDING_SUBTYPES, "unclassified")])
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS SELECT 0::BIGINT AS h3_res11, {empty_bld}, FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary, FALSE AS is_face_to_tertiary, FALSE AS is_face_to_residential, FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus, FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4, FALSE AS is_isolated_habited_bld WHERE 1=0")

        tr_parts = self.build_transport_token_unions(flt_tables, include_geom=True)
        if tr_parts:
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS
                WITH raw_trans AS ({" UNION ALL ".join(tr_parts)}),
                clipped_trans AS (
                    SELECT c.h3_res11, r.tok FROM raw_trans r JOIN tmp_target_res11 c ON r.h3_res10 = c.h3_res10
                    WHERE ST_XMax(r.geometry) >= c.xmin AND ST_XMin(r.geometry) <= c.xmax AND ST_YMax(r.geometry) >= c.ymin AND ST_YMin(r.geometry) <= c.ymax AND ST_IsEmpty(ST_Intersection(r.geometry, c.cell11_geom)) = FALSE
                )
                SELECT h3_res11, {self.trans_agg_sql()} FROM clipped_trans GROUP BY h3_res11
            """)
        else:
            empty_tr = ", ".join([f"FALSE AS has_road_{rc}" for rc in ROAD_CLASSES] + [f"FALSE AS has_route_{m}" for m in TRANSIT_MODES] + [f"FALSE AS has_stop_{m}" for m in TRANSIT_MODES])
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS SELECT 0::BIGINT AS h3_res11, {empty_tr} WHERE 1=0")

        bld_select = ", ".join([f"COALESCE(bt.has_bld_{s}, FALSE)::BOOLEAN AS has_bld_{s}" for s in (*BUILDING_SUBTYPES, "unclassified")])
        base_topo_cols = [f"is_face_to_{rc}" for rc in ROAD_CLASSES] + ["is_facing_road_with_tram", "is_facing_road_with_bus"] + [f"has_pass_{i}" for i in range(1, 5)]
        topo_select = ", ".join(
            [f"COALESCE(bt.{c}, FALSE)::BOOLEAN AS {c}" for c in base_topo_cols]
            + [
                "COALESCE(od.has_orphan_address, FALSE)::BOOLEAN AS has_orphan_address",
                "COALESCE(od.has_orphan_poi, FALSE)::BOOLEAN AS has_orphan_poi",
                "COALESCE(bt.is_isolated_habited_bld, FALSE)::BOOLEAN AS is_isolated_habited_bld",
                "COALESCE(od.has_fused_superpoi, FALSE)::BOOLEAN AS has_fused_superpoi",
            ]
        )
        tr_select = ", ".join([f"COALESCE(tr.has_road_{rc}, FALSE)::BOOLEAN AS has_road_{rc}" for rc in ROAD_CLASSES] + [f"COALESCE(tr.has_route_{m}, FALSE)::BOOLEAN AS has_route_{m}" for m in TRANSIT_MODES] + [f"COALESCE(tr.has_stop_{m}, FALSE)::BOOLEAN AS has_stop_{m}" for m in TRANSIT_MODES])
        flag_cols = ParquetContractValidator.get_accessibility_flag_columns(self.config)
        extra_flags = f", {', '.join([f'COALESCE(map_extract(c.accessibility_flags, {repr(fc)})[1], FALSE)::BOOLEAN AS {fc}' for fc in flag_cols])}" if flag_cols else ""
        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT c.h3_res11::BIGINT AS h3_res11, c.h3_res10::BIGINT AS h3_res10, c.h3_res9::BIGINT AS h3_res9, c.h3_res8::BIGINT AS h3_res8,
                   {bld_select}, {topo_select}, {tr_select}{extra_flags}
            FROM tmp_target_res11 c LEFT JOIN tmp_res11_bld_topo bt ON c.h3_res11 = bt.h3_res11 LEFT JOIN tmp_res11_trans tr ON c.h3_res11 = tr.h3_res11 LEFT JOIN tmp_res11_orphan_diag od ON c.h3_res11 = od.h3_res11
            ORDER BY c.h3_res11, c.h3_res10, c.h3_res9, c.h3_res8
        """)
        log_perf("1. Targeted Res 11 C++ Clipping & Flat Boolean Unpacking", t0, "build_wide_feature_table_res11", conn=self.conn)