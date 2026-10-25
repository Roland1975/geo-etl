# core/logic_build_division_store.py
# VERSION ID: 06

import time
import logging
from typing import Any, Dict, List, Optional, Tuple
import duckdb

from core.base_processor import BaseProcessor
from core.parquet_contracts import ParquetContractValidator
from core.udfs_polyfill_flat import polyfill_divisions_to_flat_arrow_table
from core.utils_assertions import enforce_strict_multipart_geometry
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

DIVISION_LEVELS: List[Tuple[int, str, Tuple[str, ...]]] = [
    (1, "L1_country", ("country", "dependency")),
    (2, "L2_region", ("region", "macroregion")),
    (3, "L3_admin", ("county", "localadmin", "macrocounty")),
    (4, "L4_locality", ("locality", "borough")),
    (5, "L5_neighborhood", ("neighborhood", "microhood", "macrohood")),
]


class DivisionStoreProcessor(BaseProcessor):
    """
    [GLOBAL-ARC-10], [GLOBAL-ARC-14], [GLOBAL-ARC-25], [GLOBAL-ARC-31], [GLOBAL-ARC-33],
    [GLOBAL-ARC-37], [GLOBAL-ARC-45], [GLOBAL-ARC-49] & [GLOBAL-ARC-50]
    Administrative Division Store Processor (5 Hierarchical Contour Tables L1..L5 in EPSG:3812
    + 1 Flat H3 Res 9 Spatial Bridge Table without SQL UNNEST).
    """
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        toi_bbox: Optional[List[float]] = None,
        active_h3_resolution: Optional[int] = None,
        point_fallback_buffer_m: Optional[float] = None,
        config: Optional[Dict[str, Any]] = None
    ) -> None:
        super().__init__(conn, config=config, load_spatial=True)
        self.toi_bbox: List[float] = (
            list(toi_bbox) if toi_bbox is not None else [float(x) for x in self.config["global.toi"]]
        )
        self.active_h3_resolution: int = (
            int(active_h3_resolution)
            if active_h3_resolution is not None
            else int(self.config["global.active_h3_resolution"])
        )
        self.point_fallback_buffer_m: float = (
            float(point_fallback_buffer_m)
            if point_fallback_buffer_m is not None
            else float(self.config["build_division_store.point_fallback_buffer_m"])
        )

    def _create_all_empty(self, level_tables: Dict[int, str], bridge_table_name: str) -> None:
        contour_contract = ParquetContractValidator.get_division_contour_contract()
        bridge_contract = ParquetContractValidator.get_division_bridge_contract()
        for tbl_name in level_tables.values():
            self.create_empty_contract_relation(tbl_name, contour_contract, is_view=False)
        self.create_empty_contract_relation(bridge_table_name, bridge_contract, is_view=False)

    def process_divisions(
        self,
        div_expr: Optional[str],
        area_expr: Optional[str],
        level_tables: Dict[int, str],
        bridge_table_name: str
    ) -> None:
        t0 = time.time()
        if not div_expr and not area_expr:
            logger.warning("[GLOBAL-ARC-14] Empty state detected for build_division_store.")
            self._create_all_empty(level_tables, bridge_table_name)
            return

        min_lon, min_lat, max_lon, max_lat = self.toi_bbox
        bbox_wkt = f"POLYGON(({min_lon} {min_lat}, {min_lon} {max_lat}, {max_lon} {max_lat}, {max_lon} {min_lat}, {min_lon} {min_lat}))"
        bbox_cond = f"ST_XMax(geometry) >= {min_lon} AND ST_XMin(geometry) <= {max_lon} AND ST_YMax(geometry) >= {min_lat} AND ST_YMin(geometry) <= {max_lat}"

        if area_expr and self.get_relation_columns(area_expr):
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_div_areas AS
                SELECT COALESCE(NULLIF(CAST(misc.division_id AS VARCHAR), ''), id) AS division_id,
                       FIRST(CAST(misc.subtype AS VARCHAR)) AS subtype, FIRST(CAST(misc.admin_level AS INTEGER)) AS admin_level,
                       FIRST(CAST(misc.country AS VARCHAR)) AS country, FIRST(CAST(misc.region AS VARCHAR)) AS region,
                       FIRST(CAST(misc.name AS VARCHAR)) AS name, FIRST(CAST(misc.name_fr AS VARCHAR)) AS name_fr,
                       FIRST(CAST(misc.name_nl AS VARCHAR)) AS name_nl, ST_Multi(ST_Union_Agg(geometry)) AS area_geom_wgs84
                FROM {area_expr}
                WHERE geometry IS NOT NULL AND {bbox_cond} AND ST_Intersects(geometry, ST_GeomFromText('{bbox_wkt}'))
                GROUP BY 1
            """)
        else:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_div_areas AS SELECT ''::VARCHAR AS division_id, ''::VARCHAR AS subtype, 0::INTEGER AS admin_level, ''::VARCHAR AS country, ''::VARCHAR AS region, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::GEOMETRY AS area_geom_wgs84 WHERE 1=0")

        if div_expr and self.get_relation_columns(div_expr):
            self.conn.execute(f"""
                CREATE OR REPLACE TEMP TABLE tmp_div_nodes AS
                SELECT id AS division_id,
                       COALESCE(NULLIF(CAST(misc.parent_division_id AS VARCHAR), ''), CASE WHEN misc.hierarchy IS NOT NULL AND len(misc.hierarchy) >= 2 THEN misc.hierarchy[len(misc.hierarchy) - 1].division_id ELSE NULL END) AS parent_division_id,
                       CAST(misc.subtype AS VARCHAR) AS subtype, CAST(misc.admin_level AS INTEGER) AS admin_level,
                       CAST(misc.country AS VARCHAR) AS country, CAST(misc.region AS VARCHAR) AS region,
                       CAST(misc.name AS VARCHAR) AS name, CAST(misc.name_fr AS VARCHAR) AS name_fr,
                       CAST(misc.name_nl AS VARCHAR) AS name_nl, geometry AS node_geom_wgs84
                FROM {div_expr}
                WHERE id IN (SELECT division_id FROM tmp_div_areas) OR (geometry IS NOT NULL AND {bbox_cond});

                CREATE OR REPLACE TEMP TABLE tmp_hierarchy_links AS
                WITH raw_h AS (
                    SELECT misc.hierarchy AS h, generate_subscripts(misc.hierarchy, 1) AS idx
                    FROM {div_expr} WHERE misc.hierarchy IS NOT NULL AND len(misc.hierarchy) >= 2
                )
                SELECT h[idx].division_id::VARCHAR AS child_id, FIRST(h[idx - 1].division_id::VARCHAR) AS parent_id
                FROM raw_h WHERE idx > 1 AND h[idx].division_id IS NOT NULL AND h[idx - 1].division_id IS NOT NULL
                GROUP BY 1;
            """)
        else:
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_div_nodes AS SELECT ''::VARCHAR AS division_id, NULL::VARCHAR AS parent_division_id, ''::VARCHAR AS subtype, 0::INTEGER AS admin_level, ''::VARCHAR AS country, ''::VARCHAR AS region, ''::VARCHAR AS name, ''::VARCHAR AS name_fr, ''::VARCHAR AS name_nl, NULL::GEOMETRY AS node_geom_wgs84 WHERE 1=0")
            self.conn.execute("CREATE OR REPLACE TEMP TABLE tmp_hierarchy_links AS SELECT ''::VARCHAR AS child_id, ''::VARCHAR AS parent_id WHERE 1=0")

        self.conn.execute(f"""
            CREATE OR REPLACE TEMP TABLE tmp_reconciled_divisions AS
            WITH merged AS (
                SELECT COALESCE(a.division_id, n.division_id) AS division_id,
                       COALESCE(n.parent_division_id, hl.parent_id) AS parent_division_id,
                       COALESCE(NULLIF(a.subtype, ''), n.subtype) AS subtype, COALESCE(a.admin_level, n.admin_level) AS admin_level,
                       COALESCE(NULLIF(a.country, ''), n.country) AS country, COALESCE(NULLIF(a.region, ''), n.region) AS region,
                       COALESCE(NULLIF(a.name, ''), n.name) AS name,
                       COALESCE(NULLIF(a.name_fr, ''), n.name_fr, NULLIF(a.name, ''), n.name) AS name_fr,
                       COALESCE(NULLIF(a.name_nl, ''), n.name_nl, NULLIF(a.name, ''), n.name) AS name_nl,
                       a.area_geom_wgs84, n.node_geom_wgs84,
                       COALESCE(a.area_geom_wgs84, n.node_geom_wgs84) AS eff_geom_wgs84,
                       CASE WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('country', 'dependency') THEN 1
                            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('region', 'macroregion') THEN 2
                            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('county', 'localadmin', 'macrocounty') THEN 3
                            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('locality', 'borough') THEN 4
                            WHEN COALESCE(NULLIF(a.subtype, ''), n.subtype) IN ('neighborhood', 'microhood', 'macrohood') THEN 5
                            ELSE 0 END AS hierarchy_level
                FROM tmp_div_areas a
                FULL OUTER JOIN tmp_div_nodes n ON a.division_id = n.division_id
                LEFT JOIN tmp_hierarchy_links hl ON COALESCE(a.division_id, n.division_id) = hl.child_id
            ),
            filtered AS (
                SELECT * FROM merged WHERE hierarchy_level BETWEEN 1 AND 5 AND eff_geom_wgs84 IS NOT NULL
            )
            SELECT f.division_id::VARCHAR AS division_id,
                   COALESCE(
                       f.parent_division_id,
                       (
                           SELECT p.division_id FROM filtered p
                           WHERE p.hierarchy_level < f.hierarchy_level
                             AND ST_Intersects(p.eff_geom_wgs84, f.eff_geom_wgs84)
                           ORDER BY p.hierarchy_level DESC, ST_Area(p.eff_geom_wgs84) ASC, p.division_id ASC
                           LIMIT 1
                       ),
                       (
                           SELECT FIRST(p.division_id ORDER BY p.division_id)
                           FROM filtered p WHERE p.hierarchy_level = f.hierarchy_level - 1
                       )
                   )::VARCHAR AS parent_division_id,
                   f.hierarchy_level::INTEGER AS hierarchy_level, f.subtype::VARCHAR AS subtype, f.admin_level::INTEGER AS admin_level,
                   f.country::VARCHAR AS country, f.region::VARCHAR AS region, f.name::VARCHAR AS name,
                   f.name_fr::VARCHAR AS name_fr, f.name_nl::VARCHAR AS name_nl,
                   CASE WHEN f.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(f.area_geom_wgs84) = FALSE
                        THEN ST_Multi(ST_Transform(f.area_geom_wgs84, 'OGC:CRS84', 'EPSG:3812', true))::GEOMETRY('EPSG:3812')
                        WHEN f.node_geom_wgs84 IS NOT NULL AND ST_GeometryType(f.node_geom_wgs84) IN ('POLYGON', 'MULTIPOLYGON')
                        THEN ST_Multi(ST_Transform(f.node_geom_wgs84, 'OGC:CRS84', 'EPSG:3812', true))::GEOMETRY('EPSG:3812')
                        ELSE ST_Multi(ST_Buffer(ST_Transform(f.node_geom_wgs84, 'OGC:CRS84', 'EPSG:3812', true), {self.point_fallback_buffer_m}))::GEOMETRY('EPSG:3812') END AS geometry,
                   CASE WHEN f.area_geom_wgs84 IS NOT NULL AND ST_IsEmpty(f.area_geom_wgs84) = FALSE
                        THEN ST_AsWKB(ST_Intersection(f.area_geom_wgs84, ST_GeomFromText('{bbox_wkt}')))
                        ELSE ST_AsWKB(f.node_geom_wgs84) END AS geom_wkb_wgs84
            FROM filtered f
        """)

        for lvl, _, _ in DIVISION_LEVELS:
            tbl_name = level_tables[lvl]
            self.conn.execute(
                f"CREATE TABLE {tbl_name} AS SELECT division_id, parent_division_id, hierarchy_level, subtype, admin_level, "
                f"country, region, name, name_fr, name_nl, geometry::GEOMETRY('EPSG:3812') AS geometry "
                f"FROM tmp_reconciled_divisions WHERE hierarchy_level = {lvl} ORDER BY division_id"
            )
            enforce_strict_multipart_geometry(self.conn, tbl_name, "geometry", "MULTIPOLYGON")

        arrow_divs = self.conn.execute(
            "SELECT division_id, parent_division_id, hierarchy_level, subtype, name, name_fr, name_nl, geom_wkb_wgs84 "
            "FROM tmp_reconciled_divisions WHERE geom_wkb_wgs84 IS NOT NULL ORDER BY hierarchy_level, division_id"
        ).to_arrow_table()
        arrow_bridge = polyfill_divisions_to_flat_arrow_table(
            arrow_divs, target_res=self.active_h3_resolution, parent_res=max(0, self.active_h3_resolution - 1)
        )
        self.conn.register("tmp_arrow_div_bridge", arrow_bridge)
        self.conn.execute(
            f"CREATE TABLE {bridge_table_name} AS SELECT h3_cell::BIGINT AS h3_cell, parent_h3_cell::BIGINT AS parent_h3_cell, "
            f"hierarchy_level::INTEGER AS hierarchy_level, division_id::VARCHAR AS division_id, parent_division_id::VARCHAR AS parent_division_id, "
            f"subtype::VARCHAR AS subtype, name::VARCHAR AS name, name_fr::VARCHAR AS name_fr, name_nl::VARCHAR AS name_nl "
            f"FROM tmp_arrow_div_bridge ORDER BY h3_cell, hierarchy_level, division_id"
        )
        self.conn.unregister("tmp_arrow_div_bridge")
        log_perf("1. 5-Level Division Contours & Flat H3 Res 9 Bridge", t0, "build_division_store", conn=self.conn)