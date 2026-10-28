# core/logic_compute_metrics.py
# VERSION ID: 45

import logging
import time
from pathlib import Path
from typing import List, Dict, Any, Optional
import duckdb

from core.base_processor import BaseMapReduceProcessor
from core.parquet_contracts import ParquetContractValidator
from core.utils_execution import log_perf
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class MetricsComputeProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-25], [GLOBAL-ARC-42], [GLOBAL-ARC-44], [GLOBAL-ARC-45] & [GLOBAL-ARC-31]
    Unified Map-Reduce Distributed Scalar Metrics Engine inheriting BaseMapReduceProcessor.
    [REG-METRICS-01] Filters the Feature Store by compute_metrics.included_schemas, computes
    14 cartesian-ready scalar counts across contiguous Z-Order ranges of origin_h3_cell [GLOBAL-ARC-50],
    and assembles chunks via a Zero-RAM virtual VIEW.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    def _resolve_included_pairs_sql(self) -> str:
        raw_schemas = self.config["compute_metrics.included_schemas"]
        if not isinstance(raw_schemas, list) or not raw_schemas:
            raise ValueError("[GLOBAL-ARC-25] 'compute_metrics.included_schemas' must be a non-empty list.")
        clauses: List[str] = []
        for s in raw_schemas:
            clean = str(s).strip()
            if "_" in clean:
                theme, ftype = clean.split("_", 1)
                clauses.append(f"(fs.theme = '{theme}' AND fs.type = '{ftype}')")
        return " OR ".join(clauses) if clauses else "1=1"

    def _process_chunk(
        self,
        batch_origins: List[int],
        chunk_id: int,
        matrix_expr: str,
        fs_expr: str,
        chunks_dir: Path,
        cell_col: str,
        has_sem_cols: bool,
        included_filter_sql: str
    ) -> None:
        conn_thread, row_group_size = self.init_worker_connection(
            self.config,
            context_id=f"metrics_worker_{chunk_id}",
            throttle_pyarrow=False,
            load_spatial=True,
            register_udfs=True
        )
        try:
            min_orig = int(batch_origins[0])
            max_orig = int(batch_origins[-1])
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"

            prim_sel = "fs.primary_cat" if has_sem_cols else "'<NULL>'::VARCHAR AS primary_cat"
            sec_sel = "fs.secondary_cat" if has_sem_cols else "'<NULL>'::VARCHAR AS secondary_cat"

            sql = f"""
            COPY (
                WITH chunk_matrix AS (
                    SELECT
                        origin_h3_cell,
                        costing,
                        contour,
                        {cell_col} AS h3_cell
                    FROM {matrix_expr}
                    WHERE origin_h3_cell >= {min_orig} AND origin_h3_cell <= {max_orig}
                ),
                chunk_origins AS (
                    SELECT DISTINCT origin_h3_cell, costing, contour
                    FROM chunk_matrix
                ),
                joined_data AS (
                    SELECT
                        m.origin_h3_cell,
                        fs.theme,
                        fs.type,
                        fs.entity_id,
                        {prim_sel},
                        {sec_sel}
                    FROM chunk_matrix m
                    JOIN {fs_expr} fs ON m.h3_cell = fs.h3_index
                    WHERE ({included_filter_sql})
                )
                SELECT
                    o.origin_h3_cell,
                    o.costing,
                    o.contour,
                    COUNT(DISTINCT CASE WHEN j.theme = 'places' AND j.type = 'place' THEN j.entity_id END)::INTEGER AS accessible_places_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'base' AND j.type = 'land_use' AND (j.primary_cat IN ('park', 'recreation') OR j.secondary_cat IN ('park', 'recreation', 'garden', 'nature_reserve')) THEN j.entity_id END)::INTEGER AS accessible_parks_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_tram', '0', 'tram') THEN j.entity_id END)::INTEGER AS accessible_stops_tram_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_bus', '3', 'bus', '<NULL>') THEN j.entity_id END)::INTEGER AS accessible_stops_bus_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_metro', '1', 'metro') THEN j.entity_id END)::INTEGER AS accessible_stops_metro_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'stop' AND j.secondary_cat IN ('stop_rail', '2', 'rail') THEN j.entity_id END)::INTEGER AS accessible_stops_rail_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_tram', '0', 'tram') THEN j.entity_id END)::INTEGER AS accessible_routes_tram_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_bus', '3', 'bus', '<NULL>') THEN j.entity_id END)::INTEGER AS accessible_routes_bus_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_metro', '1', 'metro') THEN j.entity_id END)::INTEGER AS accessible_routes_metro_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transit' AND j.type = 'route' AND j.secondary_cat IN ('route_rail', '2', 'rail') THEN j.entity_id END)::INTEGER AS accessible_routes_rail_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'primary' THEN j.entity_id END)::INTEGER AS accessible_roads_primary_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'secondary' THEN j.entity_id END)::INTEGER AS accessible_roads_secondary_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'tertiary' THEN j.entity_id END)::INTEGER AS accessible_roads_tertiary_count,
                    COUNT(DISTINCT CASE WHEN j.theme = 'transportation' AND j.type = 'segment' AND j.primary_cat = 'residential' THEN j.entity_id END)::INTEGER AS accessible_roads_residential_count
                FROM chunk_origins o
                LEFT JOIN joined_data j ON o.origin_h3_cell = j.origin_h3_cell
                GROUP BY o.origin_h3_cell, o.costing, o.contour
                ORDER BY o.origin_h3_cell
            ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """
            conn_thread.execute(sql)

            logger.info(
                f"       -> [Worker {chunk_id}] Flushed {len(batch_origins)} Z-Ordered origins to disk... | {format_dual_docker_telemetry()}"
            )
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Metrics Worker {chunk_id}: {e}")
            raise e
        finally:
            conn_thread.close()

    def process_metrics(self, matrix_expr: str, fs_expr: str, output_table_name: str) -> None:
        t0 = time.time()
        contract = ParquetContractValidator.get_metrics_schema_contract()
        origins_query = (
            f"SELECT DISTINCT origin_h3_cell FROM {matrix_expr} "
            f"WHERE origin_h3_cell IS NOT NULL ORDER BY origin_h3_cell ASC"
        )
        distinct_origins = [r[0] for r in self.conn.execute(origins_query).fetchall() if r[0] is not None]

        if not distinct_origins:
            logger.warning("[GLOBAL-ARC-14] Empty coverage matrix detected. Generating empty contract view.")
            self.create_empty_contract_relation(output_table_name, contract, is_view=True)
            return

        cols = self.get_relation_columns(matrix_expr)
        cell_col = "isochrone_h3_cell" if "isochrone_h3_cell" in cols else cols[3]

        fs_cols = self.get_relation_columns(fs_expr)
        has_sem_cols = "primary_cat" in fs_cols and "secondary_cat" in fs_cols
        included_filter_sql = self._resolve_included_pairs_sql()

        _, chunks_dir = self.create_temp_workspace("metrics_chunks")
        batches, max_workers = self.compute_batches(distinct_origins, is_io_bound=False, use_batch_limit=True)
        logger.info(
            f"       -> Spatial Partitioning: Splitting metrics across {len(distinct_origins)} Z-Ordered origins "
            f"into {len(batches)} contiguous batches (Max Threads: {max_workers})... | {format_dual_docker_telemetry()}"
        )

        self.run_thread_pool(
            self._process_chunk,
            batches,
            matrix_expr,
            fs_expr,
            chunks_dir,
            cell_col,
            has_sem_cols,
            included_filter_sql,
            max_workers=max_workers
        )

        select_clause = (
            "origin_h3_cell::BIGINT AS origin_h3_cell, "
            "FIRST(costing)::VARCHAR AS costing, "
            "FIRST(contour)::INTEGER AS contour, "
            "SUM(accessible_places_count)::INTEGER AS accessible_places_count, "
            "SUM(accessible_parks_count)::INTEGER AS accessible_parks_count, "
            "SUM(accessible_stops_tram_count)::INTEGER AS accessible_stops_tram_count, "
            "SUM(accessible_stops_bus_count)::INTEGER AS accessible_stops_bus_count, "
            "SUM(accessible_stops_metro_count)::INTEGER AS accessible_stops_metro_count, "
            "SUM(accessible_stops_rail_count)::INTEGER AS accessible_stops_rail_count, "
            "SUM(accessible_routes_tram_count)::INTEGER AS accessible_routes_tram_count, "
            "SUM(accessible_routes_bus_count)::INTEGER AS accessible_routes_bus_count, "
            "SUM(accessible_routes_metro_count)::INTEGER AS accessible_routes_metro_count, "
            "SUM(accessible_routes_rail_count)::INTEGER AS accessible_routes_rail_count, "
            "SUM(accessible_roads_primary_count)::INTEGER AS accessible_roads_primary_count, "
            "SUM(accessible_roads_secondary_count)::INTEGER AS accessible_roads_secondary_count, "
            "SUM(accessible_roads_tertiary_count)::INTEGER AS accessible_roads_tertiary_count, "
            "SUM(accessible_roads_residential_count)::INTEGER AS accessible_roads_residential_count"
        )
        self.create_chunks_view(
            output_table_name,
            chunks_dir,
            select_clause=select_clause,
            group_by="origin_h3_cell",
            order_by="origin_h3_cell"
        )
        log_perf("1. Map-Reduce Scalar Metrics Consolidation", t0, f"compute_metrics_{output_table_name}", conn=self.conn)