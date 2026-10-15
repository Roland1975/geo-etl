# core/logic_27_smooth_isochrones.py
# VERSION ID: 05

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

from core.udfs_spatial import parse_hull_profile, register_core_spatial_udfs
from core.udfs_morpho_hull import _group_flat_cells_to_multipolygon_arrow
from core.udfs_matrix import build_adaptive_hull_arrow_udf
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)

__all__ = ["IsochroneSmoothingProcessor", "_group_flat_cells_to_multipolygon_arrow"]


class IsochroneSmoothingProcessor:
    """
    [GLOBAL-ARC-47] Alias 27: CPU-Bound Adaptive Morphological Hull Processor.
    [GLOBAL-ARC-32] Computes geom_h3_hull strictly from the H3 cells of Alias 26.
    [GLOBAL-ARC-48] Uses ProcessPoolExecutor (spawn context) to bypass the Python GIL without fork deadlocks.
    [GLOBAL-ARC-49] Uses PyArrow Zero-Copy IPC & type='arrow' UDFs.
    [GLOBAL-ARC-50] Leverages Z-Ordering on origin_h3_res10 for contiguous range partitioning (Zero Duplication).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]):
        self.conn = conn
        self.config = config
        self.conn.execute("LOAD spatial;")
        register_core_spatial_udfs(self.conn)
        self._temp_dirs: List[Path] = []

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    @staticmethod
    def _process_chunk(
        batch_origins: List[int],
        chunk_id: int,
        config: Dict[str, Any],
        flat_h3_expr: str,
        chunks_dir: Path,
        method: str,
        ratio: float,
        tolerance: float
    ) -> Tuple[int, int, int]:
        try:
            pa.set_cpu_count(1)
            pa.set_io_thread_count(1)
        except Exception:
            pass

        from core.engine import get_duckdb_connection
        conn_thread = get_duckdb_connection(config, context_id=f"smooth_worker_{chunk_id}")
        try:
            conn_thread.execute("LOAD spatial;")
            conn_thread.execute("PRAGMA disable_progress_bar;")

            hull_arrow_udf = build_adaptive_hull_arrow_udf(method=method, ratio=ratio, tolerance=tolerance)
            try:
                conn_thread.create_function("adaptive_hull_arrow_udf", hull_arrow_udf, [bytes], bytes, type="arrow", null_handling="special")  # type: ignore
            except duckdb.NotImplementedException:
                pass

            try:
                row_group_size = int(config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError(f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}")

            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            conn_thread.execute("""
                CREATE TEMP TABLE tmp_worker_hulls (
                    origin_h3_res10 BIGINT,
                    costing VARCHAR,
                    contour INTEGER,
                    geom_h3_hull GEOMETRY
                )
            """)

            window_size = 50
            total_hulls = 0
            for i in range(0, len(batch_origins), window_size):
                sub_origins = batch_origins[i:i + window_size]
                min_orig, max_orig = sub_origins[0], sub_origins[-1]

                arrow_flat = conn_thread.execute(f"""
                    SELECT origin_h3_res10, costing, contour, isochrone_h3_cell
                    FROM {flat_h3_expr}
                    WHERE origin_h3_res10 >= {min_orig} AND origin_h3_res10 <= {max_orig}
                    ORDER BY origin_h3_res10, isochrone_h3_cell
                """).fetch_arrow_table()

                if arrow_flat.num_rows == 0:
                    continue

                arrow_grouped = _group_flat_cells_to_multipolygon_arrow(arrow_flat)
                conn_thread.register("arrow_grouped_view", arrow_grouped)
                conn_thread.execute("""
                    INSERT INTO tmp_worker_hulls
                    SELECT
                        origin_h3_res10::BIGINT AS origin_h3_res10,
                        costing::VARCHAR AS costing,
                        contour::INTEGER AS contour,
                        ST_Multi(
                            ST_GeomFromWKB(
                                adaptive_hull_arrow_udf(
                                    ST_AsWKB(ST_Transform(ST_GeomFromWKB(cells_wkb_wgs84), 'OGC:CRS84', 'EPSG:3812'))
                                )
                            )
                        )::GEOMETRY AS geom_h3_hull
                    FROM arrow_grouped_view
                    WHERE cells_wkb_wgs84 IS NOT NULL
                """)
                conn_thread.unregister("arrow_grouped_view")
                total_hulls += int(arrow_grouped.num_rows)

            conn_thread.execute(f"""
                COPY (
                    SELECT origin_h3_res10, costing, contour, geom_h3_hull
                    FROM tmp_worker_hulls
                    ORDER BY origin_h3_res10, costing, contour
                ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """)
            return chunk_id, len(batch_origins), total_hulls
        finally:
            conn_thread.close()

    def process_smoothing(self, flat_h3_expr: str, output_table_name: str, profile: Dict[str, Any]) -> None:
        try:
            costing, contour = str(profile["mode"]), int(profile["contour"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing mode or contour in profile: {e}")
            raise e

        hull_cfg = parse_hull_profile(self.config, costing, contour)
        method = str(hull_cfg["method"]).lower()
        ratio = float(hull_cfg["ratio"]) if "ratio" in hull_cfg else 0.0
        tolerance = float(hull_cfg["tolerance"]) if "tolerance" in hull_cfg else 0.0

        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {flat_h3_expr}").fetchone()
        total_rows = res_cnt[0] if res_cnt else 0

        contract = ParquetContractValidator.get_smooth_hull_schema_contract()
        if total_rows == 0:
            empty_cols = [f"NULL::GEOMETRY AS {c}" if "GEOMETRY" in t else f"NULL::{t} AS {c}" for c, t in contract.items()]
            self.conn.execute(f"CREATE VIEW {output_table_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")
            return

        root_temp_dir = Path(tempfile.gettempdir()) / f"smooth_chunks_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)
        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)

        distinct_origins = [
            r[0] for r in self.conn.execute(
                f"SELECT DISTINCT origin_h3_res10 FROM {flat_h3_expr} WHERE origin_h3_res10 IS NOT NULL ORDER BY origin_h3_res10 ASC"
            ).fetchall() if r[0] is not None
        ]

        try:
            max_workers = int(self.config["global.cpu_max_workers"])
        except KeyError as e:
            logger.error(f"[GLOBAL-ARC-25] Missing explicit CPU hardware constraint for execution: {e}")
            raise e

        dynamic_batch_size = max(1, math.ceil(len(distinct_origins) / max_workers))
        batches = [distinct_origins[i:i + dynamic_batch_size] for i in range(0, len(distinct_origins), dynamic_batch_size)]
        logger.info(
            f"       -> Spatial Partitioning: Splitting Hull Smoothing across {len(distinct_origins)} Z-Ordered origins "
            f"into {len(batches)} contiguous batches of {dynamic_batch_size} (Max CPU Processes: {max_workers})... | {format_dual_docker_telemetry()}"
        )

        mp_ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers, mp_context=mp_ctx) as executor:
            futures_map = {
                executor.submit(
                    self._process_chunk, batch, chunk_id, dict(self.config),
                    flat_h3_expr, chunks_dir, method, ratio, tolerance
                ): chunk_id
                for chunk_id, batch in enumerate(batches)
            }
            for future in concurrent.futures.as_completed(futures_map):
                try:
                    c_id, num_origins, num_rows = future.result()
                    logger.info(
                        f"       -> [Worker {c_id}] Flushed {num_origins} origins ({num_rows} hulls) to disk... | {format_dual_docker_telemetry()}"
                    )
                except Exception as e:
                    logger.error(f"[GLOBAL-ARC-27] Critical Error in Smoothing Process Worker: {e}")
                    logger.warning("🚨 [GLOBAL-ARC-27] Terminating pending smoothing processes to prevent cascading failure...")
                    for f in futures_map.keys():
                        f.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    raise e

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] with Deduplication & Z-Ordering [GLOBAL-ARC-50]...")
        self.conn.execute(f"""
            CREATE VIEW {output_table_name} AS
            SELECT
                origin_h3_res10::BIGINT AS origin_h3_res10,
                FIRST(costing)::VARCHAR AS costing,
                FIRST(contour)::INTEGER AS contour,
                FIRST(geom_h3_hull)::GEOMETRY AS geom_h3_hull
            FROM read_parquet('{chunks_dir.as_posix()}/chunk_*.parquet')
            GROUP BY origin_h3_res10
            ORDER BY origin_h3_res10, costing, contour
        """)