# executors/mixins/base_executor/mixin_export_audit.py
# VERSION ID: 01

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import duckdb

from core.parquet_contracts import ParquetContractValidator
from core.utils.utils_execution import trigger_continuous_audits


class ExportAndAuditMixin:
    """
    [GLOBAL-ARC-31], [GLOBAL-ARC-36], [GLOBAL-ARC-43] & [TOOL-AUDIT-00]
    Throttled Parquet export, Zero-Trust contract validation, and continuous TXT audit mixin.
    """
    config: Dict[str, Any]
    run_dir: Path
    alias_name: str
    out_dir: Path

    def export_and_validate(
        self,
        conn: duckdb.DuckDBPyConnection,
        table_name: str,
        out_parquet: Path,
        contract: Dict[str, str],
        rule_tag: str = "[GLOBAL-ARC-36]",
        require_misc: bool = False,
        order_by: Optional[str] = None,
        strict_row_group: bool = False,
    ) -> int:
        res = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
        raw_cnt = res[0] if res else 0
        count = int(raw_cnt) if isinstance(raw_cnt, (int, float)) else 0
        if bool(self.config["global.export_parquet"]):
            if strict_row_group or "global.parquet_row_group_size" in self.config:
                try:
                    rg_size = int(self.config["global.parquet_row_group_size"])
                except KeyError as e:
                    raise KeyError("[GLOBAL-ARC-25] Missing 'global.parquet_row_group_size' in config.") from e
                rg_clause = f", ROW_GROUP_SIZE {rg_size}"
            else:
                rg_clause = ""
            order_clause = f" ORDER BY {order_by}" if order_by else ""
            conn.execute(
                f"COPY (SELECT * FROM {table_name}{order_clause}) "
                f"TO '{out_parquet.as_posix()}' (FORMAT PARQUET, COMPRESSION 'ZSTD'{rg_clause})"
            )
            ParquetContractValidator.validate_file(conn, out_parquet, contract, require_misc=require_misc, rule_tag=rule_tag)
        return count

    def finalize_audits(
        self,
        glob_pattern: str = "*.parquet",
        audit_fn: Optional[Callable[[Dict[str, Any], Path, str, List[Path]], None]] = None,
        files: Optional[List[Path]] = None,
    ) -> None:
        exported_files = files if files is not None else sorted(self.out_dir.glob(glob_pattern))
        target_fn = audit_fn if audit_fn is not None else trigger_continuous_audits
        target_fn(self.config, self.run_dir, self.alias_name, exported_files)