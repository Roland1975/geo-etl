# core/base_mapreduce_processor.py
# VERSION ID: 05

import logging
from typing import Any, Dict, Tuple
import duckdb
import pyarrow as pa

from core.base_processor import BaseProcessor
from core.mixins.base_mapreduce import ConcurrencyPoolMixin
from core.udfs.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)


class BaseMapReduceProcessor(ConcurrencyPoolMixin, BaseProcessor):
    """
    [GLOBAL-ARC-41], [GLOBAL-ARC-42] & [GLOBAL-ARC-48] Base OOP Map-Reduce Processor
    inheriting ConcurrencyPoolMixin and BaseProcessor.
    """
    @staticmethod
    def init_worker_connection(
        config: Dict[str, Any],
        context_id: str,
        throttle_pyarrow: bool = True,
        load_spatial: bool = True,
        register_udfs: bool = True
    ) -> Tuple[duckdb.DuckDBPyConnection, int]:
        if throttle_pyarrow:
            try:
                pa.set_cpu_count(1)
                pa.set_io_thread_count(1)
            except Exception as e:
                logger.error(f"[GLOBAL-ARC-42] Failed to throttle PyArrow worker threads: {e}")
                raise RuntimeError(
                    f"[GLOBAL-ARC-42] Failed to throttle PyArrow worker threads: {e}"
                ) from e

        from core.engine import get_duckdb_connection
        conn_thread = get_duckdb_connection(config, context_id=context_id)
        try:
            if load_spatial:
                conn_thread.execute("LOAD spatial;")
            conn_thread.execute("PRAGMA disable_progress_bar;")
            if register_udfs:
                register_core_spatial_udfs(conn_thread)
            row_group_size = int(config["global.parquet_row_group_size"])
            return conn_thread, row_group_size
        except KeyError as e:
            conn_thread.close()
            raise KeyError(
                f"[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config: {e}"
            ) from e
        except Exception as e:
            conn_thread.close()
            raise RuntimeError(
                f"[GLOBAL-ARC-27] Worker connection initialization failed for '{context_id}': {e}"
            ) from e