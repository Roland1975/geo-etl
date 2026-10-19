# core/logic_build_wide_feature_table_res11.py
# VERSION ID: 01

import time
import logging
from typing import Any, Dict, List, Optional
import duckdb

from core.base_processor import BaseProcessor
from core.logic_build_context_store_res10 import (
    BUILDING_SUBTYPES,
    ROAD_CLASSES,
    TRANSIT_MODES,
    build_building_topology_lookup,
)
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class WideFeatureTableRes11Processor(BaseProcessor):
    """
    [REG-WIDE-01], [GLOBAL-ARC-31], [GLOBAL-ARC-45] & [GLOBAL-ARC-50]
    Stage 52: Targeted H3 Res 10 -> Res 11 C++ Spatial Clipping & Wide Boolean Feature Table Processor
    inheriting BaseProcessor.
    Subdivides eligible Res 10 cells into their 7 Res 11 children, clips pre-clipped fragments
    from filter_entity_store in C++ (EPSG:3812), and flattens all STRUCT and MAP attributes into atomic BOOLEAN columns.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def process_wide_table(
        self,
        context_res10_expr: Optional[str],
        flt_tables: Dict[str, str],
        topo_store_expr: Optional[str],
        output_table_name: str,
        only_eligible_res10_cells: bool = True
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
                SELECT
                    unnest(h3_to_children_udf(h3_res10, 11))::BIGINT AS h3_res11,
                    h3_res10::BIGINT AS h3_res10,
                    h3_res9::BIGINT AS h3_res9,
                    h3_res8::BIGINT AS h3_res8,
                    accessibility_flags
                FROM {context_res10_expr}
                {elig_filter}
            ),
            projected_cells AS (
                SELECT
                    h3_res11,
                    h3_res10,
                    h3_res9,
                    h3_res8,
                    accessibility_flags,
                    ST_Transform(ST_GeomFromText(h3_to_polygon_wkt(h3_res11)), 'OGC:CRS84', 'EPSG:3812') AS cell11_geom
                FROM unnested_children
                WHERE h3_res11 IS NOT NULL AND h3_res11 > 0
            )
            SELECT
                h3_res11,
                h3_res10,
                h3_res9,
                h3_res8,
                accessibility_flags,
                cell11_geom,
                ST_XMin(cell11_geom) AS xmin,
                ST_XMax(cell11_geom) AS xmax,
                ST_YMin(cell11_geom) AS ymin,
                ST_YMax(cell11_geom) AS ymax
            FROM projected_cells
        """)

        build_building_topology_lookup(self.conn, flt_tables, topo_store_expr, "tmp_bld_topo_lookup_11")

        if "buildings_building" in flt_tables:
            b_tbl = flt_tables["buildings_building"]
            b_cols = [str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM {b_tbl}").fetchall()]
            b_id = "COALESCE(entity_id, id)" if "entity_id" in b_cols else "id"
            bld_aggs = ", ".join([f"COALESCE(BOOL_OR(b.subtype = '{s}'), FALSE) AS has_bld_{s}" for s in BUILDING_SUBTYPES])
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS
                WITH bld_res10 AS (
                    SELECT
                        unnest(h3_res10)::BIGINT AS h3_res10,
                        {b_id}::VARCHAR AS building_id,
                        COALESCE(CAST(misc.subtype AS VARCHAR), '') AS subtype,
                        geometry,
                        ST_XMin(geometry) AS b_xmin,
                        ST_XMax(geometry) AS b_xmax,
                        ST_YMin(geometry) AS b_ymin,
                        ST_YMax(geometry) AS b_ymax
                    FROM {b_tbl}
                    WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
                ),
                clipped_bld_res11 AS (
                    SELECT
                        c.h3_res11,
                        b.building_id,
                        b.subtype
                    FROM bld_res10 b
                    JOIN tmp_target_res11 c ON b.h3_res10 = c.h3_res10
                    WHERE b.b_xmax >= c.xmin AND b.b_xmin <= c.xmax
                      AND b.b_ymax >= c.ymin AND b.b_ymin <= c.ymax
                      AND ST_IsEmpty(ST_Intersection(b.geometry, c.cell11_geom)) = FALSE
                )
                SELECT
                    b.h3_res11,
                    {bld_aggs},
                    COALESCE(BOOL_OR(t.is_face_to_primary), FALSE) AS is_face_to_primary,
                    COALESCE(BOOL_OR(t.is_face_to_secondary), FALSE) AS is_face_to_secondary,
                    COALESCE(BOOL_OR(t.is_face_to_tertiary), FALSE) AS is_face_to_tertiary,
                    COALESCE(BOOL_OR(t.is_face_to_residential), FALSE) AS is_face_to_residential,
                    COALESCE(BOOL_OR(t.is_facing_road_with_tram), FALSE) AS is_facing_road_with_tram,
                    COALESCE(BOOL_OR(t.is_facing_road_with_bus), FALSE) AS is_facing_road_with_bus,
                    COALESCE(BOOL_OR(t.has_pass_1), FALSE) AS has_pass_1,
                    COALESCE(BOOL_OR(t.has_pass_2), FALSE) AS has_pass_2,
                    COALESCE(BOOL_OR(t.has_pass_3), FALSE) AS has_pass_3,
                    COALESCE(BOOL_OR(t.has_pass_4), FALSE) AS has_pass_4
                FROM clipped_bld_res11 b
                LEFT JOIN tmp_bld_topo_lookup_11 t ON b.building_id = t.building_id
                GROUP BY b.h3_res11
            """)
        else:
            empty_bld = ", ".join([f"FALSE AS has_bld_{s}" for s in BUILDING_SUBTYPES])
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res11_bld_topo AS
                SELECT 0::BIGINT AS h3_res11, {empty_bld},
                       FALSE AS is_face_to_primary, FALSE AS is_face_to_secondary,
                       FALSE AS is_face_to_tertiary, FALSE AS is_face_to_residential,
                       FALSE AS is_facing_road_with_tram, FALSE AS is_facing_road_with_bus,
                       FALSE AS has_pass_1, FALSE AS has_pass_2, FALSE AS has_pass_3, FALSE AS has_pass_4
                WHERE 1=0
            """)

        tr_parts: List[str] = []
        if "transportation_segment" in flt_tables:
            r_tbl = flt_tables["transportation_segment"]
            tr_parts.append(f"""
                SELECT unnest(h3_res10)::BIGINT AS h3_res10, geometry,
                       'road_' || COALESCE(CAST(misc.class AS VARCHAR), '') AS tok
                FROM {r_tbl} WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
            """)
        if "transit_route" in flt_tables:
            rt_tbl = flt_tables["transit_route"]
            tr_parts.append(f"""
                SELECT unnest(h3_res10)::BIGINT AS h3_res10, geometry,
                       CASE COALESCE(CAST(misc.route_type AS VARCHAR), '')
                            WHEN '0' THEN 'route_tram' WHEN '1' THEN 'route_metro'
                            WHEN '2' THEN 'route_rail' WHEN '3' THEN 'route_bus'
                            ELSE COALESCE(CAST(misc.route_type AS VARCHAR), 'route_bus') END AS tok
                FROM {rt_tbl} WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
            """)
        if "transit_stop" in flt_tables:
            st_tbl = flt_tables["transit_stop"]
            tr_parts.append(f"""
                SELECT unnest(h3_res10)::BIGINT AS h3_res10, geometry,
                       unnest(CASE WHEN misc.route_types IS NOT NULL AND len(misc.route_types) > 0
                                   THEN misc.route_types ELSE [COALESCE(CAST(misc.route_type AS VARCHAR), 'stop_bus')]::VARCHAR[] END) AS tok
                FROM {st_tbl} WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
            """)

        if tr_parts:
            tr_aggs = ", ".join(
                [f"COALESCE(BOOL_OR(tok = 'road_{rc}'), FALSE) AS has_road_{rc}" for rc in ROAD_CLASSES]
                + [f"COALESCE(BOOL_OR(tok IN ('route_{m}', '{i}')), FALSE) AS has_route_{m}" for i, m in enumerate(TRANSIT_MODES)]
                + [f"COALESCE(BOOL_OR(tok IN ('stop_{m}', '{i}')), FALSE) AS has_stop_{m}" for i, m in enumerate(TRANSIT_MODES)]
            )
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS
                WITH raw_trans AS ({" UNION ALL ".join(tr_parts)}),
                clipped_trans AS (
                    SELECT c.h3_res11, r.tok
                    FROM raw_trans r
                    JOIN tmp_target_res11 c ON r.h3_res10 = c.h3_res10
                    WHERE ST_XMax(r.geometry) >= c.xmin AND ST_XMin(r.geometry) <= c.xmax
                      AND ST_YMax(r.geometry) >= c.ymin AND ST_YMin(r.geometry) <= c.ymax
                      AND ST_IsEmpty(ST_Intersection(r.geometry, c.cell11_geom)) = FALSE
                )
                SELECT h3_res11, {tr_aggs}
                FROM clipped_trans GROUP BY h3_res11
            """)
        else:
            empty_tr = ", ".join(
                [f"FALSE AS has_road_{rc}" for rc in ROAD_CLASSES]
                + [f"FALSE AS has_route_{m}" for m in TRANSIT_MODES]
                + [f"FALSE AS has_stop_{m}" for m in TRANSIT_MODES]
            )
            self.conn.execute(f"CREATE OR REPLACE TEMP TABLE tmp_res11_trans AS SELECT 0::BIGINT AS h3_res11, {empty_tr} WHERE 1=0")

        bld_select = ", ".join([f"COALESCE(bt.has_bld_{s}, FALSE)::BOOLEAN AS has_bld_{s}" for s in BUILDING_SUBTYPES])
        topo_select = (
            "COALESCE(bt.is_face_to_primary, FALSE)::BOOLEAN AS is_face_to_primary, "
            "COALESCE(bt.is_face_to_secondary, FALSE)::BOOLEAN AS is_face_to_secondary, "
            "COALESCE(bt.is_face_to_tertiary, FALSE)::BOOLEAN AS is_face_to_tertiary, "
            "COALESCE(bt.is_face_to_residential, FALSE)::BOOLEAN AS is_face_to_residential, "
            "COALESCE(bt.is_facing_road_with_tram, FALSE)::BOOLEAN AS is_facing_road_with_tram, "
            "COALESCE(bt.is_facing_road_with_bus, FALSE)::BOOLEAN AS is_facing_road_with_bus, "
            "COALESCE(bt.has_pass_1, FALSE)::BOOLEAN AS has_pass_1, "
            "COALESCE(bt.has_pass_2, FALSE)::BOOLEAN AS has_pass_2, "
            "COALESCE(bt.has_pass_3, FALSE)::BOOLEAN AS has_pass_3, "
            "COALESCE(bt.has_pass_4, FALSE)::BOOLEAN AS has_pass_4"
        )
        tr_select = ", ".join(
            [f"COALESCE(tr.has_road_{rc}, FALSE)::BOOLEAN AS has_road_{rc}" for rc in ROAD_CLASSES]
            + [f"COALESCE(tr.has_route_{m}, FALSE)::BOOLEAN AS has_route_{m}" for m in TRANSIT_MODES]
            + [f"COALESCE(tr.has_stop_{m}, FALSE)::BOOLEAN AS has_stop_{m}" for m in TRANSIT_MODES]
        )
        flag_cols = ParquetContractValidator.get_accessibility_flag_columns(self.config)
        flag_select = ", ".join([
            f"COALESCE(map_extract(c.accessibility_flags, '{fc}')[1], FALSE)::BOOLEAN AS {fc}"
            for fc in flag_cols
        ])
        extra_flags = f", {flag_select}" if flag_select else ""

        self.conn.execute(f"""
            CREATE TABLE {output_table_name} AS
            SELECT
                c.h3_res11::BIGINT AS h3_res11,
                c.h3_res10::BIGINT AS h3_res10,
                c.h3_res9::BIGINT AS h3_res9,
                c.h3_res8::BIGINT AS h3_res8,
                {bld_select},
                {topo_select},
                {tr_select}
                {extra_flags}
            FROM tmp_target_res11 c
            LEFT JOIN tmp_res11_bld_topo bt ON c.h3_res11 = bt.h3_res11
            LEFT JOIN tmp_res11_trans tr ON c.h3_res11 = tr.h3_res11
            ORDER BY c.h3_res11, c.h3_res10, c.h3_res9, c.h3_res8
        """)
        log_perf("1. Targeted Res 11 C++ Clipping & Flat Boolean Unpacking", t0, "build_wide_feature_table_res11", conn=self.conn)