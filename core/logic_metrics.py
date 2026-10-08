# core/logic_metrics.py
# VERSION ID: 03
import duckdb
import logging
from typing import Optional

from core.parquet_contracts import ParquetContractValidator

logger = logging.getLogger(__name__)

class MetricsConsolidationProcessor:
    """
    [REG-METRICS-01] Accessibility Metrics Engine.
    Performs Flattened EQUI-JOIN between Coverage Matrix tables and the Feature Store.
    Resolves multi-overlap double counting natively.
    Includes GTFS Multimodal node and Building integration.
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn
        self.conn.execute("INSTALL spatial; LOAD spatial;")

    def process_metrics(self, matrix_expr: str, fs_expr: str, output_table_name: str, target_res: int) -> None:
        try:
            # [GLOBAL-ARC-15] Verify tables and columns dynamically
            self.conn.execute(f"DESCRIBE SELECT * FROM {matrix_expr}")
            self.conn.execute(f"DESCRIBE SELECT * FROM {fs_expr}")
        except duckdb.BinderException:
            logger.warning(f"[GLOBAL-ARC-14] Missing inputs for {output_table_name}. Generating Empty State contract.")
            
            # [GLOBAL-ARC-14] Dynamic Empty Fallback referencing SSOT [GLOBAL-ARC-30]
            contract = ParquetContractValidator.get_metrics_schema_contract()
            empty_cols = []
            for col_name, col_type_expected in contract.items():
                if col_type_expected.endswith('[]'):
                    empty_cols.append(f"[]::{col_type_expected} AS {col_name}")
                elif col_type_expected == 'INTEGER':
                    empty_cols.append(f"0::INTEGER AS {col_name}")
                else:
                    empty_cols.append(f"NULL::{col_type_expected} AS {col_name}")
            
            empty_sql = ", ".join(empty_cols)
            self.conn.execute(f"CREATE TABLE {output_table_name} AS SELECT {empty_sql} WHERE 1=0")
            return

        cell_col = f"h3_cell_res{target_res}"

        # [REG-METRICS-01] Flattened INNER JOIN with distinct aggregation (Multimodal)
        # Calculates intersections independently to avoid ZIP arrays interference
        # Fully relies on native BIGINT spatial keys.
        sql_query = f"""
        WITH origins AS (
            -- Preserves all routed origins perfectly even if they intersect 0 physical entities
            SELECT DISTINCT origin_h3, costing, contour 
            FROM {matrix_expr}
        ),
        fs_joined AS (
            SELECT 
                m.origin_h3,
                fs.places_ids,
                fs.transit_stops_ids,
                fs.buildings_ids
            FROM {matrix_expr} m
            INNER JOIN {fs_expr} fs ON m.{cell_col} = fs.h3_index
        ),
        unnested_places AS (
            SELECT origin_h3, unnest(places_ids) AS place_id FROM fs_joined
        ),
        unnested_transit AS (
            SELECT origin_h3, unnest(transit_stops_ids) AS transit_stop_id FROM fs_joined
        ),
        unnested_buildings AS (
            SELECT origin_h3, unnest(buildings_ids) AS building_id FROM fs_joined
        ),
        agg_places AS (
            SELECT 
                origin_h3,
                COUNT(DISTINCT place_id) AS accessible_places_count,
                list(DISTINCT place_id) AS accessible_places_ids
            FROM unnested_places
            WHERE place_id IS NOT NULL
            GROUP BY origin_h3
        ),
        agg_transit AS (
            SELECT 
                origin_h3,
                COUNT(DISTINCT transit_stop_id) AS accessible_transit_stops_count,
                list(DISTINCT transit_stop_id) AS accessible_transit_stops_ids
            FROM unnested_transit
            WHERE transit_stop_id IS NOT NULL
            GROUP BY origin_h3
        ),
        agg_buildings AS (
            SELECT 
                origin_h3,
                COUNT(DISTINCT building_id) AS accessible_buildings_count,
                list(DISTINCT building_id) AS accessible_buildings_ids
            FROM unnested_buildings
            WHERE building_id IS NOT NULL
            GROUP BY origin_h3
        )
        SELECT 
            o.origin_h3,
            o.costing,
            o.contour,
            CAST(COALESCE(agg_p.accessible_places_count, 0) AS INTEGER) AS accessible_places_count,
            COALESCE(agg_p.accessible_places_ids, []::VARCHAR[]) AS accessible_places_ids,
            CAST(COALESCE(agg_t.accessible_transit_stops_count, 0) AS INTEGER) AS accessible_transit_stops_count,
            COALESCE(agg_t.accessible_transit_stops_ids, []::VARCHAR[]) AS accessible_transit_stops_ids,
            CAST(COALESCE(agg_b.accessible_buildings_count, 0) AS INTEGER) AS accessible_buildings_count,
            COALESCE(agg_b.accessible_buildings_ids, []::VARCHAR[]) AS accessible_buildings_ids
        FROM origins o
        LEFT JOIN agg_places agg_p ON o.origin_h3 = agg_p.origin_h3
        LEFT JOIN agg_transit agg_t ON o.origin_h3 = agg_t.origin_h3
        LEFT JOIN agg_buildings agg_b ON o.origin_h3 = agg_b.origin_h3
        """
        
        self.conn.execute(f"CREATE TABLE {output_table_name} AS {sql_query}")