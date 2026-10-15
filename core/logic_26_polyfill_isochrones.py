# core/logic_26_polyfill_isochrones.py
# VERSION ID: 06

import duckdb
import logging
from pathlib import Path
from typing import List, Dict, Any, Tuple

from core.base_processor import BaseMapReduceProcessor
from core.udfs_matrix import polyfill_wkb_to_flat_arrow_table
from core.parquet_contracts import ParquetContractValidator
from steps.utils_execution import format_dual_docker_telemetry

logger = logging.getLogger(__name__)


class IsochronePolyfillProcessor(BaseMapReduceProcessor):
    """
    [GLOBAL-ARC-47] & [GLOBAL-ARC-31] Alias 26: CPU-Bound H3 Polyfill Engine inheriting BaseMapReduceProcessor.
    [GLOBAL-ARC-45] Strict Flat Relational Schema (Zero LIST/ARRAY, Zero SQL UNNEST).
    [GLOBAL-ARC-48] GIL Destruction via ProcessPoolExecutor (spawn context, deadlock-free).
    [GLOBAL-ARC-49] Zero-Copy IPC via PyArrow Table streaming.
    [GLOBAL-ARC-50] Parquet Z-Ordering on (origin_h3_cell, isochrone_h3_cell).
    """
    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Dict[str, Any]) -> None:
        super().__init__(conn, config=config, load_spatial=True)

    @staticmethod
    def _process_chunk(
        batch_cells: List[int],
        chunk_id: int,
        config: Dict[str, Any],
        prepped_iso_expr: str,
        chunks_dir: Path,
        target_res: int
    ) -> Tuple[int, int, int]:
        conn_thread, row_group_size = BaseMapReduceProcessor.init_worker_connection(
            config,
            context_id=f"polyfill_worker_{chunk_id}",
            throttle_pyarrow=True,
            load_spatial=False,
            register_udfs=False
        )
        try:
            cells_str = ", ".join(str(c) for c in batch_cells)
            chunk_path = chunks_dir / f"chunk_{chunk_id}.parquet"
            parent_res = max(0, target_res - 1)

            arrow_wkb_batch = conn_thread.execute(f"""
                SELECT
                    origin_h3_cell,
                    costing,
                    contour,
                    geom_wkb_wgs84
                FROM {prepped_iso_expr}
                WHERE macro_cell_res8 IN ({cells_str})
                ORDER BY origin_h3_cell ASC
            """).fetch_arrow_table()

            arrow_flat_batch = polyfill_wkb_to_flat_arrow_table(
                arrow_wkb_batch,
                target_res=target_res,
                parent_res=parent_res
            )
            conn_thread.register("arrow_flat_batch_view", arrow_flat_batch)

            conn_thread.execute(f"""
                COPY (
                    SELECT
                        origin_h3_cell::BIGINT AS origin_h3_cell,
                        costing::VARCHAR AS costing,
                        contour::INTEGER AS contour,
                        isochrone_h3_cell::BIGINT AS isochrone_h3_cell,
                        parent_h3_cell::BIGINT AS parent_h3_cell
                    FROM arrow_flat_batch_view
                    ORDER BY origin_h3_cell, isochrone_h3_cell
                ) TO '{chunk_path.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {row_group_size})
            """)
            conn_thread.unregister("arrow_flat_batch_view")

            return chunk_id, len(batch_cells), int(arrow_flat_batch.num_rows)
        finally:
            conn_thread.close()

    def process_polyfill(self, raw_iso_expr: str, output_table_name: str, target_res: int = 9) -> None:
        res_cnt = self.conn.execute(f"SELECT COUNT(*) FROM {raw_iso_expr}").fetchone()
        total_geoms = res_cnt[0] if res_cnt else 0

        contract = ParquetContractValidator.get_flat_h3_schema_contract()
        if total_geoms == 0:
            self.create_empty_contract_relation(output_table_name, contract, is_view=True)
            return

        desc_cols = [str(r[0]) for r in self.conn.execute(f"DESCRIBE SELECT * FROM {raw_iso_expr}").fetchall()]
        orig_col = "origin_h3_cell" if "origin_h3_cell" in desc_cols else desc_cols[0]

        root_temp_dir, chunks_dir = self.create_temp_workspace("polyfill_chunks")
        prepped_parquet = root_temp_dir / "prepped_raw_wgs84.parquet"
        self.conn.execute(f"""
            COPY (
                SELECT
                    {orig_col}::BIGINT AS origin_h3_cell,
                    h3_to_parent_udf({orig_col}, 8)::BIGINT AS macro_cell_res8,
                    costing::VARCHAR AS costing,
                    contour::INTEGER AS contour,
                    ST_AsWKB(ST_Transform(geom_valhalla, 'EPSG:3812', 'OGC:CRS84')) AS geom_wkb_wgs84
                FROM {raw_iso_expr}
                WHERE {orig_col} IS NOT NULL
                ORDER BY macro_cell_res8, origin_h3_cell
            ) TO '{prepped_parquet.as_posix()}' (FORMAT PARQUET)
        """)
        prepped_iso_expr = f"read_parquet('{prepped_parquet.as_posix()}')"

        macro_cells = [
            r[0] for r in self.conn.execute(
                f"SELECT DISTINCT macro_cell_res8 FROM {prepped_iso_expr} WHERE macro_cell_res8 IS NOT NULL ORDER BY macro_cell_res8 ASC"
            ).fetchall() if r[0] is not None
        ]

        batches, max_workers = self.compute_batches(macro_cells, is_io_bound=False, use_batch_limit=True)
        logger.info(
            f"       -> Spatial Partitioning: Splitting H3 Polyfill across {len(macro_cells)} macro-cells "
            f"into {len(batches)} batches (Max CPU Processes: {max_workers})... | {format_dual_docker_telemetry()}"
        )

        def _on_chunk_done(res: Tuple[int, int, int]) -> None:
            c_id, num_cells, num_rows = res
            logger.info(
                f"       -> [Worker {c_id}] Flushed {num_cells} macro-cells "
                f"({num_rows} flat H3 rows) to disk... | {format_dual_docker_telemetry()}"
            )

        self.run_spawn_process_pool(
            self._process_chunk,
            batches,
            dict(self.config),
            prepped_iso_expr,
            chunks_dir,
            target_res,
            max_workers=max_workers,
            on_chunk_done=_on_chunk_done
        )

        if prepped_parquet.exists():
            prepped_parquet.unlink(missing_ok=True)

        logger.info("       -> Registering pure virtual VIEW [GLOBAL-ARC-44] with Z-Ordering [GLOBAL-ARC-50]...")
        cast_cols = [f"{col}::{dtype} AS {col}" for col, dtype in contract.items()]
        self.create_chunks_view(
            output_table_name,
            chunks_dir,
            select_clause=", ".join(cast_cols),
            order_by="origin_h3_cell, isochrone_h3_cell"
        )