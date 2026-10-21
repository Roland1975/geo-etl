# core/base_processor.py
# VERSION ID: 06

import uuid
import shutil
import tempfile
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import duckdb

from core.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)


class BaseProcessor:
    """
    [GLOBAL-ARC-31] Base OOP Processor for Core Business Logic.
    Centralizes DuckDB spatial initialization, idempotent UDF registration [GLOBAL-ARC-29],
    schema introspection (get_relation_columns, resolve_entity_id_expr),
    temporary workspace lifecycle, empty contract relation creation [GLOBAL-ARC-14],
    and Zero-RAM virtual VIEW assembly [GLOBAL-ARC-44].
    """
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        config: Optional[Dict[str, Any]] = None,
        load_spatial: bool = True
    ) -> None:
        self.conn = conn
        if config is not None:
            self.config: Dict[str, Any] = config
        else:
            from config.settings import CONFIG
            self.config = dict(CONFIG)

        self._temp_dirs: List[Path] = []
        if load_spatial:
            self.conn.execute("LOAD spatial;")
            self._register_udfs(self.conn)

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        register_core_spatial_udfs(target_conn)

    def get_relation_columns(
        self,
        expr: str,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> List[str]:
        """
        [GLOBAL-ARC-31] Centralized DuckDB relation column introspection.
        """
        active_conn = target_conn if target_conn is not None else self.conn
        try:
            rows = active_conn.execute(f"DESCRIBE SELECT * FROM {expr}").fetchall()
            return [str(r[0]) for r in rows]
        except duckdb.Error:
            return []

    def resolve_entity_id_expr(
        self,
        expr: str,
        cols: Optional[List[str]] = None,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> str:
        """
        [GLOBAL-ARC-31] & [REG-GEO-02] Resolves canonical parent entity_id expression on clipped or raw tables,
        stripping any physical H3 fragment suffix (<uuid>_<h3_hex>_<idx>).
        """
        resolved_cols = cols if cols is not None else self.get_relation_columns(expr, target_conn=target_conn)
        base_expr = "COALESCE(NULLIF(entity_id, id), id)" if "entity_id" in resolved_cols else "id"
        return f"regexp_replace({base_expr}::VARCHAR, '_[0-9a-f]+_[0-9]+$', '')"

    def create_temp_workspace(self, prefix: str) -> Tuple[Path, Path]:
        root_temp_dir = Path(tempfile.gettempdir()) / f"{prefix}_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)
        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)
        return root_temp_dir, chunks_dir

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

    def create_empty_contract_relation(
        self,
        output_name: str,
        contract: Dict[str, str],
        is_view: bool = True,
        target_conn: Optional[duckdb.DuckDBPyConnection] = None
    ) -> None:
        """
        [GLOBAL-ARC-14] & [GLOBAL-ARC-37] Creates a 0-row VIEW or TABLE strictly typed to the SSOT contract.
        """
        active_conn = target_conn if target_conn is not None else self.conn
        empty_cols = [
            f"NULL::GEOMETRY('EPSG:3812') AS {col}" if dtype == "GEOMETRY('EPSG:3812')"
            else (f"NULL::GEOMETRY AS {col}" if "GEOMETRY" in dtype
                  else (f"MAP([], [])::{dtype} AS {col}" if dtype.startswith("MAP")
                        else (f"[]::{dtype} AS {col}" if dtype.endswith("[]") else f"NULL::{dtype} AS {col}")))
            for col, dtype in contract.items()
        ]
        rel_kw = "VIEW" if is_view else "TABLE"
        active_conn.execute(f"CREATE {rel_kw} {output_name} AS SELECT {', '.join(empty_cols)} WHERE 1=0")

    def create_chunks_view(
        self,
        view_name: str,
        chunks_dir: Path,
        select_clause: str = "*",
        order_by: Optional[str] = None,
        group_by: Optional[str] = None
    ) -> None:
        """
        [GLOBAL-ARC-44] & [GLOBAL-ARC-50] Zero-RAM virtual VIEW assembly over Map-Reduce Parquet chunks.
        """
        group_sql = f" GROUP BY {group_by}" if group_by else ""
        order_sql = f" ORDER BY {order_by}" if order_by else ""
        self.conn.execute(
            f"CREATE VIEW {view_name} AS SELECT {select_clause} "
            f"FROM read_parquet('{chunks_dir.as_posix()}/chunk_*.parquet'){group_sql}{order_sql}"
        )


from core.base_mapreduce_processor import BaseMapReduceProcessor  # noqa: E402

__all__ = ["BaseProcessor", "BaseMapReduceProcessor"]