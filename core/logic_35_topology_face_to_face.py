# core/logic_35_topology_face_to_face.py
# VERSION ID: 18
import duckdb
import logging
import time
from typing import Dict, Any

from core.udfs_spatial import register_core_spatial_udfs
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class TopologyProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Street-to-Building Topology.
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Exploits vectorized PyArrow spatial & H3 UDFs.
    [REG-GEO-02] & [REG-GEO-04] Executes Ray-Casting via metric buffered boundaries (Concentric Waves),
    single-pass WGS84 projection in Table A with strict EPSG:3812 CRS preservation [GLOBAL-ARC-37],
    and H3 Res 9 macro_h3 EQUI-JOIN + Cartesian BBOX coordinate pre-filtering prior to ST_Contains in Table B.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("LOAD spatial;")
        self._register_udfs()

    def _register_udfs(self) -> None:
        """
        [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
        Registers vectorized core spatial and H3 hierarchy UDFs.
        """
        register_core_spatial_udfs(self.conn)

    def _generate_empty_states(self, out_table_a: str, out_table_b: str) -> None:
        """
        [GLOBAL-ARC-14] Empty State Resilience.
        [GLOBAL-ARC-37] Preserves explicit EPSG:3812 CRS metadata on ray_pt_3812.
        """
        logger.warning(f"[GLOBAL-ARC-14] Empty inputs detected. Generating empty contracts for {out_table_a} and {out_table_b}.")

        self.conn.execute(f"""
            CREATE TABLE {out_table_a} (
                segment_id VARCHAR,
                class VARCHAR,
                pass_level INTEGER,
                ray_h3_res14 BIGINT,
                ray_pt_3812 GEOMETRY('EPSG:3812')
            )
        """)

        self.conn.execute(f"""
            CREATE TABLE {out_table_b} (
                building_id VARCHAR,
                facing_segments STRUCT(segment_id VARCHAR, class VARCHAR, distance_pass INTEGER, anchor_h3_res14 BIGINT)[]
            )
        """)

    def process_face_to_face(
        self,
        road_expr: str,
        bld_expr: str,
        out_table_a: str,
        out_table_b: str,
        road_params: Dict[str, Dict[str, Any]]
    ) -> None:
        """
        Generates Ray-Casting points (Table A) using Concentric Waves, and executes H3 Res 9 macro_h3 EQUI-JOIN
        + Cartesian BBOX pre-filtered occlusion resolution (Table B).
        Handles Corner Buildings explicitly via 1-N structural mapping [REG-GEO-02].
        """
        context_id = "alias_35__topology_face_to_face"
        t0 = time.time()

        try:
            res_roads = self.conn.execute(f"SELECT COUNT(*) FROM {road_expr}").fetchone()
            res_bld = self.conn.execute(f"SELECT COUNT(*) FROM {bld_expr}").fetchone()

            if not res_roads or res_roads[0] == 0 or not res_bld or res_bld[0] == 0:
                self._generate_empty_states(out_table_a, out_table_b)
                return

            union_queries = []
            for road_class, params in road_params.items():
                try:
                    distances = params["distances"]
                    active_passes = params["active_passes"]
                    seg = float(params["seg"])
                except KeyError as e:
                    logger.error(f"[GLOBAL-ARC-25] Missing configuration key in road_parameters for class '{road_class}': {e}")
                    raise e

                for pass_level in active_passes:
                    try:
                        dist = float(distances[pass_level - 1])
                    except IndexError:
                        error_msg = f"[GLOBAL-ARC-25] active_pass {pass_level} is out of bounds for distances list in class '{road_class}'."
                        logger.error(error_msg)
                        raise IndexError(error_msg)

                    union_queries.append(f"""
                        SELECT
                            segment_id,
                            class,
                            {pass_level} AS pass_level,
                            ST_GeomFromWKB(
                                unnest(
                                    ST_DumpPoints_UDF(
                                        ST_Segmentize_UDF(
                                            ST_AsWKB(ST_Boundary(ST_Buffer(geometry, {dist}))),
                                            {seg}
                                        )
                                    )
                                )
                            ) AS ray_pt_3812
                        FROM tmp_roads_base
                        WHERE class = '{road_class}'
                    """)

            if not union_queries:
                self._generate_empty_states(out_table_a, out_table_b)
                return

            # Materialize active roads once in RAM instead of scanning Parquet 16 times
            self.conn.execute(f"""
                CREATE TEMP TABLE tmp_roads_base AS
                SELECT id AS segment_id, misc['class'] AS class, geometry
                FROM {road_expr}
                WHERE geometry IS NOT NULL
            """)

            union_sql = "\nUNION ALL\n".join(union_queries)
            self.conn.execute(f"CREATE TEMP TABLE tmp_raw_rays AS {union_sql}")
            self.conn.execute("DROP TABLE IF EXISTS tmp_roads_base")

            # Single-pass ST_Transform CTE + Vectorized PyArrow h3_latlng_to_cell_udf + Explicit EPSG:3812 CRS [GLOBAL-ARC-37]
            sql_table_a = f"""
                CREATE TABLE {out_table_a} AS
                WITH projected_rays AS (
                    SELECT
                        segment_id,
                        class,
                        pass_level,
                        ray_pt_3812,
                        ST_Transform(ray_pt_3812, 'EPSG:3812', 'OGC:CRS84') AS ray_pt_wgs84
                    FROM tmp_raw_rays
                    WHERE ray_pt_3812 IS NOT NULL
                )
                SELECT
                    segment_id,
                    class,
                    pass_level,
                    h3_latlng_to_cell_udf(ST_Y(ray_pt_wgs84), ST_X(ray_pt_wgs84), 14) AS ray_h3_res14,
                    ray_pt_3812::GEOMETRY('EPSG:3812') AS ray_pt_3812
                FROM projected_rays
            """
            self.conn.execute(sql_table_a)
            self.conn.execute("DROP TABLE IF EXISTS tmp_raw_rays")
            t0 = log_perf("1. Ray-Casting Buffer Generation (Table A)", t0, context_id, conn=self.conn)

            # [REG-GEO-02] & [GLOBAL-ARC-23] H3 Res 9 macro_h3 EQUI-JOIN + Cartesian BBOX coordinate filter prior to ST_Contains
            sql_table_b = f"""
                CREATE TABLE {out_table_b} AS
                WITH bld_macro AS (
                    SELECT
                        id AS building_id,
                        geometry AS bld_geom,
                        ST_XMin(geometry) AS xmin,
                        ST_XMax(geometry) AS xmax,
                        ST_YMin(geometry) AS ymin,
                        ST_YMax(geometry) AS ymax,
                        h3_to_parent_udf(unnest(h3_res10), 9) AS macro_h3
                    FROM {bld_expr}
                    WHERE geometry IS NOT NULL AND h3_res10 IS NOT NULL
                ),
                rays_macro AS (
                    SELECT
                        segment_id,
                        class,
                        pass_level,
                        ray_h3_res14,
                        ray_pt_3812,
                        ST_X(ray_pt_3812) AS rx,
                        ST_Y(ray_pt_3812) AS ry,
                        h3_to_parent_udf(ray_h3_res14, 9) AS macro_h3
                    FROM {out_table_a}
                ),
                matches AS (
                    SELECT
                        b.building_id,
                        r.segment_id,
                        r.class,
                        r.ray_h3_res14,
                        r.pass_level,
                        MIN(r.pass_level) OVER(PARTITION BY b.building_id, r.segment_id) AS best_pass
                    FROM bld_macro b
                    JOIN rays_macro r ON b.macro_h3 = r.macro_h3
                    WHERE r.rx >= b.xmin AND r.rx <= b.xmax
                      AND r.ry >= b.ymin AND r.ry <= b.ymax
                      AND ST_Contains(b.bld_geom, r.ray_pt_3812)
                ),
                filtered_matches AS (
                    SELECT
                        building_id,
                        segment_id,
                        FIRST(class) AS class,
                        FIRST(ray_h3_res14) AS anchor_h3_res14,
                        best_pass AS distance_pass
                    FROM matches
                    WHERE pass_level = best_pass
                    GROUP BY building_id, segment_id, best_pass
                )
                SELECT
                    building_id,
                    list(
                        {{
                            'segment_id': segment_id,
                            'class': class,
                            'distance_pass': distance_pass,
                            'anchor_h3_res14': anchor_h3_res14
                        }}
                    ) AS facing_segments
                FROM filtered_matches
                GROUP BY building_id
            """
            self.conn.execute(sql_table_b)
            log_perf("2. Building-Centric Cross-Join & 1-N Occlusion (Table B)", t0, context_id, conn=self.conn)

        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical failure during Topology Face-to-Face extraction: {e}")
            raise e