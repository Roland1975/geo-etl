# core/logic_topology_face_to_face.py
# VERSION ID: 24

import duckdb
import logging
import time
from pathlib import Path
from typing import Dict, Any, Optional

from core.base_processor import BaseProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)


class TopologyProcessor(BaseProcessor):
    """
    [GLOBAL-ARC-12] & [GLOBAL-ARC-31] Dynamic Feature Processing engine for Street-to-Building Topology
    inheriting BaseProcessor.
    [GLOBAL-ARC-20] & [GLOBAL-ARC-49] Exploits vectorized PyArrow spatial & H3 UDFs.
    [REG-GEO-02] & [REG-GEO-04] Executes Ray-Casting via metric buffered boundaries (Concentric Waves),
    single-pass WGS84 projection in Table A with strict EPSG:3812 CRS preservation [GLOBAL-ARC-37],
    and H3 Res 9 macro_h3 EQUI-JOIN + Cartesian BBOX coordinate pre-filtering prior to ST_Contains in Table B.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _generate_empty_states(self, out_table_a: str, out_table_b: str) -> None:
        """
        [GLOBAL-ARC-14] Empty State Resilience.
        [GLOBAL-ARC-37] Preserves explicit EPSG:3812 CRS metadata on ray_pt_3812 via BaseProcessor.
        """
        logger.warning(f"[GLOBAL-ARC-14] Empty inputs detected. Generating empty contracts for {out_table_a} and {out_table_b}.")
        contract_a = ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="rays")
        contract_b = ParquetContractValidator._get_contract("exec_topology_face_to_face", feature_type="store")
        self.create_empty_contract_relation(out_table_a, contract_a, is_view=False)
        self.create_empty_contract_relation(out_table_b, contract_b, is_view=False)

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
        Exploits parent entity_id across clipped road and building fragments [REG-GEO-02].
        """
        context_id = "topology_face_to_face"
        t0 = time.time()

        try:
            res_roads = self.conn.execute(f"SELECT COUNT(*) FROM {road_expr}").fetchone()
            res_bld = self.conn.execute(f"SELECT COUNT(*) FROM {bld_expr}").fetchone()

            if not res_roads or res_roads[0] == 0 or not res_bld or res_bld[0] == 0:
                self._generate_empty_states(out_table_a, out_table_b)
                return

            road_desc = self.conn.execute(f"DESCRIBE SELECT * FROM {road_expr}").fetchall()
            road_cols = [str(r[0]) for r in road_desc]
            road_id_expr = "COALESCE(entity_id, id)" if "entity_id" in road_cols else "id"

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

            self.conn.execute(f"""
                CREATE TEMP TABLE tmp_roads_base AS
                SELECT {road_id_expr} AS segment_id, misc['class'] AS class, geometry
                FROM {road_expr}
                WHERE geometry IS NOT NULL
            """)

            union_sql = "\nUNION ALL\n".join(union_queries)
            self.conn.execute(f"CREATE TEMP TABLE tmp_raw_rays AS {union_sql}")
            self.conn.execute("DROP TABLE IF EXISTS tmp_roads_base")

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

            active_res = int(self.config["global.active_h3_resolution"]) if "global.active_h3_resolution" in self.config else 9
            bld_desc = self.conn.execute(f"DESCRIBE SELECT * FROM {bld_expr}").fetchall()
            bld_cols = [str(r[0]) for r in bld_desc]
            bld_id_expr = "COALESCE(entity_id, id)" if "entity_id" in bld_cols else "id"
            target_h3_col = f"h3_res{active_res}"

            if target_h3_col in bld_cols:
                bld_h3_col = target_h3_col
            else:
                h3_candidates = [c for c in bld_cols if c.startswith("h3_res")]
                bld_h3_col = h3_candidates[0] if h3_candidates else target_h3_col
                if bld_h3_col.startswith("h3_res") and bld_h3_col[6:].isdigit():
                    active_res = int(bld_h3_col[6:])

            table_b_tpl = Path("core/sql/topology_face_to_face_table_b.sql").read_text(encoding="utf-8").strip().rstrip(";")
            sql_table_b = table_b_tpl.format(
                bld_expr=bld_expr,
                out_table_a=out_table_a,
                bld_id_expr=bld_id_expr,
                bld_h3_col=bld_h3_col,
                active_res=active_res
            )
            self.conn.execute(f"CREATE TABLE {out_table_b} AS {sql_table_b}")
            log_perf("2. Building-Centric Cross-Join & 1-N Occlusion (Table B)", t0, context_id, conn=self.conn)

        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical failure during Topology Face-to-Face extraction: {e}")
            raise e