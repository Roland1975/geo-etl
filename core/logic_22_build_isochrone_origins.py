# core/logic_22_build_isochrone_origins.py
# VERSION ID: 02
import duckdb
import time
import logging
from typing import Dict, Optional

from core.udfs_spatial import register_core_spatial_udfs
from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

class IsochroneOriginsProcessor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Routing Origins.
    Computes mathematically absolute H3 Res 15 centroids from the aggregated 
    network schemas to ensure Valhalla snaps accurately to the transport grid.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("LOAD spatial;")
        self._register_udfs()

    def _register_udfs(self) -> None:
        """
        [GLOBAL-ARC-29] UDF Idempotence & Connection Resilience.
        Registers core spatial functions and H3 boundary extraction.
        """
        register_core_spatial_udfs(self.conn)
        
        def _h3_to_polygon_wkt(h3_int: Optional[int]) -> Optional[str]:
            if h3_int is None: return None
            import h3
            try:
                h_str = hex(h3_int)[2:]
                boundary = h3.cell_to_boundary(h_str) if hasattr(h3, 'cell_to_boundary') else h3.h3_to_geo_boundary(h_str)  # type: ignore
                coords = [f"{pt[1]} {pt[0]}" for pt in boundary]
                if coords[0] != coords[-1]: coords.append(coords[0])
                return f"POLYGON(({', '.join(coords)}))"
            except Exception:
                return None
                
        try:
            self.conn.create_function("h3_to_polygon_wkt", _h3_to_polygon_wkt, [int], str, null_handling="special") # type: ignore
        except duckdb.NotImplementedException:
            pass

    def process_origins(self, source_tables: Dict[str, str], output_table_name: str, resolution: int) -> None:
        context_id = f"routing_origins_res{resolution}"
        t0 = time.time()
        
        if not source_tables:
            logger.warning("[GLOBAL-ARC-14] Empty state detected. No source tables provided for origins.")
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT NULL::BIGINT AS origin_h3_res10, NULL::BIGINT AS centroid_h3_res15, []::VARCHAR[] AS infra_types WHERE 1=0
            """)
            return

        union_queries = []
        for schema, tbl in source_tables.items():
            if schema == "transportation_segment":
                infra_expr = "misc['class']"
            else:
                infra_expr = "'transit_' || COALESCE(misc['route_type'], 'route')"
                
            h3_col = f"h3_res{resolution}"
            
            union_queries.append(f"""
                SELECT unnest({h3_col}) AS h3_cell, {infra_expr} AS infra_type
                FROM {tbl}
                WHERE {h3_col} IS NOT NULL
            """)

        if not union_queries:
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT NULL::BIGINT AS origin_h3_res10, NULL::BIGINT AS centroid_h3_res15, []::VARCHAR[] AS infra_types WHERE 1=0
            """)
            return
            
        unified_sql = " UNION ALL ".join(union_queries)
        self.conn.execute(f"CREATE TEMP TABLE tmp_unified_infra AS {unified_sql}")
        
        sql = f"""
        CREATE TABLE {output_table_name} AS 
        WITH grouped AS (
            SELECT 
                h3_cell AS origin_h3_res10,
                list(DISTINCT infra_type) AS infra_types
            FROM tmp_unified_infra
            GROUP BY h3_cell
        )
        SELECT 
            origin_h3_res10,
            h3_latlng_to_cell_udf(
                ST_Y(ST_Centroid(ST_GeomFromText(h3_to_polygon_wkt(origin_h3_res10)))), 
                ST_X(ST_Centroid(ST_GeomFromText(h3_to_polygon_wkt(origin_h3_res10)))), 
                15
            ) AS centroid_h3_res15,
            infra_types
        FROM grouped
        """
        
        self.conn.execute(sql)
        log_perf("1. Deterministic H3 Res 15 Origins Generation", t0, context_id, conn=self.conn)
        self.conn.execute("DROP TABLE tmp_unified_infra")