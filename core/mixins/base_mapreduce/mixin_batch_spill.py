# core/mixins/base_mapreduce/mixin_batch_spill.py

import math
import multiprocessing
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple
import duckdb


class BatchSpillMapReduceMixin:
    """
    [GLOBAL-ARC-23], [GLOBAL-ARC-31], [GLOBAL-ARC-42], [GLOBAL-ARC-43] & [GLOBAL-ARC-48]
    Factorizes LPT-ordered balanced batch_id Parquet spill preparation for Spawn ProcessPool stages.
    """
    conn: duckdb.DuckDBPyConnection
    config: Dict[str, Any]
    create_temp_workspace: Callable[[str], Tuple[Path, Path]]

    def prepare_batch_spill_parquet(
        self,
        source_sql: str,
        workspace_prefix: str,
        parquet_name: str,
        total_rows: int,
        waves_per_worker: int,
        select_cols: str = "*",
        where_clause: str = "",
        order_by_expr: str = "",
    ) -> Tuple[Path, Path, str, List[List[int]], int]:
        max_workers = int(self.config["global.cpu_max_workers"])
        row_group_size = int(self.config["global.parquet_row_group_size"])
        min_rows = int(self.config["global.min_rows_per_batch"])
        is_main = multiprocessing.current_process().name == "MainProcess"
        max_batches = max(1, max_workers * max(1, int(waves_per_worker)))
        if not is_main or total_rows < min_rows or max_workers <= 1:
            num_batches = 1
        else:
            num_batches = max(1, min(max_batches, math.ceil(total_rows / min_rows)))

        root_temp_dir, chunks_dir = self.create_temp_workspace(workspace_prefix)
        prepped_parquet = root_temp_dir / parquet_name
        where_sql = f" WHERE {where_clause}" if where_clause else ""
        win_order = f"ORDER BY {order_by_expr}" if order_by_expr else ""
        spill_rg = max(2048, min(row_group_size, math.ceil(total_rows / max(1, num_batches))))
        copy_sql = (
            f"COPY ("
            f"SELECT CAST((row_number() OVER ({win_order}) - 1) % {num_batches} AS INTEGER) AS batch_id, "
            f"{select_cols} FROM {source_sql}{where_sql} ORDER BY batch_id"
            f") TO '{prepped_parquet.as_posix()}' "
            f"(FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {spill_rg})"
        )
        self.conn.execute(copy_sql)
        prepped_expr = f"read_parquet('{prepped_parquet.as_posix()}')"
        batches = [[b] for b in range(num_batches)]
        return prepped_parquet, chunks_dir, prepped_expr, batches, num_batches
