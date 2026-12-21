# executors/mixins/base_executor/mixin_export_audit.py

import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits

logger = logging.getLogger(__name__)


class ExportAndAuditMixin:
    """
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43], [GLOBAL-ARC-50] & [TOOL-AUDIT-00]
    Throttled Parquet export, O(1) RAM ParquetWriter streaming merge, Zero-Trust contract validation, and TXT audit mixin.
    """
    config: Dict[str, Any]
    run_dir: Path
    dag_id: str
    out_dir: Path

    def _stream_merge_presorted_chunks(
        self,
        chunk_files: List[Path],
        out_parquet: Path,
        rg_size: int,
        conn: Optional[duckdb.DuckDBPyConnection] = None,
    ) -> int:
        """[GLOBAL-ARC-43] [GLOBAL-ARC-50] Merges presorted ZSTD chunks via multi-thread DuckDB COPY or O(1) PyArrow fallback."""
        total_rows = sum(int(pq.read_metadata(cf).num_rows) for cf in chunk_files)
        eff_rg = max(1, int(rg_size))
        base_schema = pq.read_schema(chunk_files[0])
        schemas_homogeneous = all(pq.read_schema(cf).equals(base_schema, check_metadata=False) for cf in chunk_files[1:])
        tmp_out = out_parquet.with_suffix(".tmp.parquet")
        try:
            if conn is not None and total_rows > 0 and schemas_homogeneous:
                prev_row = conn.execute("SELECT current_setting('preserve_insertion_order')").fetchone()
                prev_preserve = str(prev_row[0]).lower() == "true" if prev_row else False
                paths_sql = ", ".join("'" + cf.as_posix().replace("'", "''") + "'" for cf in chunk_files)
                tmp_sql = tmp_out.as_posix().replace("'", "''")
                try:
                    conn.execute("PRAGMA preserve_insertion_order=true")
                    conn.execute(
                        f"COPY (SELECT * FROM read_parquet([{paths_sql}], hive_partitioning=false)) "
                        f"TO '{tmp_sql}' (FORMAT PARQUET, COMPRESSION 'ZSTD', ROW_GROUP_SIZE {eff_rg})"
                    )
                finally:
                    conn.execute(f"PRAGMA preserve_insertion_order={'true' if prev_preserve else 'false'}")
            else:
                dict_cols = [f.name for f in base_schema if pa.types.is_string(f.type) or pa.types.is_large_string(f.type)]
                with pq.ParquetWriter(
                    tmp_out.as_posix(),
                    base_schema,
                    compression="ZSTD",
                    compression_level=1,
                    use_dictionary=(dict_cols if dict_cols else False),
                ) as writer:
                    if total_rows == 0:
                        writer.write_table(base_schema.empty_table())
                    else:
                        buf: List[pa.Table] = []
                        buf_rows = 0
                        for cf in chunk_files:
                            pf = pq.ParquetFile(cf)
                            for rg_idx in range(pf.num_row_groups):
                                tbl = pf.read_row_group(rg_idx, use_threads=True)
                                if tbl.num_rows <= 0:
                                    continue
                                if not tbl.schema.equals(base_schema):
                                    tbl = tbl.cast(base_schema)
                                buf.append(tbl)
                                buf_rows += tbl.num_rows
                                if buf_rows >= eff_rg:
                                    merged = buf[0] if len(buf) == 1 else pa.concat_tables(buf)
                                    offset = 0
                                    while merged.num_rows - offset >= eff_rg:
                                        writer.write_table(merged.slice(offset, eff_rg), row_group_size=eff_rg)
                                        offset += eff_rg
                                    rem = merged.num_rows - offset
                                    buf = [merged.slice(offset, rem)] if rem > 0 else []
                                    buf_rows = rem
                        if buf_rows > 0:
                            writer.write_table(buf[0] if len(buf) == 1 else pa.concat_tables(buf), row_group_size=eff_rg)
            os.replace(tmp_out, out_parquet)
        except Exception as e:
            tmp_out.unlink(missing_ok=True)
            logger.error(f"[GLOBAL-ARC-43] [GLOBAL-ARC-27] Failed ParquetWriter streaming merge to {out_parquet}: {e}")
            raise RuntimeError(
                f"[GLOBAL-ARC-43] [GLOBAL-ARC-27] Failed ParquetWriter streaming merge to {out_parquet}: {e}"
            ) from e
        return total_rows

    def export_and_validate(
        self,
        conn: duckdb.DuckDBPyConnection,
        table_name: str,
        out_parquet: Path,
        contract: Dict[str, str],
        rule_tag: str = "[GLOBAL-ARC-36]",
        require_misc: bool = False,
        order_by: Optional[str] = None,
        strict_row_group: bool = True,
        presorted_chunks_dir: Optional[Path] = None,
    ) -> int:
        if presorted_chunks_dir is not None:
            chunk_files = sorted(presorted_chunks_dir.glob("*.parquet"))
            if chunk_files:
                if bool(self.config["global.export_parquet"]):
                    try:
                        rg_size = int(self.config["global.parquet_row_group_size"])
                    except KeyError as e:
                        raise KeyError("[GLOBAL-ARC-25] [GLOBAL-ARC-43] Missing 'global.parquet_row_group_size' in config.") from e
                    _ = strict_row_group
                    count = self._stream_merge_presorted_chunks(chunk_files, out_parquet, rg_size, conn=conn)
                    metric_crs = str(self.config["global.metric_crs"])
                    ParquetContractValidator.validate_file(
                        conn, out_parquet, contract, require_misc=require_misc, rule_tag=rule_tag, metric_crs=metric_crs
                    )
                    return count
                return sum(int(pq.read_metadata(cf).num_rows) for cf in chunk_files)
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        raw_cnt = res[0] if res else 0
        count = int(raw_cnt) if isinstance(raw_cnt, (int, float)) else 0
        if bool(self.config["global.export_parquet"]):
            try:
                rg_size = int(self.config["global.parquet_row_group_size"])
            except KeyError as e:
                raise KeyError("[GLOBAL-ARC-25] [GLOBAL-ARC-43] Missing 'global.parquet_row_group_size' in config.") from e
            _ = strict_row_group
            rg_clause = f", ROW_GROUP_SIZE {rg_size}"
            order_clause = f" ORDER BY {order_by}" if order_by else ""
            conn.execute(
                f"COPY (SELECT * FROM {table_name}{order_clause}) "
                f"TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD'{rg_clause})"
            )
            metric_crs = str(self.config["global.metric_crs"])
            ParquetContractValidator.validate_file(
                conn, out_parquet, contract, require_misc=require_misc, rule_tag=rule_tag, metric_crs=metric_crs
            )
        return count

    def finalize_audits(
        self,
        glob_pattern: str = "*.parquet",
        audit_fn: Optional[Callable[[Dict[str, Any], Path, str, List[Path]], None]] = None,
        files: Optional[List[Path]] = None,
    ) -> None:
        exported_files = files if files is not None else sorted(self.out_dir.glob(glob_pattern))
        target_fn = audit_fn if audit_fn is not None else trigger_continuous_audits
        target_fn(self.config, self.run_dir, self.dag_id, exported_files)