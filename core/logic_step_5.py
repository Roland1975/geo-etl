# core/logic_step_5.py
# VERSION ID: LGC40
import duckdb
import logging
from typing import Optional

logger = logging.getLogger(__name__)

class Step5MetricsProcessor:
    """
    [REG-METRICS-01] Accessibility Metrics Engine.
    Performs EQUI-JOIN between Step 4 Coverage Matrices and Step 3 Feature Store.
    Resolves multi-overlap double counting natively.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")

    def process_metrics(self, matrix_expr: str, fs_expr: str, output_table_name: str, resolution: int) -> None:
        try:
            # [GLOBAL-ARC-15] Verify tables and columns dynamically
            self.conn.execute(f"DESCRIBE SELECT * FROM {matrix_expr}")
            self.conn.execute(f"DESCRIBE SELECT * FROM {fs_expr}")
        except duckdb.BinderException:
            logger.warning(f"[GLOBAL-ARC-14] Missing inputs for {output_table_name}. Generating Empty State contract.")
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT 
                    NULL::BIGINT AS origin_h3,
                    NULL::GEOMETRY AS origin_centroid,
                    NULL::VARCHAR AS costing,
                    NULL::INTEGER AS contour,
                    0::INTEGER AS accessible_places_count,
                    []::VARCHAR[] AS accessible_places_ids
                WHERE 1=0
            """)
            return

        # [REG-METRICS-01] Matrix Unnesting & EQUI-JOIN with distinct aggregation
        sql_query = f"""
        WITH origins AS (
            -- Preserves all routed origins perfectly even if they intersect 0 physical POIs
            SELECT DISTINCT origin_h3, origin_centroid, costing, contour 
            FROM {matrix_expr}
        ),
        matrix_unnested AS (
            SELECT 
                origin_h3,
                unnest(coverage_res{resolution}.cells) AS h3_index
            FROM {matrix_expr}
        ),
        fs_joined AS (
            SELECT 
                m.origin_h3,
                unnest(fs.places_ids) AS place_id
            FROM matrix_unnested m
            INNER JOIN {fs_expr} fs ON m.h3_index = fs.h3_index
            WHERE fs.places_ids IS NOT NULL
        ),
        agg_places AS (
            SELECT 
                origin_h3,
                -- [REG-METRICS-01] Equivalent to list(DISTINCT unnest(places_ids)) resolving overlaps securely
                COUNT(DISTINCT place_id) AS accessible_places_count,
                list(DISTINCT place_id) AS accessible_places_ids
            FROM fs_joined
            GROUP BY origin_h3
        )
        SELECT 
            o.origin_h3,
            o.origin_centroid,
            o.costing,
            o.contour,
            COALESCE(a.accessible_places_count, 0::INTEGER) AS accessible_places_count,
            COALESCE(a.accessible_places_ids, []::VARCHAR[]) AS accessible_places_ids
        FROM origins o
        LEFT JOIN agg_places a ON o.origin_h3 = a.origin_h3
        """
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")