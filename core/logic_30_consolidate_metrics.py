# core/logic_30_consolidate_metrics.py
# VERSION ID: 28
import duckdb
import logging
import psutil
from pathlib import Path
import tempfile
import uuid
import shutil
import concurrent.futures
from typing import List, Dict, Any, Optional

from core.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)

class MetricsConsolidationProcessor:
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None):
        self.conn = conn
        self.config = config if config is not None else {}
        self.conn.execute("LOAD spatial;")
        self._register_udfs(self.conn)
        self._temp_dirs: List[Path] = []

    def cleanup(self) -> None:
        """Removes temporary parquet chunks from disk after execution."""
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        """
        Registers necessary spatial and H3 UDFs on a specific DuckDB connection.
        Crucial for multi-thread isolation where each worker has its own catalog.
        """
        register_core_spatial_udfs(target_conn)
        
        def _h3_to_parent_udf(h3_index: int, parent_res: int) -> int:
            if h3_index is None: return 0
            try:
                import h3
                h_str = hex(h3_index)[2:]
                p_str = h3.cell_to_parent(h_str, parent_res) if hasattr(h3, 'cell_to_parent') else getattr(h3, 'h3_to_parent')(h_str, parent_res)
                return int(p_str, 16)
            except Exception:
                return 0
                
        try:
            target_conn.create_function("h3_to_parent_udf", _h3_to_parent_udf, [int, int], int, null_handling="special") # type: ignore
        except duckdb.NotImplementedException:
            pass

    def _process_chunk(self, batch_cells: List[int], chunk_id: int, matrix_expr: str, fs_expr: str, lookups: Dict[str, str], temp_dir: Path) -> None:
        """
        [GLOBAL-ARC-40] Lexical Scoping & Native Garbage Collection.
        [GLOBAL-ARC-11] Multithread Isolation: Each thread instantiates a strictly isolated 
        connection to execute a pure native I/O stream without polluting the main catalog.
        """
        from core.engine import get_duckdb_connection
        
        # Isolation absolue pour le thread
        conn_thread = get_duckdb_connection(self.config, context_id=f"metrics_worker_{chunk_id}")
        
        try:
            conn_thread.execute("LOAD spatial;")
            # FIX: Enregistre les UDFs sur la connexion isolée du worker pour éviter le CatalogError
            self._register_udfs(conn_thread)
            
            try:
                row_group_size = int(self.config["global.parquet_row_group_size"])
            except KeyError:
                raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")
                
            cells_str = ", ".join(str(c) for c in batch_cells)
            chunk_path = temp_dir / f"chunk_{chunk_id}.parquet"
            
            lookup_bld_expr = lookups['building_to_h3'] if "building_to_h3" in lookups else "(SELECT NULL::VARCHAR AS entity_id, NULL::BIGINT AS h3_res10 WHERE 1=0)"

            sql = f"""
            COPY (
                WITH chunk_origins AS (
                    SELECT origin_h3_res10, FIRST(costing) as costing, FIRST(contour) as contour 
                    FROM {matrix_expr} 
                    WHERE h3_to_parent_udf(origin_h3_res10, 8) IN ({cells_str})
                    GROUP BY origin_h3_res10 
                ),
                chunk_places AS (
                    SELECT origin_h3_res10, count(p_id)::INTEGER as accessible_places_count, list(p_id) as accessible_places_ids
                    FROM (
                        SELECT DISTINCT m.origin_h3_res10, unnest(fs.places_ids) as p_id
                        FROM {matrix_expr} m
                        INNER JOIN chunk_origins c ON m.origin_h3_res10 = c.origin_h3_res10
                        INNER JOIN {fs_expr} fs ON m.h3_cell_res10 = fs.h3_index
                    ) GROUP BY origin_h3_res10
                ),
                chunk_transit AS (
                    SELECT origin_h3_res10, count(t_id)::INTEGER as accessible_transit_stops_count, list(t_id) as accessible_transit_stops_ids
                    FROM (
                        SELECT DISTINCT m.origin_h3_res10, unnest(fs.transit_stops_ids) as t_id
                        FROM {matrix_expr} m
                        INNER JOIN chunk_origins c ON m.origin_h3_res10 = c.origin_h3_res10
                        INNER JOIN {fs_expr} fs ON m.h3_cell_res10 = fs.h3_index
                    ) GROUP BY origin_h3_res10
                ),
                chunk_buildings AS (
                    SELECT origin_h3_res10, count(b_id)::INTEGER as accessible_buildings_count, list(b_id) as accessible_buildings_ids
                    FROM (
                        SELECT DISTINCT m.origin_h3_res10, l.entity_id as b_id
                        FROM {matrix_expr} m
                        INNER JOIN chunk_origins c ON m.origin_h3_res10 = c.origin_h3_res10
                        INNER JOIN {lookup_bld_expr} l ON m.h3_cell_res10 = l.h3_res10
                    ) GROUP BY origin_h3_res10
                )
                SELECT 
                    o.origin_h3_res10,
                    o.costing,
                    o.contour,
                    COALESCE(p.accessible_places_count, 0)::INTEGER as accessible_places_count,
                    COALESCE(p.accessible_places_ids, []::VARCHAR[]) as accessible_places_ids,
                    COALESCE(t.accessible_transit_stops_count, 0)::INTEGER as accessible_transit_stops_count,
                    COALESCE(t.accessible_transit_stops_ids, []::VARCHAR[]) as accessible_transit_stops_ids,
                    COALESCE(b.accessible_buildings_count, 0)::INTEGER as accessible_buildings_count,
                    COALESCE(b.accessible_buildings_ids, []::VARCHAR[]) as accessible_buildings_ids
                FROM chunk_origins o
                LEFT JOIN chunk_places p ON o.origin_h3_res10 = p.origin_h3_res10
                LEFT JOIN chunk_transit t ON o.origin_h3_res10 = t.origin_h3_res10
                LEFT JOIN chunk_buildings b ON o.origin_h3_res10 = b.origin_h3_res10
            ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """
            conn_thread.execute(sql)
            
            current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
            logger.info(f"       -> [Worker {chunk_id}] Flushed {len(batch_cells)} macro-cells to disk... | OS RAM: {current_mem:.1f} MB")
            
        except Exception as e:
            logger.error(f"[GLOBAL-ARC-27] Critical Error in Metrics Worker {chunk_id}: {e}")
            raise e
        finally:
            conn_thread.close()

    def process_metrics(self, matrix_expr: str, fs_expr: str, lookups: Dict[str, str], output_table_name: str, target_res: int) -> None:
        """
        [GLOBAL-ARC-23] Anti-OOM Map-Reduce 3.0 (Native DuckDB Partitioning).
        Orchestrates an isolated ThreadPoolExecutor that executes strictly out-of-core
        Parquet I/O chunking. No intermediate tables, no DROP TABLE hacks.
        """
        res = self.conn.execute(f"SELECT COUNT(DISTINCT origin_h3_res10) FROM {matrix_expr}").fetchone()
        total_origins = res[0] if res else 0
        
        if total_origins == 0:
             self.conn.execute(f"""
                 CREATE VIEW {output_table_name} AS 
                 SELECT NULL::BIGINT as origin_h3_res10, NULL::VARCHAR as costing, NULL::INTEGER as contour,
                 0::INTEGER as accessible_places_count, []::VARCHAR[] as accessible_places_ids,
                 0::INTEGER as accessible_transit_stops_count, []::VARCHAR[] as accessible_transit_stops_ids,
                 0::INTEGER as accessible_buildings_count, []::VARCHAR[] as accessible_buildings_ids
                 WHERE 1=0
             """)
             return

        temp_dir = Path(tempfile.gettempdir()) / f"duckdb_chunks_{uuid.uuid4().hex[:8]}"
        temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(temp_dir)
        
        # Partitionnement spatial dynamique par résolution 8 pour regrouper les travaux
        macro_cells_query = f"SELECT DISTINCT h3_to_parent_udf(origin_h3_res10, 8) FROM {matrix_expr} WHERE origin_h3_res10 IS NOT NULL"
        macro_cells = [r[0] for r in self.conn.execute(macro_cells_query).fetchall() if r[0] is not None]
        
        try:
            batch_size = int(self.config.get("alias_30__consolidate_metrics.macro_cell_flush_interval", 50))
            max_workers = max(1, int(self.config.get("global.max_threads", 4)) - 1)
        except KeyError:
            batch_size = 50
            max_workers = 4
            
        batches = [macro_cells[i:i + batch_size] for i in range(0, len(macro_cells), batch_size)]
        
        logger.info(f"       -> Spatial Partitioning: Splitting metrics across {len(macro_cells)} macro-cells into {len(batches)} batches (Max Threads: {max_workers})...")
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures_map = {}
            for chunk_id, batch in enumerate(batches):
                future = executor.submit(self._process_chunk, batch, chunk_id, matrix_expr, fs_expr, lookups, temp_dir)
                futures_map[future] = chunk_id
                
            for future in concurrent.futures.as_completed(futures_map):
                try:
                    future.result()
                except Exception as e:
                    logger.warning(f"🚨 [GLOBAL-ARC-27] Cancelling all pending threads to prevent cascading Out-Of-Memory...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] for zero-RAM streaming...")
        self.conn.execute(f"""
            CREATE VIEW {output_table_name} AS 
            SELECT * FROM read_parquet('{temp_dir.as_posix()}/*.parquet')
        """)