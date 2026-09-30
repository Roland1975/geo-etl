# core/logic_step_3.py
# VERSION ID: LGC51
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
        Unpacks 'siblings_ids' to restore entities compressed during Deduplication [REG-FLT-DEDUP-01].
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
                    []::VARCHAR[] AS buildings_part_ids,
                    []::VARCHAR[] AS transportation_segment_ids,
                    []::VARCHAR[] AS transportation_connector_ids,
                    []::VARCHAR[] AS addresses_ids,
                    []::VARCHAR[] AS infrastructure_ids,
                    []::VARCHAR[] AS water_ids,
                    []::VARCHAR[] AS bathymetry_ids,
                    []::VARCHAR[] AS land_use_ids,
                    []::VARCHAR[] AS land_ids,
                    []::VARCHAR[] AS land_cover_ids,
                    []::VARCHAR[] AS divisions_ids,
                    []::VARCHAR[] AS divisions_area_ids,
                    []::VARCHAR[] AS divisions_boundary_ids,
                    []::VARCHAR[] AS transit_stops_ids,
                    []::VARCHAR[] AS transit_routes_ids
                WHERE 1=0
            """)
            return

        h3_col = f"h3_res{resolution}"
        
        # 1. Unify and Unnest all sources dynamically, unpacking siblings_ids [REG-FLT-DEDUP-01]
        union_queries = []
        for tbl in source_tables:
            try:
                desc = self.conn.execute(f"DESCRIBE SELECT * FROM {tbl}").fetchall()
                cols = [r[0] for r in desc]
                has_siblings = "siblings_ids" in cols
            except duckdb.BinderException:
                has_siblings = False

            # Concatenates the master ID with its deduplicated siblings to fully restore volumetry
            if has_siblings:
                id_expr = "unnest(list_concat([id], COALESCE(siblings_ids, []::VARCHAR[])))"
            else:
                id_expr = "id"

            # Safely unnest the target resolution array to create a 1-N flat spatial map per feature
            union_queries.append(f"""
                SELECT id, theme, type, unnest(h3_array) AS h3_index 
                FROM (
                    SELECT {id_expr} AS id, theme, type, {h3_col} AS h3_array 
                    FROM {tbl} 
                    WHERE {h3_col} IS NOT NULL
                )
            """)
        
        unified_sql = " UNION ALL ".join(union_queries)
        
        self.conn.execute(f"""
            CREATE TEMP TABLE tmp_unified_nodes AS 
            {unified_sql}
        """)
        t0 = log_perf("1. Array Unnesting, Sibling Extraction & Map Build", t0, context_id)

        # 2. Anti-Explosion Deduplication & Horizontalization [REG-H3-SCH-02]
        # Exhaustive schema extraction ensuring zero data leak
        aggregation_sql = f"""
            CREATE TABLE {output_table_name} AS 
            SELECT 
                h3_index,
                CAST(h3_index AS VARCHAR) AS h3_index_str,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'places'), []::VARCHAR[]) AS places_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'buildings' AND type = 'building'), []::VARCHAR[]) AS buildings_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'buildings' AND type = 'building_part'), []::VARCHAR[]) AS buildings_part_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'transportation' AND type = 'segment'), []::VARCHAR[]) AS transportation_segment_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'transportation' AND type = 'connector'), []::VARCHAR[]) AS transportation_connector_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'addresses'), []::VARCHAR[]) AS addresses_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'infrastructure'), []::VARCHAR[]) AS infrastructure_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'water'), []::VARCHAR[]) AS water_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'bathymetry'), []::VARCHAR[]) AS bathymetry_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'land_use'), []::VARCHAR[]) AS land_use_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'land'), []::VARCHAR[]) AS land_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'base' AND type = 'land_cover'), []::VARCHAR[]) AS land_cover_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'divisions' AND type = 'division'), []::VARCHAR[]) AS divisions_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'divisions' AND type = 'division_area'), []::VARCHAR[]) AS divisions_area_ids,
                COALESCE(list(DISTINCT id) FILTER (WHERE theme = 'divisions' AND type = 'division_boundary'), []::VARCHAR[]) AS divisions_boundary_ids,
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