# core/logic_30_consolidate_metrics.py
# VERSION ID: 25
import duckdb
import logging
import psutil
from pathlib import Path
import tempfile
import uuid
import shutil
from typing import List, Dict, Any, Optional

from core.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)

class MetricsConsolidationProcessor:
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[Dict[str, Any]] = None):
        self.conn = conn
        
        # [GLOBAL-ARC-25] Rattachement direct à la configuration injectée ou au SSOT
        if config is not None:
            self.config = config
        else:
            from config.settings import CONFIG
            self.config = CONFIG
            
        self.conn.execute("LOAD spatial;")
        self._register_udfs()
        self._temp_dirs: List[Path] = []

    def cleanup(self) -> None:
        """Removes temporary parquet chunks from disk after execution."""
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def _register_udfs(self) -> None:
        register_core_spatial_udfs(self.conn)
        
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
            self.conn.create_function("h3_to_parent_udf", _h3_to_parent_udf, [int, int], int, null_handling="special") # type: ignore
        except duckdb.NotImplementedException:
            pass

    def _accumulate_macro_cell(self, macro_cell: int, matrix_expr: str, fs_expr: str, h3_col: str, tmp_table: str) -> None:
        """Isolated lexical scope to naturally garbage-collect C++ UDF allocations after execution."""
        chunk_query = f"""
        INSERT INTO {tmp_table}
        WITH chunk_origins AS (
            SELECT origin_h3, FIRST(costing) as costing, FIRST(contour) as contour 
            FROM {matrix_expr} 
            WHERE h3_to_parent_udf(origin_h3, 9) = {macro_cell}::BIGINT
            GROUP BY origin_h3 
        ),
        chunk_places AS (
            SELECT origin_h3, count(p_id)::INTEGER as accessible_places_count, list(p_id) as accessible_places_ids
            FROM (
                SELECT DISTINCT m.origin_h3, unnest(fs.places_ids) as p_id
                FROM {matrix_expr} m
                INNER JOIN chunk_origins c ON m.origin_h3 = c.origin_h3
                INNER JOIN {fs_expr} fs ON m.{h3_col} = fs.h3_index
            )
            WHERE p_id IS NOT NULL GROUP BY origin_h3
        ),
        chunk_transit AS (
            SELECT origin_h3, count(t_id)::INTEGER as accessible_transit_stops_count, list(t_id) as accessible_transit_stops_ids
            FROM (
                SELECT DISTINCT m.origin_h3, unnest(fs.transit_stops_ids) as t_id
                FROM {matrix_expr} m
                INNER JOIN chunk_origins c ON m.origin_h3 = c.origin_h3
                INNER JOIN {fs_expr} fs ON m.{h3_col} = h3_index
            )
            WHERE t_id IS NOT NULL GROUP BY origin_h3
        ),
        chunk_buildings AS (
            SELECT origin_h3, count(b_id)::INTEGER as accessible_buildings_count, list(b_id) as accessible_buildings_ids
            FROM (
                SELECT DISTINCT m.origin_h3, unnest(fs.buildings_ids) as b_id
                FROM {matrix_expr} m
                INNER JOIN chunk_origins c ON m.origin_h3 = c.origin_h3
                INNER JOIN {fs_expr} fs ON m.{h3_col} = h3_index
            )
            WHERE b_id IS NOT NULL GROUP BY origin_h3
        )
        SELECT 
            o.origin_h3,
            o.costing,
            o.contour,
            COALESCE(p.accessible_places_count, 0)::INTEGER as accessible_places_count,
            COALESCE(p.accessible_places_ids, []::VARCHAR[]) as accessible_places_ids,
            COALESCE(t.accessible_transit_stops_count, 0)::INTEGER as accessible_transit_stops_count,
            COALESCE(t.accessible_transit_stops_ids, []::VARCHAR[]) as accessible_transit_stops_ids,
            COALESCE(b.accessible_buildings_count, 0)::INTEGER as accessible_buildings_count,
            COALESCE(b.accessible_buildings_ids, []::VARCHAR[]) as accessible_buildings_ids
        FROM chunk_origins o
        LEFT JOIN chunk_places p ON o.origin_h3 = p.origin_h3
        LEFT JOIN chunk_transit t ON o.origin_h3 = t.origin_h3
        LEFT JOIN chunk_buildings b ON o.origin_h3 = b.origin_h3
        """
        self.conn.execute(chunk_query)

    def _flush_chunk_to_disk(self, tmp_table: str, chunk_path: Path, idx: int, total_cells: int) -> None:
        """Isolated lexical scope for Parquet flush with strictly bounded Row Groups."""
        try:
            row_group_size = int(self.config["global.parquet_row_group_size"])
        except KeyError:
            raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.")
            
        self.conn.execute(f"COPY {tmp_table} TO '{chunk_path.as_posix()}' (FORMAT PARQUET, ROW_GROUP_SIZE {row_group_size})")
        
        current_mem = psutil.Process().memory_info().rss / (1024 * 1024)
        db_mem_str = ""
        try:
            mem_res = self.conn.execute("SELECT tag, memory_usage_bytes FROM duckdb_memory() ORDER BY memory_usage_bytes DESC LIMIT 2").fetchall()
            if mem_res:
                details = [f"{tag}: {m_bytes / (1024*1024):.1f}MB" for tag, m_bytes in mem_res]
                db_mem_str = f" | DDB: [{', '.join(details)}]"
        except Exception:
            pass
        
        logger.info(f"       -> Flushed {idx+1}/{total_cells} macro-cells to disk (Chunk: {chunk_path.name})... | OS RAM: {current_mem:.1f} MB{db_mem_str}")

    def process_metrics(self, matrix_expr: str, fs_expr: str, output_table_name: str, target_res: int) -> None:
        """
        [GLOBAL-ARC-23] Anti-OOM Map-Reduce 2.0 (Accumulate, Flush & Drop).
        Combines Spatial Partitioning with intermediate Chunk Flushing. 
        Accumulates metrics in a TEMP TABLE, flushes to disk every N macro-cells, and violently 
        issues a DROP TABLE to bypass DuckDB's MVCC memory retention. 
        """
        h3_col = f"h3_cell_res{target_res}"
        
        res = self.conn.execute(f"SELECT COUNT(DISTINCT origin_h3) FROM {matrix_expr}").fetchone()
        total_origins = res[0] if res else 0
        
        if total_origins == 0:
             self.conn.execute(f"""
                 CREATE VIEW {output_table_name} AS 
                 SELECT NULL::BIGINT as origin_h3, NULL::VARCHAR as costing, NULL::INTEGER as contour,
                 0::INTEGER as accessible_places_count, []::VARCHAR[] as accessible_places_ids,
                 0::INTEGER as accessible_transit_stops_count, []::VARCHAR[] as accessible_transit_stops_ids,
                 0::INTEGER as accessible_buildings_count, []::VARCHAR[] as accessible_buildings_ids
                 WHERE 1=0
             """)
             return

        temp_dir = Path(tempfile.gettempdir()) / f"duckdb_chunks_{uuid.uuid4().hex[:8]}"
        temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(temp_dir)
        
        tmp_table = f"tmp_accum_{uuid.uuid4().hex[:8]}"
        
        def _recreate_tmp_table() -> None:
            self.conn.execute(f"DROP TABLE IF EXISTS {tmp_table}")
            self.conn.execute(f"""
                CREATE TEMP TABLE {tmp_table} (
                    origin_h3 BIGINT,
                    costing VARCHAR,
                    contour INTEGER,
                    accessible_places_count INTEGER,
                    accessible_places_ids VARCHAR[],
                    accessible_transit_stops_count INTEGER,
                    accessible_transit_stops_ids VARCHAR[],
                    accessible_buildings_count INTEGER,
                    accessible_buildings_ids VARCHAR[]
                )
            """)

        _recreate_tmp_table()
        
        macro_cells_query = f"SELECT DISTINCT h3_to_parent_udf(origin_h3, 9) FROM {matrix_expr} WHERE origin_h3 IS NOT NULL"
        macro_cells = self.conn.execute(macro_cells_query).fetchall()
        total_cells = len(macro_cells)
        
        logger.info(f"       -> Spatial Partitioning: Splitting metrics consolidation across {total_cells} macro-cells (res 9)...")
        
        try:
            flush_interval = int(self.config["alias_30__consolidate_metrics.macro_cell_flush_interval"])
        except KeyError:
            raise KeyError("[GLOBAL-ARC-25] Missing 'alias_30__consolidate_metrics.macro_cell_flush_interval' in config.")

        for idx, (macro_cell,) in enumerate(macro_cells):
            if macro_cell is None:
                continue

            # Python's lexical scope ensures inner variables are garbage-collected natively
            self._accumulate_macro_cell(macro_cell, matrix_expr, fs_expr, h3_col, tmp_table)
            
            is_last = (idx == total_cells - 1)
            if (idx > 0 and (idx + 1) % flush_interval == 0) or is_last:
                chunk_path = temp_dir / f"flush_{idx}.parquet"
                self._flush_chunk_to_disk(tmp_table, chunk_path, idx, total_cells)
                
                if not is_last:
                    _recreate_tmp_table()

        logger.info("       -> Registering flushed chunks as a virtual VIEW for zero-RAM streaming...")
        self.conn.execute(f"""
            CREATE VIEW {output_table_name} AS 
            SELECT * FROM read_parquet('{temp_dir.as_posix()}/*.parquet')
        """)