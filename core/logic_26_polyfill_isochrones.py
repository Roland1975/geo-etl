# core/logic_26_polyfill_isochrones.py
# VERSION ID: 04
import math
import duckdb
import logging
import tempfile
import uuid
import shutil
import multiprocessing
import concurrent.futures
from pathlib import Path
from typing import List, Dict, Any, Tuple
import pyarrow as pa

from core.udfs_spatial import register_core_spatial_udfs
from core.udfs_matrix import polyfill_wkb_to_flat_arrow_table
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


def _register_parent_udf(target_conn: duckdb.DuckDBPyConnection) -> None:
    register_core_spatial_udfs(target_conn)

    def _h3_to_parent_udf(h3_index: int, parent_res: int) -> int:
        if h3_index is None:
            return 0
        try:
            import h3
            h_str = hex(h3_index)[2:]
            p_str = (
                h3.cell_to_parent(h_str, parent_res)
                if hasattr(h3, 'cell_to_parent')
                else getattr(h3, 'h3_to_parent')(h_str, parent_res)
            )
            return int(p_str, 16)
        except Exception:
            return 0

    try:
        target_conn.create_function("h3_to_parent_udf", _h3_to_parent_udf, [int, int], int, null_handling="special")  # type: ignore
    except duckdb.NotImplementedException:
        pass


class IsochronePolyfillProcessor:
    """
    [GLOBAL-ARC-47] Alias 26: CPU-Bound H3 Polyfill Engine.
    [GLOBAL-ARC-45] Strict Flat Relational Schema (Zero LIST/ARRAY, Zero SQL UNNEST).
    [GLOBAL-ARC-48] GIL Destruction via ProcessPoolExecutor (spawn context, deadlock-free).
    [GLOBAL-ARC-49] Zero-Copy IPC via PyArrow Table streaming.
    [GLOBAL-ARC-50] Parquet Z-Ordering on (origin_h3_res10, isochrone_h3_cell).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]):
        self.conn = conn
        self.config = config
        self.conn.execute("LOAD spatial;")
        _register_parent_udf(self.conn)
        self._temp_dirs: List[Path] = []

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    @staticmethod
    def _process_chunk(
        batch_cells: List[int],
        chunk_id: int,
        config: Dict[str, Any],
        prepped_iso_expr: str,
        chunks_dir: Path,
        target_res: int
    ) -> Tuple[int, int, int]:
        try:
            pa.set_cpu_count(1)
            pa.set_io_thread_count(1)
        except Exception:
            pass

        from core.engine import get_duckdb_connection
        conn_thread = get_duckdb_connection(config, context_id=f"polyfill_worker_{chunk_id}")

        try:
            conn_thread.execute("PRAGMA disable_progress_bar;")
            try:
                row_group_size = int(config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")

            cells_str = ", ".join(str(c) for c in batch_cells)
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"

            arrow_wkb_batch = conn_thread.execute(f"""
                SELECT
                    origin_h3_res10,
                    costing,
                    contour,
                    geom_wkb_wgs84
                FROM {prepped_iso_expr}
                WHERE macro_cell_res8 IN ({cells_str})
                ORDER BY origin_h3_res10 ASC
            """).fetch_arrow_table()

            arrow_flat_batch = polyfill_wkb_to_flat_arrow_table(
                arrow_wkb_batch,
                target_res=target_res,
                parent_res=9
            )
            conn_thread.register("arrow_flat_batch_view", arrow_flat_batch)

            sql = f"""
                COPY (
                    SELECT
                        origin_h3_res10::BIGINT AS origin_h3_res10,
                        costing::VARCHAR AS costing,
                        contour::INTEGER AS contour,
                        isochrone_h3_cell::BIGINT AS isochrone_h3_cell,
                        parent_h3_res9::BIGINT AS parent_h3_res9
                    FROM arrow_flat_batch_view
                    ORDER BY origin_h3_res10, isochrone_h3_cell
                ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """
            conn_thread.execute(sql)
            conn_thread.unregister("arrow_flat_batch_view")

            return chunk_id, len(batch_cells), int(arrow_flat_batch.num_rows)

        finally:
            conn_thread.close()

    def process_polyfill(self, raw_iso_expr: str, output_table_name: str, target_res: int = 10) -> None:
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {raw_iso_expr}").fetchone()
        total_geoms = res_cnt[0] if res_cnt else 0

        contract = ParquetContractValidator.get_flat_h3_schema_contract()
        if total_geoms == 0:
            empty_cols = [f"NULL::{dtype} AS {col}" for col, dtype in contract.items()]
            self.conn.execute(f"CREATE VIEW {output_table_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")
            return

        root_temp_dir = Path(tempfile.gettempdir()) / f"polyfill_chunks_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)

        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)

        prepped_parquet = root_temp_dir / "prepped_raw_wgs84.parquet"
        self.conn.execute(f"""
            COPY (
                SELECT
                    origin_h3_res10::BIGINT AS origin_h3_res10,
                    h3_to_parent_udf(origin_h3_res10, 8)::BIGINT AS macro_cell_res8,
                    costing::VARCHAR AS costing,
                    contour::INTEGER AS contour,
                    ST_AsWKB(ST_Transform(geom_valhalla, 'EPSG:3812', 'OGC:CRS84')) AS geom_wkb_wgs84
                FROM {raw_iso_expr}
                WHERE origin_h3_res10 IS NOT NULL
                ORDER BY macro_cell_res8, origin_h3_res10
            ) TO '{prepped_parquet.as_posix()}' (FORMAT PARQUET)
        """)
        prepped_iso_expr = f"read_parquet('{prepped_parquet.as_posix()}')"

        macro_cells_query = (
            f"SELECT DISTINCT macro_cell_res8 FROM {prepped_iso_expr} "
            f"WHERE macro_cell_res8 IS NOT NULL ORDER BY macro_cell_res8 ASC"
        )
        macro_cells = [r[0] for r in self.conn.execute(macro_cells_query).fetchall() if r[0] is not None]

        try:
            max_batch_limit = int(self.config["global.spatial_batch_size_cpu"])
            max_workers = int(self.config["global.cpu_max_workers"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit CPU hardware constraint for execution: {e}")
            raise e

        dynamic_batch_size = max(1, min(math.ceil(len(macro_cells) / max_workers), max_batch_limit))
        batches = [macro_cells[i:i + dynamic_batch_size] for i in range(0, len(macro_cells), dynamic_batch_size)]

        telemetry_str = format_dual_docker_telemetry()
        logger.info(
            f"       -> Spatial Partitioning: Splitting H3 Polyfill across {len(macro_cells)} macro-cells "
            f"into {len(batches)} batches of {dynamic_batch_size} (Max CPU Processes: {max_workers})... | {telemetry_str}"
        )

        mp_ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers, mp_context=mp_ctx) as executor:
            futures_map = {}
            for chunk_id, batch in enumerate(batches):
                future = executor.submit(
                    self._process_chunk,
                    batch,
                    chunk_id,
                    dict(self.config),
                    prepped_iso_expr,
                    chunks_dir,
                    target_res
                )
                futures_map[future] = chunk_id

            for future in concurrent.futures.as_completed(futures_map):
                try:
                    c_id, num_cells, num_rows = future.result()
                    telemetry_str = format_dual_docker_telemetry()
                    logger.info(
                        f"       -> [Worker {c_id}] Flushed {num_cells} macro-cells "
                        f"({num_rows} flat H3 rows) to disk... | {telemetry_str}"
                    )
                except Exception as e:
                    logger.error(f"[GLOBAL-ARC-27] Critical Error in Polyfill Process Worker: {e}")
                    logger.warning("🚨 [GLOBAL-ARC-27] Terminating pending processes to prevent cascading failure...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

        if prepped_parquet.exists():
            prepped_parquet.unlink(missing_ok=True)

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] with Z-Ordering [GLOBAL-ARC-50]...")
        cast_cols = [f"{col}::{dtype} AS {col}" for col, dtype in contract.items()]
        self.conn.execute(f"""
            CREATE VIEW {output_table_name} AS
            SELECT {', '.join(cast_cols)}
            FROM read_parquet('{chunks_dir.as_posix()}/chunk_*.parquet')
            ORDER BY origin_h3_res10, isochrone_h3_cell
        """)