# core/base_processor.py

import logging
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING
import uuid
import duckdb

if TYPE_CHECKING:
    from core.base_mapreduce_processor import BaseMapReduceProcessor

from core.audit.utils_parquet_contracts import validate_metric_crs
from core.mixins.base_processor import SchemaIntrospectionMixin
from core.parquet_contracts import ParquetContractValidator
from core.telemetry_docker import _ensure_telemetry_daemon
from core.udfs.udfs_spatial import register_core_spatial_udfs

logger = logging.getLogger(__name__)


class BaseProcessor(SchemaIntrospectionMixin):
    """
    [GLOBAL-ARC-31] Base OOP Processor for Core Business Logic inheriting SchemaIntrospectionMixin.
    Centralizes DuckDB spatial initialization, idempotent UDF registration [GLOBAL-ARC-29],
    temporary workspace lifecycle, and Zero-RAM virtual VIEW assembly [GLOBAL-ARC-44].
    """
    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        config: Optional[Dict[str, Any]] = None,
        load_spatial: bool = True
    ) -> None:
        self.conn = conn
        _ensure_telemetry_daemon()
        if config is not None:
            self.config: Dict[str, Any] = config
        else:
            from config.settings import CONFIG
            self.config = dict(CONFIG)

        self.metric_crs: str = validate_metric_crs(str(self.config["global.metric_crs"]))
        self._temp_dirs: List[Path] = []
        self._csv_cfg_cache: Dict[str, Dict[str, Dict[str, str]]] = {}
        if load_spatial:
            self.conn.execute("LOAD spatial;")
            self._register_udfs(self.conn)

    def render_sql(self: Any, sql_template: Optional[str] = None, **params: Any) -> str:
        """[GLOBAL-ARC-10] Replaces {key} placeholders without corrupting regex quantifiers like {4} or {15}."""
        if isinstance(self, str):
            rendered = self
            if "metric_crs" in params:
                params["metric_crs"] = validate_metric_crs(str(params["metric_crs"]))
            elif "{metric_crs}" in rendered:
                raise ValueError(
                    "[GLOBAL-ARC-10] Static BaseProcessor.render_sql() requires explicit metric_crs when {metric_crs} is present."
                )
        else:
            rendered = str(sql_template or "")
            raw_crs = params["metric_crs"] if "metric_crs" in params else self.config["global.metric_crs"]
            params["metric_crs"] = validate_metric_crs(str(raw_crs))
        for key, val in params.items():
            rendered = rendered.replace("{" + str(key) + "}", str(val))
        return rendered

    def _register_udfs(self, target_conn: duckdb.DuckDBPyConnection) -> None:
        register_core_spatial_udfs(target_conn)

    def create_temp_workspace(self, prefix: str) -> Tuple[Path, Path]:
        base_temp_dir = Path(str(self.config["engine.temp_dir"]).strip())
        root_temp_dir = base_temp_dir / f"{prefix}_{uuid.uuid4().hex[:8]}"
        root_temp_dir.mkdir(parents=True, exist_ok=True)
        self._temp_dirs.append(root_temp_dir)
        chunks_dir = root_temp_dir / "chunks"
        chunks_dir.mkdir(exist_ok=True)
        return root_temp_dir, chunks_dir

    def cleanup(self) -> None:
        for d in self._temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._temp_dirs.clear()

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

    def export_audit_parquet(
        self, query_sql: str, audit_pq: Path, fetch_rows: bool = True
    ) -> List[Tuple[Any, ...]]:
        """[GLOBAL-ARC-43] Exports a pre-aggregated audit query to ZSTD Parquet with ROW_GROUP_SIZE and optional read-back."""
        rg_size = int(self.config["global.parquet_row_group_size"])
        self.conn.execute(
            f"COPY ({query_sql}) TO '{audit_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {rg_size})"
        )
        if not fetch_rows:
            return []
        return list(self.conn.execute(f"SELECT * FROM read_parquet('{audit_pq.as_posix()}')").fetchall())

    def materialize_zero_row_outputs(self, out_tables: Dict[str, str]) -> None:
        """[GLOBAL-ARC-14] [GLOBAL-ARC-31] [GLOBAL-ARC-36] Materializes SSOT-typed 0-row tables for empty inputs."""
        validator = ParquetContractValidator(metric_crs=self.metric_crs)
        for cid, tbl_name in out_tables.items():
            self.conn.execute(f"DROP TABLE IF EXISTS {tbl_name}")
            self.create_empty_contract_relation(tbl_name, validator.get_contract(cid), is_view=False)

    @staticmethod
    def parse_pipe_to_sql_in_list(pipe_str: str, lowercase: bool = False, skip_none: bool = True) -> str:
        """[GLOBAL-ARC-31] Parses a pipe-delimited SSOT CSV column into a safe SQL IN literal list."""
        vals = [
            (v.strip().lower() if lowercase else v.strip()).replace("'", "''")
            for v in pipe_str.split("|")
            if v.strip() and (not skip_none or v.strip().upper() != "NONE")
        ]
        return ", ".join(f"'{v}'" for v in vals) if vals else "''"

    def _build_stratum_level_cross_matrix(
        self, cfg_table: str, cfg_where: str, tmp_cfg_table: str, target_table: str,
        pre_col: str, post_col: str, total_stratum_label: str, include_l0_subtotal: bool = False,
    ) -> List[Tuple[str, ...]]:
        """[REG-VAL-08] Shared (Level_ID, Routing_Stratum, Quota_Group_Slug) cross-matrix builder for 0D and Sparse audits."""
        q_cfg = (
            f"CREATE OR REPLACE TEMP TABLE {tmp_cfg_table} AS "
            f"SELECT CASE TRIM(routing_stratum) WHEN 'STRATUM_0_DISCRETE_POLE' THEN 'LEVEL_0_DISCRETE' "
            f"WHEN 'STRATUM_1_PROXIMITY_R11' THEN 'LEVEL_1_RES11_NMS' WHEN 'STRATUM_2_QUARTER_R10' THEN 'LEVEL_2_RES10_NMS' "
            f"ELSE 'LEVEL_3_RES9_NMS' END AS level_id, TRIM(routing_stratum) AS routing_stratum, "
            f"TRIM(quota_group_slug) AS quota_group_slug, TRIM(tuple_slug) AS tuple_slug, "
            f"CAST(TRIM(knn_quota) AS INTEGER) AS knn_q, "
            f"CAST(TRIM(knn_safety_margin) AS INTEGER) AS knn_m "
            f"FROM {cfg_table} WHERE {cfg_where}"
        )
        self.conn.execute(q_cfg)
        q_map = {
            str(r[0]): (int(r[1]), int(r[2]), int(r[3]), int(r[4]))
            for r in self.conn.execute(
                f"SELECT quota_group_slug, SUM(knn_q), SUM(knn_m), MAX(knn_q), MAX(knn_m) FROM {tmp_cfg_table} GROUP BY 1"
            ).fetchall()
        }
        q_mat = (
            f"SELECT c.level_id, c.routing_stratum, c.quota_group_slug, COUNT(DISTINCT c.tuple_slug), "
            f"COUNT(DISTINCT t.entity_id), COUNT(t.{pre_col}), COUNT(DISTINCT t.{post_col}) "
            f"FROM {tmp_cfg_table} c LEFT JOIN {target_table} t ON c.tuple_slug = t.tuple_slug GROUP BY 1, 2, 3 ORDER BY 1 ASC, 3 ASC"
        )
        rows_out: List[Tuple[str, ...]] = []
        tot, s0, s0_grps = [0] * 8, [0] * 8, 0
        for r in self.conn.execute(q_mat).fetchall():
            lvl, strat, grp = str(r[0]), str(r[1]), str(r[2])
            vals = [int(r[3]), int(r[4]), int(r[5]), int(r[6]), *q_map.get(grp, (0, 0, 0, 0))]
            gain = ((vals[2] - vals[3]) * 100.0 / vals[2]) if vals[2] > 0 else 0.0
            rows_out.append((
                lvl, strat, grp, f"{vals[0]:,}", f"{vals[1]:,}", f"{vals[2]:,}", f"{vals[3]:,}",
                f"{gain:.2f}%", f"{vals[4]} (+{vals[5]})={vals[4] + vals[5]}", f"{vals[6]} (+{vals[7]})={vals[6] + vals[7]}",
            ))
            for i in range(8):
                tot[i] += vals[i]
            if include_l0_subtotal and strat == "STRATUM_0_DISCRETE_POLE":
                s0_grps += 1
                for i in range(8):
                    s0[i] += vals[i]
        if include_l0_subtotal:
            s0_gain = ((s0[2] - s0[3]) * 100.0 / s0[2]) if s0[2] > 0 else 0.0
            rows_out.append((
                "SUBTOTAL_LEVEL_0", "STRATUM_0_DISCRETE_POLE", f"{s0_grps}_GROUPS", f"{s0[0]:,}", f"{s0[1]:,}", f"{s0[2]:,}",
                f"{s0[3]:,}", f"{s0_gain:.2f}%", f"{s0[4]} (+{s0[5]})={s0[4] + s0[5]}", f"{s0[6]} (+{s0[7]})={s0[6] + s0[7]}",
            ))
        tot_gain = ((tot[2] - tot[3]) * 100.0 / tot[2]) if tot[2] > 0 else 0.0
        rows_out.append((
            "TOTAL", total_stratum_label, f"{len(q_map)}_GROUPS", f"{tot[0]:,}", f"{tot[1]:,}", f"{tot[2]:,}", f"{tot[3]:,}",
            f"{tot_gain:.2f}%", f"{tot[4]} (+{tot[5]})={tot[4] + tot[5]}", f"{tot[6]} (+{tot[7]})={tot[6] + tot[7]}",
        ))
        return rows_out


def __getattr__(name: str) -> Any:
    """[GLOBAL-ARC-28] PEP 562 lazy re-export breaking circular import with base_mapreduce_processor."""
    if name == "BaseMapReduceProcessor":
        from core.base_mapreduce_processor import BaseMapReduceProcessor
        return BaseMapReduceProcessor
    raise AttributeError(f"[GLOBAL-ARC-28] module {__name__!r} has no attribute {name!r}")


__all__ = ["BaseProcessor", "BaseMapReduceProcessor"]
