# core/logic_step_3.py
# VERSION ID: LGC47
import duckdb
import time
import logging
from typing import List

from core.utils_execution import log_perf

logger = logging.getLogger(__name__)

class Step3Processor:
    """
    [GLOBAL-ARC-12] Dynamic Feature Processing engine for Spatial Feature Store.
    [REG-H3-SCH-02] Horizontalizes entities into a Node Schema via strict spatial EQUI-JOIN.
    Replaces legacy 1-N geometric clipping.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn

    def process_feature_store(self, source_tables: List[str], output_table_name: str, resolution: int) -> None:
        """
        Consolidates filtered entities from Step 2 into a strictly spatialized Node Schema.
        Leverages DuckDB EQUI-JOIN and list(DISTINCT id) to prevent statistical explosion [GLOBAL-ARC-23].
        """
        context_id = "feature_store_build"
        t0 = time.time()

        if not source_tables:
            logger.warning("[GLOBAL-ARC-14] No source tables provided. Triggering empty state logic.")
            self.conn.execute(f"""
                CREATE TABLE {output_table_name} AS 
                SELECT 
                    NULL::BIGINT AS h3_index, 
                    NULL::VARCHAR AS h3_index_str, 
                    []::VARCHAR[] AS places_ids, 
                    []::VARCHAR[] AS buildings_ids, 
                    []::VARCHAR[] AS transportation_segment_ids,
                    []::VARCHAR[] AS transportation_connector_ids,
                    []::VARCHAR[] AS addresses_ids,
                    []::VARCHAR[] AS infrastructure_ids,
                    []::VARCHAR[] AS water_ids,
                    []::VARCHAR[] AS land_use_ids,
                    []::VARCHAR[] AS transit_stops_ids,
                    []::VARCHAR[] AS transit_routes_ids
                WHERE 1=0
            """)
            return

        h3_col = f"h3_res{resolution}"
        
        # 1. Unify and Unnest all sources dynamically
        union_queries = []
        for tbl in source_tables:
            # Safely unnest the target resolution array to create a 1-N flat spatial map per feature
            union_queries.append(f"""
                SELECT id, theme, type, unnest({h3_col}) AS h3_index 
                FROM {tbl} 
                WHERE {h3_col} IS NOT NULL
            """)
        
        unified_sql = " UNION ALL ".join(union_queries)
        
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_unified_nodes AS 
            {unified_sql}
        """)
        t0 = log_perf("1. Array Unnesting & Unified Spatial Map Build", t0, context_id)

        # 2. Anti-Explosion Deduplication & Horizontalization [REG-H3-SCH-02]
        # Using COALESCE to ensure strictly typed empty arrays [] instead of NULLs
        aggregation_sql = f"""
            CREATE TABLE {output_table_name} AS 
            SELECT 
                h3_index,
                CAST(h3_index AS VARCHAR) AS h3_index_str,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'places'), []::VARCHAR[]) AS places_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'buildings'), []::VARCHAR[]) AS buildings_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'transportation' AND type = 'segment'), []::VARCHAR[]) AS transportation_segment_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'transportation' AND type = 'connector'), []::VARCHAR[]) AS transportation_connector_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'addresses'), []::VARCHAR[]) AS addresses_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'infrastructure'), []::VARCHAR[]) AS infrastructure_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'water'), []::VARCHAR[]) AS water_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'land_use'), []::VARCHAR[]) AS land_use_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'transit' AND type = 'stop'), []::VARCHAR[]) AS transit_stops_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'transit' AND type = 'route'), []::VARCHAR[]) AS transit_routes_ids
            FROM tmp_unified_nodes
            GROUP BY h3_index
            ORDER BY h3_index
        """
        self.conn.execute(aggregation_sql)
        log_perf("2. Spatial EQUI-JOIN Aggregation (Node Schema Built)", t0, context_id)
        
        # Clean up temporary footprint
        self.conn.execute("DROP TABLE tmp_unified_nodes")