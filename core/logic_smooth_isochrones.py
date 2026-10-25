# core/logic_smooth_isochrones.py
# VERSION ID: 13

import duckdb
import logging
from pathlib import Path
from typing import List, Dict, Any, Tuple

from core.base_processor import BaseMapReduceProcessor
from core.udfs_spatial import parse_hull_profile, safe_register_udf
from core.udfs_morpho_hull import _group_flat_cells_to_multipolygon_arrow
from core.udfs_matrix import build_adaptive_hull_arrow_udf
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)

__all__ = ["IsochroneSmoothingProcessor", "_group_flat_cells_to_multipolygon_arrow"]

class IsochroneSmoothingProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-47] & [GLOBAL-ARC-31] Alias 27: CPU-Bound Adaptive Morphological Hull Processor inheriting BaseMapReduceProcessor.
    [GLOBAL-ARC-32] Computes geom_h3_hull strictly from the H3 cells of Alias 26.
    [GLOBAL-ARC-48] Uses ProcessPoolExecutor (spawn context) to bypass the Python GIL without fork deadlocks.
    [GLOBAL-ARC-49] Uses PyArrow Zero-Copy IPC & type='arrow' UDFs.
    [GLOBAL-ARC-50] Leverages Z-Ordering on origin_h3_cell for contiguous range partitioning (Zero Duplication).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]) -> None:
        super().__init__(conn, config=config, load_spatial=True)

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
        conn_thread, row_group_size = BaseMapReduceProcessor.init_worker_connection(
            config,
            context_id=f"smooth_worker_{chunk_id}",
            throttle_pyarrow=True,
            load_spatial=True,
            register_udfs=False
        )
        try:
            hull_arrow_udf = build_adaptive_hull_arrow_udf(method=method, ratio=ratio, tolerance=tolerance)
            safe_register_udf(
                conn_thread,
                "adaptive_hull_arrow_udf",
                hull_arrow_udf,
                [bytes],
                bytes,
                type="arrow",
                null_handling="special"
            )

            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            conn_thread.execute("""
                CREATE TEMP TABLE tmp_worker_hulls (
                    origin_h3_cell BIGINT,
                    costing VARCHAR,
                    contour INTEGER,
                    geom_h3_hull GEOMETRY('EPSG:3812')
                )
            """)

            window_size = max(1, int(config["smooth_isochrones.origin_window_size"]))
            total_hulls = 0
            for i in range(0, len(batch_origins), window_size):
                sub_origins = batch_origins[i:i + window_size]
                min_orig, max_orig = sub_origins[0], sub_origins[-1]

                arrow_flat = conn_thread.execute(f"""
                    SELECT origin_h3_cell, costing, contour, isochrone_h3_cell
                    FROM {flat_h3_expr}
                    WHERE origin_h3_cell >= {min_orig} AND origin_h3_cell <= {max_orig}
                    ORDER BY origin_h3_cell, isochrone_h3_cell
                """).to_arrow_table()

                if arrow_flat.num_rows == 0:
                    continue

                arrow_grouped = _group_flat_cells_to_multipolygon_arrow(arrow_flat)
                conn_thread.register("arrow_grouped_view", arrow_grouped)
                conn_thread.execute("""
                    INSERT INTO tmp_worker_hulls
                    SELECT
                        origin_h3_cell::BIGINT AS origin_h3_cell,
                        costing::VARCHAR AS costing,
                        contour::INTEGER AS contour,
                        ST_Multi(
                            ST_GeomFromWKB(
                                adaptive_hull_arrow_udf(
                                    ST_AsWKB(ST_Transform(ST_GeomFromWKB(cells_wkb_wgs84), 'OGC:CRS84', 'EPSG:3812', true))
                                )
                            )
                        )::GEOMETRY('EPSG:3812') AS geom_h3_hull
                    FROM arrow_grouped_view
                    WHERE cells_wkb_wgs84 IS NOT NULL
                """)
                conn_thread.unregister("arrow_grouped_view")
                total_hulls += int(arrow_grouped.num_rows)

            conn_thread.execute(f"""
                COPY (
                    SELECT
                        origin_h3_cell,
                        costing,
                        contour,
                        geom_h3_hull::GEOMETRY('EPSG:3812') AS geom_h3_hull
                    FROM tmp_worker_hulls
                    ORDER BY origin_h3_cell, costing, contour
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
            self.create_empty_contract_relation(output_table_name, contract, is_view=True)
            return

        _, chunks_dir = self.create_temp_workspace("smooth_chunks")

        distinct_origins = [
            r[0] for r in self.conn.execute(
                f"SELECT DISTINCT origin_h3_cell FROM {flat_h3_expr} WHERE origin_h3_cell IS NOT NULL ORDER BY origin_h3_cell ASC"
            ).fetchall() if r[0] is not None
        ]

        batches, max_workers = self.compute_batches(distinct_origins, is_io_bound=False, use_batch_limit=False)
        logger.info(
            f"       -> Spatial Partitioning: Splitting Hull Smoothing across {len(distinct_origins)} Z-Ordered origins "
            f"into {len(batches)} contiguous batches (Max CPU Processes: {max_workers})... | {format_dual_docker_telemetry()}"
        )

        def _on_chunk_done(res: Tuple[int, int, int]) -> None:
            c_id, num_origins, num_rows = res
            logger.info(
                f"       -> [Worker {c_id}] Flushed {num_origins} origins ({num_rows} hulls) to disk... | {format_dual_docker_telemetry()}"
            )

        self.run_spawn_process_pool(
            self._process_chunk,
            batches,
            dict(self.config),
            flat_h3_expr,
            chunks_dir,
            method,
            ratio,
            tolerance,
            max_workers=max_workers,
            on_chunk_done=_on_chunk_done
        )

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] with Deduplication & Z-Ordering [GLOBAL-ARC-50]...")
        select_clause = (
            "origin_h3_cell::BIGINT AS origin_h3_cell, "
            "FIRST(costing)::VARCHAR AS costing, "
            "FIRST(contour)::INTEGER AS contour, "
            "FIRST(geom_h3_hull)::GEOMETRY('EPSG:3812') AS geom_h3_hull"
        )
        self.create_chunks_view(
            output_table_name,
            chunks_dir,
            select_clause=select_clause,
            group_by="origin_h3_cell",
            order_by="origin_h3_cell, costing, contour"
        )